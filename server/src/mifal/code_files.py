"""What counts as a code file, and how a change is sized (#1387). One rule for the Planner comparison on the dashboard
(`dashboard_planner.py`, #1382) and the Lab's bench (`lab_bench.py`): tests, docs, lock files and generated files are not
code files."""

from __future__ import annotations

from pathlib import PurePosixPath

from .risk_diff import GENERATED_GLOBS, glob_match
from .runtime.brief import _LOCKFILES
from .runtime.local_tests import is_doc
from .runtime.where_to_look import is_test_file

#: (key, fewest, most) merged code files
SIZES = (("1-3", 1, 3), ("4-8", 4, 8), ("9+", 9, 10**9))


def is_code_file(path: str) -> bool:
    name = PurePosixPath(path).name
    return not (
        is_test_file(path) or is_doc(path) or name in _LOCKFILES or any(glob_match(g, path) for g in GENERATED_GLOBS)
    )


def size_key(n: int) -> str | None:
    """`1-3`, `4-8` or `9+` for a count of code files; None for none."""
    for key, low, high in SIZES:
        if low <= n <= high:
            return key
    return None
