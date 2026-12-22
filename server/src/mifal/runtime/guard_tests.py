"""The repo-wide guard tests (#849): the tests that walk a source tree for a rule (`targeted_tests.is_scan_test`). With
`tests_in: ci` the Tests step runs only these before the PR: they read files and start no server, so a rule the change
breaks goes back to the Coder before the PR joins the merge line, not from CI at the end of it. A test file can also say it
is a guard: a comment line `mifal: guard` near its top (`# mifal: guard`, `// mifal: guard`). It is always in the set,
whatever the text search says, and comes first when the set is cut at `MAX_FILES`."""

from __future__ import annotations

import re
import threading
from pathlib import Path

from . import targeted_tests as tt

MAX_FILES = 40  # the safety net: a repo with many scan tests runs the first 40 (sorted), never the suite
_HEAVY = re.compile(r"\b(?:TestClient|uvicorn|subprocess|run_to_idle|playwright|webServer|chromium|tunnel|rsync)\b")
_MARK = re.compile(r"^[ \t]*(?:#|//)[ \t]*mifal:[ \t]*guard[ \t]*$", re.M)
_MARK_LINES = 30  # the comment sits near the top: a docstring or the imports may come first
_CACHE_MAX = 8
_cache: dict[str, list[str]] = {}
_lock = threading.Lock()


def find(root: Path, changed: list[str] | None = None, *, key: str | None = None) -> list[str]:
    """The scan test files of the checkout at `root` (python and web), sorted. `key` (the base commit) caches the list
    of the base tree; the test files `changed` (added or edited on the branch) that are scan tests join it, so a new guard
    test is covered, and a changed file that stopped being one leaves it."""
    base = None
    if key is not None:
        with _lock:
            base = _cache.get(key)
    if base is None:
        base = _scan(root, tt._walk(root))
        if key is not None:
            with _lock:
                if len(_cache) >= _CACHE_MAX:
                    _cache.pop(next(iter(_cache)))
                _cache[key] = base
    out = set(base)
    for f in changed or []:
        out.discard(f)
        if (root / f).is_file():
            out.update(_scan(root, [f]))
    ordered = sorted(out)
    if len(ordered) > MAX_FILES:  # the cut keeps the marked files first
        marked = [f for f in ordered if is_marked(tt._read(root, f))]
        ordered = marked + [f for f in ordered if f not in set(marked)]
        ordered = sorted(ordered[:MAX_FILES])
    return ordered


def is_marked(src: str | None) -> bool:
    """Whether the source says it is a guard: a `mifal: guard` comment line in its first lines."""
    if not src:
        return False
    return bool(_MARK.search("\n".join(src.splitlines()[:_MARK_LINES])))


def _scan(root: Path, files: list[str]) -> list[str]:
    out = []
    for f in files:
        if not tt.is_test_file(f):
            continue
        src = tt._read(root, f)
        if not src:
            continue
        scan = tt.is_scan_test(src, f) and not _HEAVY.search(src) and (not f.endswith(".py") or "__file__" in src)
        if is_marked(src) or scan:
            out.append(f)
    return sorted(out)


def summary(files: list[str], seconds: float) -> str:
    """The step summary: what ran and how long it took."""
    names = ", ".join(Path(f).name for f in files[:6]) + (f" and {len(files) - 6} more" if len(files) > 6 else "")
    n = len(files)
    return f"Ran {n} repo-wide guard test file{'s' if n != 1 else ''} in {seconds:.1f} s: {names}. CI runs the rest"
