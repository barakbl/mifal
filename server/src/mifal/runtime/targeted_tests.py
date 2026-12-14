"""Pick the tests a change can affect: files changed in a PR -> the test files that import them (transitively).

`select_tests` is used by CI recovery (`merge_ci`) and stacked restacks. The merge stage's Tests step after a rebase uses
`select_after_rebase` instead: transitive selection reaches almost the whole suite, so it picks only the PR's own tests,
the tests the base commits brought, and the direct importers (one level) of conflicted or shared files.
The mapping is by path and import graph, with no dependencies:

- Python: an AST import graph. A module is known by every dotted suffix of its path (`src/mifal/x.py` is `x`,
  `mifal.x` and `src.mifal.x`), so `import mifal.x` and `from mifal import x` both reach it.
- TypeScript/JavaScript: relative (`./x`) and `@/x` (the `src/` root) imports, with or without an extension.
- A changed test file is selected as it is. A changed `foo.py` also selects `test_foo.py`, as a fallback for imports
  the graph cannot see.

`build_commands` then turns a repo's test command plus these paths into the commands to run."""

from __future__ import annotations

import ast
import json
import os
import re
import shlex
from collections import defaultdict, deque
from dataclasses import dataclass, field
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


#: the most test files a narrowed local run takes (near the change, or after a rebase); CI runs the full suite, so a
#: small cap keeps a local test step to a few minutes on a busy Mac (#386; was 40)
MAX_AFTER_REBASE = 20


@dataclass(frozen=True)
class Selection:
    """The tests of the merge stage's Tests step. `own`, `base` and `mapped` are rules 1, 2 and 3 (each without the
    files of the rules before it, before the cap is applied); `tests` is what runs (sorted)."""

    own: list[str]
    base: list[str]
    mapped: list[str]
    total_mapped: int
    tests: list[str]
    limited: bool
    #: what chose the Python test files: "" (the import rule) or "the map of abc1234" (#255)
    source: str = ""
    #: repo-wide scan tests (a test that walks a source tree) added because a file they scan changed; they always run
    scan: list[str] = field(default_factory=list)


_JS_SCAN = re.compile(r"\b(?:readdirSync|readdir|globSync|glob|opendirSync)\s*\(|import\.meta\.glob|fast-glob|\bwalk\s*\(")
_PY_SCAN = re.compile(r"\.rglob\(|os\.walk\(|\.glob\(\s*[rf]?[\"']\*\*")


def is_scan_test(source: str, rel: str) -> bool:
    """A test file that walks a source tree (`readdirSync`, `import.meta.glob`, `rglob`, `os.walk`): any change under
    the tree it scans can break it, so the import graph never reaches it."""
    if rel.endswith(".py"):
        return bool(_PY_SCAN.search(source))
    return bool(_JS_SCAN.search(source))


def _scan_root(rel: str) -> str | None:
    """The directory a JS scan test walks: the nearest `src` directory above it (`web/src/lib/x.test.ts` -> `web/src`)."""
    roots = _src_roots(rel)
    return roots[-1] if roots else None


def scan_selected(root: Path, files: list[str], changed: list[str]) -> list[str]:
    """The scan tests (JS tests under a `src` directory) whose `src` tree holds a changed non-test, non-doc file."""
    sources = [c for c in changed if c.endswith((".py", *_JS_EXTS)) and not is_test_file(c)]
    if not sources:
        return []
    out: list[str] = []
    for f in files:
        if not is_test_file(f) or f.endswith(".py") or (base := _scan_root(f)) is None:
            continue
        if any(c.startswith(base + "/") for c in sources) and is_scan_test(_read(root, f), f):
            out.append(f)
    return sorted(out)


def _name_matches(source: str) -> set[str]:
    """The file names of the tests that match `source` by name."""
    p = Path(source)
    stem = p.stem
    if source.endswith(".py"):
        return {f"test_{stem}.py", f"{stem}_test.py"}
    return {f"{stem}.{kind}{p.suffix}" for kind in ("test", "spec")}


def _map_sources(root: Path, files: list[str], sources: set[str]) -> set[str]:
    """The tests that import one of `sources` directly (one level) and the tests with the matching name."""
    mapped: set[str] = set()
    if not sources:
        return mapped
    graph = _graph(root, files)
    by_name: dict[str, list[str]] = defaultdict(list)
    for f in files:
        if is_test_file(f):
            by_name[Path(f).name].append(f)
    for f, deps in graph.items():
        if is_test_file(f) and deps & sources:
            mapped.add(f)
    for src in sources:
        for name in _name_matches(src):
            mapped.update(by_name.get(name, ()))
    return mapped


def select_after_rebase(root: Path, own_changed: list[str], base_changed: list[str],
                        conflicted: list[str]) -> Selection:
    """Rule 1: the test files the PR changed. Rule 2: the test files the base commits changed. Rule 3: for each
    conflicted file and each file both sides changed, the tests that import it directly (one level) and the tests
    with the matching name. At most MAX_AFTER_REBASE files: rules 1 and 2 first, then rule 3 in name order."""
    files = _walk(root)
    existing = set(files)
    own = sorted({f for f in own_changed if f in existing and is_test_file(f)})
    base = sorted({f for f in base_changed if f in existing and is_test_file(f)} - set(own))
    sources = {f for f in (*conflicted, *(set(own_changed) & set(base_changed))) if f in existing and not is_test_file(f)}
    mapped = _map_sources(root, files, sources)
    mapped_sorted = sorted(mapped - set(own) - set(base))
    room = max(MAX_AFTER_REBASE - len(own) - len(base), 0)
    kept = mapped_sorted[:room]
    scan = sorted(set(scan_selected(root, files, [*own_changed, *conflicted])) - {*own, *base})
    return Selection(own=own, base=base, mapped=mapped_sorted, total_mapped=len(mapped_sorted) + len(own) + len(base),
                     tests=sorted({*own, *base, *kept, *scan}), limited=len(kept) < len(mapped_sorted), scan=scan)


def select_near_change(root: Path, changed: list[str], previous_failed: list[str]) -> Selection:
    """The tests of a local test check (`runtime/local_tests.py`). `own`: the test files `changed` adds or edits.
    `base`: the test files that failed in the previous attempt and still exist. `mapped`: for each changed source file
    the tests that import it directly (one level) and the tests with the matching name. At most MAX_AFTER_REBASE
    files: `own` and `base` always run, `mapped` fills the rest in name order."""
    files = _walk(root)
    existing = set(files)
    own = sorted({f for f in changed if f in existing and is_test_file(f)})
    # a runner prints the path relative to where it ran (`tests/test_x.py` for `server/tests/test_x.py`)
    failed = {p.removeprefix("./") for p in previous_failed if p}
    base = sorted({f for f in files if is_test_file(f) and any(f == p or f.endswith("/" + p) for p in failed)} - set(own))
    sources = {f for f in changed if f in existing and not is_test_file(f)}
    mapped_sorted = sorted(_map_sources(root, files, sources) - set(own) - set(base))
    room = max(MAX_AFTER_REBASE - len(own) - len(base), 0)
    kept = mapped_sorted[:room]
    scan = sorted(set(scan_selected(root, files, changed)) - {*own, *base})
    return Selection(own=own, base=base, mapped=mapped_sorted, total_mapped=len(mapped_sorted) + len(own) + len(base),
                     tests=sorted({*own, *base, *kept, *scan}), limited=len(kept) < len(mapped_sorted), scan=scan)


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


_PM_TEST = re.compile(r"^\s*(npm|pnpm|yarn|bun)\s+(run\s+)?test\b")
_RUNNER_WRAPPERS = {"cross-env", "env", "npx", "dotenv", "exec", "dlx"}


def _script_runner(root: Path, cwd: str) -> str | None:
    """#801: `"vitest"` or `"jest"` when `<root>/<cwd>/package.json` has a `scripts.test` whose last command is that runner
    (behind simple wrappers such as `cross-env X=1`) and picks no reporter of its own; None for anything else (a shell
    script, `turbo`, `nx`, a missing or broken file)."""
    try:
        data = json.loads((root / cwd / "package.json").read_text(encoding="utf-8"))
        script = data["scripts"]["test"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(script, str) or re.search(r"--reporters?\b", script):
        return None
    last = [p for p in re.split(r"&&|;", script) if p.strip()]
    if not last:
        return None
    try:
        tokens = shlex.split(last[-1])
    except ValueError:
        return None
    for tok in tokens:
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tok) or tok in _RUNNER_WRAPPERS:
            continue
        name = tok.rsplit("/", 1)[-1]
        return name if name in ("vitest", "jest") else None
    return None


def reporter_args(runner: str) -> str:
    """The flags that add mifal's progress reporter to a vitest or jest command, keeping the default reporter."""
    from .progress import JEST_REPORTER, VITEST_REPORTER

    if runner == "jest":
        return f"--reporters=default --reporters={shlex.quote(str(JEST_REPORTER))}"
    return f"--reporter=default --reporter={shlex.quote(str(VITEST_REPORTER))}"


def script_reporter_args(root: Path, cwd: str = "") -> str | None:
    """`reporter_args` for the test script of `<root>/<cwd>/package.json`, None when it is not a plain vitest/jest call."""
    runner = _script_runner(root, cwd)
    return reporter_args(runner) if runner else None


def _with_reporter(cmd: str, root: Path | None = None, cwd: str = "") -> str:
    """#303: a vitest or jest command named in the command text also writes live progress (`MIFAL_PROGRESS_FILE`) through
    mifal's reporter. #801: so does `npm test` (or pnpm, yarn, bun) when `root` is given and the folder's `scripts.test`
    runs vitest or jest. Unchanged when the command picks its own reporter or the runner is hidden behind another script."""
    if re.search(r"--reporters?\b", cmd):
        return cmd
    if re.search(r"\bvitest\b", cmd):
        return f"{cmd} {reporter_args('vitest')}"
    if re.search(r"\bjest\b", cmd):
        return f"{cmd} {reporter_args('jest')}"
    if root is not None and _PM_TEST.match(cmd):
        args = script_reporter_args(root, cwd)
        if args:
            return f"{cmd} {args}"
    return cmd


def build_commands(
    base_command: str, tests: list[str], quarantined: list[str] | None = None, *, progress: bool = False,
    root: Path | None = None,
) -> list[ShellCommand]:
    """The repo's test command narrowed to `tests`: one command per part of it whose runner is known (pytest, vitest,
    jest, `npm test`) and that has tests under its directory. [] when nothing can be narrowed. A quarantined pytest test
    (docs/flaky-tests.md) is deselected, and so are the `perf` tests (a command without its own `-m`)."""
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
            # speed is measured in the non-blocking `perf` step (docs/ci.md): an own `-m EXPR` gets `and not perf`
            # only after the `pytest` token: `python -m pytest` has an `-m` that is python's own
            pos = re.search(r"\bpytest\b", cmd).end()  # type: ignore[union-attr]  # _runner matched it
            m = re.search(r"""(\s-m\s+)("[^"]*"|'[^']*'|\S+)""", cmd[pos:])
            if m is None:
                quoted += ' -m "not perf"'
            elif "perf" not in m.group(2):
                expr = shlex.split(m.group(2))[0]
                cmd = (cmd[:pos + m.start()] + m.group(1) + shlex.quote(f"({expr}) and not perf")
                       + cmd[pos + m.end():])
        if kind == "js" and re.search(r"\b(npm|pnpm|yarn|bun)\b", cmd) and "vitest" not in cmd and "jest" not in cmd:
            cmd = f"{cmd} -- {quoted}"
        else:
            cmd = f"{cmd} {quoted}"
        if progress and kind == "js":
            cmd = _with_reporter(cmd, root, cwd)
        out.append(ShellCommand(cwd=cwd, command=cmd))
    return out


def build_node_commands(base_command: str, ids: list[str], quarantined: list[str] | None = None) -> list[ShellCommand]:
    """The repo's test command narrowed to exact pytest node ids (`path::name`), for a rerun of known flaky tests. Every
    id must land in a pytest part of the command (with one such part, all of them do); [] otherwise: the caller runs
    the whole check. A quarantined test among the ids is deselected."""
    if not ids or any("::" not in i or i.startswith("-") for i in ids):
        return []
    segs = [(cwd, cmd) for cwd, cmd in _segments(base_command) if _runner(cmd) == "pytest"]
    if not segs:
        return []
    placed: list[list[str]] = [[] for _ in segs]
    for i in ids:
        home = 0 if len(segs) == 1 else next(
            (n for n, (cwd, _) in enumerate(segs) if cwd and i.startswith(f"{cwd}/")), None)
        if home is None:
            return []
        cwd = segs[home][0]
        placed[home].append(i[len(cwd) + 1:] if cwd and i.startswith(f"{cwd}/") else i)
    out: list[ShellCommand] = []
    for (cwd, cmd), mine in zip(segs, placed):
        if not mine:
            continue
        skip = [q for q in (quarantined or []) if q in mine]
        out.append(ShellCommand(cwd=cwd, command=f"{cmd} " + " ".join(shlex.quote(t) for t in mine)
                                + "".join(f" --deselect {shlex.quote(q)}" for q in skip)))
    return out


def join_commands(cmds: list[ShellCommand]) -> str:
    """One shell line for `MIFAL_TEST_CMD`: the commands joined by `&&`, each in its directory."""
    return " && ".join(f"(cd {shlex.quote(c.cwd)} && {c.command})" if c.cwd else c.command for c in cmds)
