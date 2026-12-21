"""#1061: the layout a design ticket's plan states, and the shots it is checked against.

Pure helpers. The screens a ticket owns are the lines of its `## Screens and states` section (written by
`design_finish.ticket_body`): `- Screen · state: [360](docs/design/<ref>/screenshots/360-light/<file>) · [desktop](…)`.
The Planner writes a `## Layout` section from the light desktop and light 360 shots; the Spec review compares it with
the same shots. Whether the words match the images is the reviewer's call; the runtime only enforces that the section exists."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .spec_shots import is_design_ticket

_SECTION = re.compile(r"^##\s+Screens and states\s*$", re.MULTILINE | re.IGNORECASE)
_NEXT_H2 = re.compile(r"^##\s", re.MULTILINE)
_LINK = re.compile(r"\[(360|desktop)\]\(([^)\s]+)\)")
_LAYOUT = re.compile(r"^##\s+Layout\b[^\n]*$", re.MULTILINE | re.IGNORECASE)
_FIRST_LINK = re.compile(r"\[(?:360|desktop)\]\(")
VIEWPORTS = ("desktop", "360")


def _head(line: str) -> str:
    """The name of a `- name: links` line. It ends at the colon right before the first shot link, so a colon inside the
    name is kept; with no link (or no colon before it) it ends at the first colon."""
    m = _FIRST_LINK.search(line)
    if m:
        before = line[2:m.start()].rstrip()
        if before.endswith(":"):
            return before[:-1].strip()
    return line[2:].split(":", 1)[0] if ": " in line else ""


def owned_screens(body: str | None, worktree: Path | None = None) -> list[dict[str, Any]]:
    """`[{screen, state, shots: {"desktop": path, "360": path}}]` from the ticket's `## Screens and states`, light shots only.
    With `worktree` the paths are made absolute and a shot that is not a file there is dropped; a screen left with no
    shot is dropped too. [] for a body without the section."""
    text = body or ""
    m = _SECTION.search(text)
    if m is None:
        return []
    rest = text[m.end():]
    n = _NEXT_H2.search(rest)
    rest = rest[: n.start()] if n else rest
    out: list[dict[str, Any]] = []
    for line in rest.splitlines():
        if not line.startswith("- "):
            continue
        head = _head(line)
        if not head or "[" in head:
            continue
        screen, _, state = (p.strip() for p in head.partition("·"))
        shots: dict[str, str] = {}
        for vp, path in _LINK.findall(line):
            if "-light/" not in path:
                continue
            if worktree is not None:
                # the body is editable by others: only a .png or .webp inside docs/design may reach the agents' briefs
                if Path(path).is_absolute() or ".." in Path(path).parts:
                    continue
                full = (worktree / path).resolve()
                if not full.is_relative_to((worktree / "docs" / "design").resolve()) or full.suffix.lower() not in (".png", ".webp") or not full.is_file():
                    continue
                path = str(full)
            shots[vp] = path
        if shots:
            out.append({"screen": screen, "state": state, "shots": shots})
    return out


def layout_section(plan_md: str | None) -> str | None:
    """The text under the plan's `## Layout` heading, up to the next `## `; None when it is absent or empty."""
    text = plan_md or ""
    m = _LAYOUT.search(text)
    if m is None:
        return None
    rest = text[m.end():]
    n = _NEXT_H2.search(rest)
    body = (rest[: n.start()] if n else rest).strip()
    return body or None


def has_layout_gap(plan_md: str | None, body: str | None) -> bool:
    """A design ticket that owns screens with shots, whose plan has no `## Layout` section."""
    return is_design_ticket(body) and bool(owned_screens(body)) and layout_section(plan_md) is None


def shot_lines(screens: list[dict[str, Any]]) -> list[str]:
    """One line per screen and state: its light desktop and light 360 shot."""
    lines = []
    for s in screens:
        name = s["screen"] + (f" · {s['state']}" if s["state"] else "")
        shots = " | ".join(f"{vp}: {s['shots'][vp]}" for vp in VIEWPORTS if vp in s["shots"])
        lines.append(f"- {name}: {shots}")
    return lines


_SURFACE_LINE = re.compile(r"^\s*[-*]\s+Surface(?: \(design decision\))?\s*:\s*(.*)$", re.I)


def surface_lines(body: str | None) -> list[tuple[str, str]]:
    """`(screen, surface)` per screen of the ticket's `## Layout` that has a non-empty surface line, in order."""
    m = re.search(r"^## Layout[ \t]*$", body or "", re.M)
    if m is None:
        return []
    rest = body[m.end():]
    nxt = re.search(r"^## ", rest, re.M)
    out: list[tuple[str, str]] = []
    cur = ""
    for line in (rest[: nxt.start()] if nxt else rest).splitlines():
        h = re.match(r"^###\s+(.+?)\s*$", line)
        if h:
            cur = " ".join(h.group(1).split())
            continue
        item = _SURFACE_LINE.match(line)
        if item and cur and item.group(1).strip():
            out.append((cur, item.group(1).strip()))
    return out
