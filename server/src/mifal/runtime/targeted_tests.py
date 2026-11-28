"""Pick the tests a change can affect: files changed in a PR -> the test files that import them (transitively).

Used by the merge stage after a rebase, so it runs only the tests mapped to the PR's files and leaves the full suite
to GitHub. The mapping is by path and import graph, with no dependencies:

- Python: an AST import graph. A module is known by every dotted suffix of its path (`src/mifal/x.py` is `x`,
  `mifal.x` and `src.mifal.x`), so `import mifal.x` and `from mifal import x` both reach it.
- TypeScript/JavaScript: relative (`./x`) and `@/x` (the `src/` root) imports, with or without an extension.
- A changed test file is selected as it is. A changed `foo.py` also selects `test_foo.py`, as a fallback for imports
  the graph cannot see.

`build_commands` then turns a repo's test command plus these paths into the commands to run."""

from __future__ import annotations

import ast
import os
import re
import shlex
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path

_SKIP_DIRS = frozenset({
    ".git", "node_modules", ".venv", "venv", "__pycache__", ".mifal", "dist", "build", ".tox", ".mypy_cache",
    ".pytest_cache", ".next", "coverage", ".sandbox",
})
_JS_EXTS = (".ts", ".tsx", ".js", ".jsx", ".mts", ".mjs")
_MAX_FILES = 20_000
_MAX_BYTES = 1_000_000
_JS_IMPORT = re.compile(
    r"""(?:\bimport|\bexport)\s*(?:[^'"()]*?\s*from\s*)?['"]([^'"]+)['"]|\bimport\(\s*['"]([^'"]+)['"]\s*\)|"""
    r"""\brequire\(\s*['"]([^'"]+)['"]\s*\)|\bvi\.(?:mock|importActual)\(\s*['"]([^'"]+)['"]"""
)


def is_test_file(path: str) -> bool:
    parts = path.split("/")
    name = parts[-1]
    if name.endswith(".py"):
        return name.startswith("test_") or name.endswith("_test.py")
    if name.endswith(_JS_EXTS) and "e2e" not in parts:  # e2e specs belong to Playwright, not the unit runner
        return bool(re.search(r"\.(test|spec)\.[mc]?[jt]sx?$", name))
    return False


def _walk(root: Path) -> list[str]:
    files: list[str] = []
    for base, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".sandbox")]
        for n in names:
            if n.endswith((".py", *_JS_EXTS)):
                files.append((Path(base) / n).relative_to(root).as_posix())
        if len(files) > _MAX_FILES:
            break
    return files


def _read(root: Path, rel: str) -> str:
    try:
        path = root / rel
        if path.stat().st_size > _MAX_BYTES:
            return ""
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _py_names(rel: str) -> list[str]:
    """Every dotted name a Python file may be imported as."""
    parts = rel[:-3].split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return [".".join(parts[i:]) for i in range(len(parts))] if parts else []


def _py_imports(source: str, rel: str, known: dict[str, set[str]], files: set[str]) -> set[str]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return set()
    out: set[str] = set()
    here = rel.rsplit("/", 1)[0] if "/" in rel else ""

    def lookup(name: str) -> None:
        # the longest match wins: `mifal.x` is the file, not whatever `x` alone happens to be
        out.update(known.get(name, ()))

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                lookup(a.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative: resolve against the file's directory
                base = here.split("/") if here else []
                base = base[: len(base) - (node.level - 1)] if node.level > 1 else base
                prefix = "/".join(base)
                for target in ([node.module.replace(".", "/")] if node.module else []) or [""]:
                    mod = f"{prefix}/{target}".strip("/")
                    for cand in (f"{mod}.py", f"{mod}/__init__.py"):
                        if cand in files:
                            out.add(cand)
                    for a in node.names:
                        for cand in (f"{mod}/{a.name}.py", f"{mod}/{a.name}/__init__.py"):
                            if cand in files:
                                out.add(cand)
            elif node.module:
                lookup(node.module)
                for a in node.names:
                    lookup(f"{node.module}.{a.name}")
    return out


def _js_resolve(spec: str, rel: str, files: set[str]) -> str | None:
    if spec.startswith("."):
        base = os.path.normpath(os.path.join(rel.rsplit("/", 1)[0] if "/" in rel else "", spec)).replace(os.sep, "/")
        candidates = [base]
    elif spec.startswith("@/"):
        tail = spec[2:]
        candidates = [f"{root}/{tail}" for root in _src_roots(rel)]
    else:
        return None
    for cand in candidates:
        for suffix in ("", *_JS_EXTS, *(f"/index{e}" for e in _JS_EXTS)):
            if f"{cand}{suffix}" in files:
                return f"{cand}{suffix}"
    return None


def _src_roots(rel: str) -> list[str]:
    """`@/` roots for a file: every `src` directory on its path (`web/src/a/b.ts` -> `web/src`)."""
    parts = rel.split("/")
    return ["/".join(parts[: i + 1]) for i, p in enumerate(parts[:-1]) if p == "src"]


def _graph(root: Path, files: list[str]) -> dict[str, set[str]]:
    """file -> the files it imports (only files that exist in the repo)."""
    fileset = set(files)
    known: dict[str, set[str]] = defaultdict(set)
    for f in files:
        if f.endswith(".py"):
            for name in _py_names(f):
                known[name].add(f)
    graph: dict[str, set[str]] = {}
    for f in files:
        src = _read(root, f)
        if not src:
            graph[f] = set()
        elif f.endswith(".py"):
            graph[f] = _py_imports(src, f, known, fileset) - {f}
        else:
            deps: set[str] = set()
            for m in _JS_IMPORT.finditer(src):
                spec = next(g for g in m.groups() if g)
                target = _js_resolve(spec, f, fileset)
                if target and target != f:
                    deps.add(target)
            graph[f] = deps
    return graph


def select_tests(root: Path, changed: list[str]) -> list[str]:
    """Test files (repo-relative, sorted) that exercise `changed`: the changed tests, the tests that import a changed
    file directly or through other modules, and `test_<name>.py` for a changed `<name>.py`."""
    files = _walk(root)
    existing = set(files)
    graph = _graph(root, files)
    importers: dict[str, set[str]] = defaultdict(set)
    for f, deps in graph.items():
        for d in deps:
            importers[d].add(f)
    selected: set[str] = set()
    seen: set[str] = set()
    queue: deque[str] = deque(c for c in changed if c in existing)
    seen.update(queue)
    while queue:
        cur = queue.popleft()
        if is_test_file(cur):
            selected.add(cur)
        for imp in importers.get(cur, ()):
            if imp not in seen:
                seen.add(imp)
                queue.append(imp)
    by_name: dict[str, list[str]] = defaultdict(list)
    for f in files:
        if is_test_file(f):
            by_name[Path(f).name].append(f)
    for c in changed:
        stem = Path(c).stem
        if c.endswith(".py") and not is_test_file(c):
            selected.update(by_name.get(f"test_{stem}.py", ()))
            selected.update(by_name.get(f"{stem}_test.py", ()))
    return sorted(selected)


# ---- the command -------------------------------------------------------------------------------


@dataclass(frozen=True)
class ShellCommand:
    """One command to run: `cwd` relative to the worktree ("" = its root), and the shell `command`."""

    cwd: str
    command: str


_GROUP = re.compile(r"^\(\s*cd\s+(\S+)\s*&&\s*(.+?)\s*\)$")
_CD = re.compile(r"^cd\s+(\S+)$")


def _dir(raw: str) -> str:
    """`./web/` -> `web`; `.` -> ""."""
    d = raw.removeprefix("./").rstrip("/")
    return "" if d == "." else d


def _segments(command: str) -> list[tuple[str, str]]:
    """[(directory, command)] of a test command made of `&&`-joined parts, each optionally `(cd dir && cmd)` or a
    `cd dir &&` prefix. A command that does not fit this shape comes back as one segment at the root."""
    parts: list[str] = []
    depth, cur = 0, ""
    i = 0
    while i < len(command):
        ch = command[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if depth == 0 and command.startswith("&&", i):
            parts.append(cur.strip())
            cur, i = "", i + 2
            continue
        cur += ch
        i += 1
    parts.append(cur.strip())
    out: list[tuple[str, str]] = []
    cwd = ""
    for p in parts:
        g = _GROUP.match(p)
        if g:
            out.append((_dir(g.group(1)), g.group(2)))
        elif (c := _CD.match(p)):
            cwd = _dir(c.group(1))
        elif p:
            out.append((cwd, p))
    return out


def _runner(cmd: str) -> str | None:
    if re.search(r"\bpytest\b", cmd):
        return "pytest"
    if re.search(r"\b(vitest|jest)\b", cmd) or re.search(r"\b(npm|pnpm|yarn|bun)\s+(run\s+)?test\b", cmd):
        return "js"
    return None


def quarantined_in(quarantined: list[str], tests: list[str]) -> list[str]:
    """The quarantined pytest node ids (`path::name`) that live in one of `tests` (repo-relative files)."""
    return sorted(q for q in quarantined if "::" in q and any(t == q.split("::", 1)[0] or t.endswith("/" + q.split("::", 1)[0])
                                                              for t in tests))


def build_commands(base_command: str, tests: list[str], quarantined: list[str] | None = None) -> list[ShellCommand]:
    """The repo's test command narrowed to `tests`: one command per part of it whose runner is known (pytest, vitest,
    jest, `npm test`) and that has tests under its directory. [] when nothing can be narrowed. A quarantined pytest test
    (docs/flaky-tests.md) is deselected."""
    out: list[ShellCommand] = []
    for cwd, cmd in _segments(base_command):
        kind = _runner(cmd)
        if kind is None:
            continue
        prefix = f"{cwd}/" if cwd else ""
        local = [t[len(prefix):] for t in tests if t.startswith(prefix)]
        local = [t for t in local if not t.startswith("-")]  # a file name must never read as an option
        local = [t for t in local if t.endswith(".py")] if kind == "pytest" else [
            t for t in local if t.endswith(_JS_EXTS)]
        if not local:
            continue
        quoted = " ".join(shlex.quote(t) for t in local)
        if kind == "pytest":
            quoted += "".join(f" --deselect {shlex.quote(q)}" for q in quarantined_in(quarantined or [], local))
        if kind == "js" and re.search(r"\b(npm|pnpm|yarn|bun)\b", cmd) and "vitest" not in cmd and "jest" not in cmd:
            cmd = f"{cmd} -- {quoted}"
        else:
            cmd = f"{cmd} {quoted}"
        out.append(ShellCommand(cwd=cwd, command=cmd))
    return out
