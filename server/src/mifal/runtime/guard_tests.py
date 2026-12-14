"""The repo-wide guard tests (#849): the tests that walk a source tree for a rule (`targeted_tests.is_scan_test`). With
`tests_in: ci` the Tests step runs only these before the PR: they read files and start no server, so a rule the change
breaks goes back to the Coder before the PR joins the merge line, not from CI at the end of it."""

from __future__ import annotations

import re
import threading
from pathlib import Path

from . import targeted_tests as tt

MAX_FILES = 40  # the safety net: a repo with many scan tests runs the first 40 (sorted), never the suite
_HEAVY = re.compile(r"\b(?:TestClient|uvicorn|subprocess|run_to_idle|playwright|webServer|chromium|tunnel|rsync)\b")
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
    return sorted(out)[:MAX_FILES]


def _scan(root: Path, files: list[str]) -> list[str]:
    out = []
    for f in files:
        if not tt.is_test_file(f):
            continue
        src = tt._read(root, f)
        if src and tt.is_scan_test(src, f) and not _HEAVY.search(src) and (not f.endswith(".py") or "__file__" in src):
            out.append(f)
    return sorted(out)


def summary(files: list[str], seconds: float) -> str:
    """The step summary: what ran and how long it took."""
    names = ", ".join(Path(f).name for f in files[:6]) + (f" and {len(files) - 6} more" if len(files) > 6 else "")
    n = len(files)
    return f"Ran {n} repo-wide guard test file{'s' if n != 1 else ''} in {seconds:.1f} s: {names}. CI runs the rest"
