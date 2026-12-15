"""A cheap guard for content that landed twice (#929). A replayed commit can apply without a conflict next to the code it
already added, so a definition or a section appears twice. `find_duplicates` reads the text of the changed files and names
what is defined twice in one file. Pure: no git, no I/O.

What counts: Python `def` / `class` at the same indentation and parent; TypeScript and JavaScript top-level `function`,
`class`, `interface`, `type`, `enum`, `const`, `let` and `var` names; Markdown headings of the same level and text. Not
counted: overloads (`@overload`, a TypeScript signature without a body), `if TYPE_CHECKING` style alternatives (a name
defined under different block headers, such as `try` and `except`, is not a duplicate), and a name the base already defined twice (`before`)."""

from __future__ import annotations

import re

_PY_DEF = re.compile(r"^(?P<indent>[ \t]*)(?:async\s+def|def|class)\s+(?P<name>\w+)")
_PY_DECORATOR = re.compile(r"^\s*@(?:\w+\.)?overload\b")
_PY_SETTER = re.compile(r"^\s*@\w+\.(?:setter|getter|deleter)\b")
_PY_DISPATCH = re.compile(r"^\s*@\w+\.(?:register|case)\b")
_JS_DEF = re.compile(
    r"^(?:export\s+(?:default\s+)?)?(?:declare\s+)?(?:async\s+)?"
    r"(?P<kind>function\*?|class|interface|type|enum|const\s+enum|const|let|var)\s+(?P<name>[A-Za-z_$][\w$]*)(?P<rest>.*)$")
_MD_HEAD = re.compile(r"^(?P<hashes>#{1,6})\s+(?P<text>\S.*?)\s*#*\s*$")
_JS_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")


def _py(text: str) -> list[str]:
    """Top-level and class-level definitions only: a `def` inside a function or an `if` may legitimately appear twice."""
    seen: set[str] = set()
    stack: list[tuple[int, str, bool]] = []  # (indent, name, is a class) of the enclosing definitions
    skip_next = False  # after @overload, a property setter or a @register: the next definition is not a duplicate
    dupes: list[str] = []
    headers: list[tuple[int, str]] = []  # open block headers (`try:`, `else:`...) so branches do not collide
    for line in text.splitlines():
        if _PY_DECORATOR.match(line) or _PY_SETTER.match(line) or _PY_DISPATCH.match(line):
            skip_next = True
            continue
        m = _PY_DEF.match(line)
        if m is None:
            body = line.strip()
            if body and not body.startswith("#"):
                cur = len(line[: len(line) - len(line.lstrip())].expandtabs(4))
                while headers and headers[-1][0] >= cur:
                    headers.pop()
                if body.endswith(":"):
                    headers.append((cur, body))
            continue
        indent = len(m.group("indent").expandtabs(4))
        while stack and stack[-1][0] >= indent:
            stack.pop()
        while headers and headers[-1][0] >= indent:
            headers.pop()
        name, is_class = m.group("name"), line.lstrip().startswith("class ")
        if all(c for _, _, c in stack) and not skip_next:  # only classes above it: a module or class level definition
            key = "/".join(n for _, n, _ in stack) + "|" + "|".join(h for _, h in headers) + "::" + name
            if key in seen:
                dupes.append(name)
            seen.add(key)
        skip_next = False
        stack.append((indent, name, is_class))
    return dupes


def _js(text: str) -> list[str]:
    names: dict[str, int] = {}
    dupes: list[str] = []
    depth = 0
    for line in text.splitlines():
        if depth == 0:
            m = _JS_DEF.match(line)
            if m is not None:
                kind, name, rest = m.group("kind"), m.group("name"), m.group("rest")
                signature_only = kind.startswith("function") and rest.rstrip().endswith(";") and "{" not in rest
                if not signature_only:
                    # `interface` merges and `function` + `namespace` are legal; two bodies of one name are not
                    # (an interface declared twice is declaration merging, so it is left alone)
                    if kind != "interface":
                        if name in names:
                            dupes.append(name)
                        names[name] = 1
        # braces in strings and comments are rare in definitions' own lines; good enough for a guard
        depth += line.count("{") + line.count("(") + line.count("[") - line.count("}") - line.count(")") - line.count("]")
        depth = max(depth, 0)
    return dupes


def _md(text: str) -> list[str]:
    seen: set[tuple[str, str]] = set()
    dupes: list[str] = []
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced:
            continue
        m = _MD_HEAD.match(line)
        if m is None:
            continue
        key = (m.group("hashes"), m.group("text").strip().lower())
        if key in seen:
            dupes.append(m.group("text").strip())
        seen.add(key)
    return dupes


def _of(path: str, text: str) -> list[str]:
    if path.endswith(".py"):
        return _py(text)
    if path.endswith(_JS_SUFFIXES):
        return _js(text)
    if path.endswith((".md", ".markdown")):
        return _md(text)
    return []


def find_duplicates(files: dict[str, str], before: dict[str, str] | None = None) -> list[str]:
    """`["path: name defined twice", ...]` for the names defined more than once in one file of `files` (path -> text).
    `before` is the text of the same files on the base: a name already duplicated there is not reported."""
    out: list[str] = []
    for path, text in sorted(files.items()):
        old = _of(path, before[path]) if before and path in before else []
        for name in dict.fromkeys(_of(path, text)):
            if name not in old:
                kind = "heading" if path.endswith((".md", ".markdown")) else "definition"
                out.append(f"{path}: {kind} `{name}` appears twice")
    return out
