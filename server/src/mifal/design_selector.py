"""The tiny CSS selector subset that demo pins use (docs/design-studio.md), and a matcher over static HTML.

The pin script in the demo writes `#id`, `tag.class.class`, `tag:nth-of-type(n)` (or a mix, like `div.card:nth-of-type(2)`)
joined by ` > `. The server only needs to know whether a pin's target still exists in a new version, so it parses the
version's HTML with the standard library and checks the chain. Elements a script adds later cannot be found: a pin on
one counts as lost (best effort, said so in the docs)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

MAX_SELECTOR = 300
_PART_RE = re.compile(
    r"^(?P<tag>[a-z][a-z0-9-]*)?(?:#(?P<id>[A-Za-z][\w-]*))?(?P<cls>(?:\.[A-Za-z_][\w-]*)*)"
    r"(?::nth-of-type\((?P<n>[1-9][0-9]{0,3})\))?$"
)
_VOID = frozenset("area base br col embed hr img input link meta source track wbr".split())


@dataclass(frozen=True)
class Part:
    tag: str | None
    id: str | None
    classes: tuple[str, ...]
    nth: int | None


def parse_selector(selector: str) -> list[Part] | None:
    """The parts of a selector in the subset, or None when it is anything else."""
    if not selector or len(selector) > MAX_SELECTOR:
        return None
    parts: list[Part] = []
    for raw in selector.split(" > "):
        m = _PART_RE.match(raw)
        if m is None or not raw:
            return None
        classes = tuple(c for c in m.group("cls").split(".") if c)
        parts.append(Part(m.group("tag"), m.group("id"), classes, int(m.group("n")) if m.group("n") else None))
    return parts


@dataclass
class _Node:
    tag: str
    attrs: dict[str, str]
    parent: _Node | None
    nth: int = 1
    children: list[_Node] = field(default_factory=list)


class _Tree(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("#root", {}, None)
        self.nodes: list[_Node] = []
        self._stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        parent = self._stack[-1]
        node = _Node(tag, {k: v or "" for k, v in attrs}, parent)
        node.nth = 1 + sum(1 for c in parent.children if c.tag == tag)
        parent.children.append(node)
        self.nodes.append(node)
        if tag not in _VOID:
            self._stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in _VOID and self._stack[-1].tag == tag:
            self._stack.pop()

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self._stack) - 1, 0, -1):
            if self._stack[i].tag == tag:
                del self._stack[i:]
                return


def _matches(node: _Node, part: Part) -> bool:
    if part.tag and node.tag != part.tag:
        return False
    if part.id and node.attrs.get("id") != part.id:
        return False
    if part.classes and not set(part.classes) <= set(node.attrs.get("class", "").split()):
        return False
    return part.nth is None or node.nth == part.nth


def selector_matches(html: str, selector: str) -> bool:
    """Whether some element of the static HTML matches the selector (False for a selector outside the subset)."""
    parts = parse_selector(selector)
    if parts is None:
        return False
    tree = _Tree()
    try:
        tree.feed(html)
        tree.close()
    except Exception:  # noqa: BLE001 - html.parser can raise on pathological input; the pin is then "not found"
        return False
    for node in tree.nodes:
        cur: _Node | None = node
        for part in reversed(parts):
            if cur is None or cur.tag == "#root" or not _matches(cur, part):
                break
            cur = cur.parent
        else:
            return True
    return False
