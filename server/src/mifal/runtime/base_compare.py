"""Test-by-test comparison of a failed test check with the same check on the base commit (docs/repo-knowledge.md §6).

Pure apart from reading the JUnit file a check may have written. A wrong "pass" is worse than a wrong "fail", so every
doubt (no ids, ids cut off with the output, a run that crashed or timed out) means "unknown"."""

from __future__ import annotations

import re
from pathlib import Path

from ..schemas import CheckRunResult
from . import junit

JUNIT_FILE = "junit.xml"
JUNIT_ENV = "MIFAL_JUNIT_FILE"
#: `run-tests.sh` keeps only this many trailing characters of the output in `details.output_tail`
OUTPUT_TAIL_CAP = 4000


def failed_ids(result: CheckRunResult, step_dir: Path) -> list[str] | None:
    """The ids of the tests that failed in `result`, or None when they cannot be told.

    Order: ids already on the result, a JUnit file in `step_dir` (complete), else the failing tests named in the output
    (only when the output was not cut). A passing result has no failing tests. A result that timed out or crashed has
    unknown ones."""
    if result.failed_tests is not None:
        return list(result.failed_tests)
    if result.status == "pass":
        return []
    if result.error:
        return None
    report = step_dir / JUNIT_FILE
    if report.is_file():
        try:
            ids = [t.nodeid for t in junit.parse_junit(report.read_bytes()) if t.failed]
        except (OSError, ValueError):
            ids = []
        if ids:
            return ids
    tail = result.details.get("output_tail")
    if not isinstance(tail, str) or len(tail) >= OUTPUT_TAIL_CAP:
        return None
    ids = junit.parse_log(tail)
    if not ids or not _log_accounts_for_all(tail, ids):
        return None
    return ids


_COUNT = re.compile(r"(\d+)\s+(failed|errors?)\b")
_VITEST_TESTS = re.compile(r"^\s*Tests\s+(.*)$", re.M)
_VITEST_FILES = re.compile(r"^\s*Test Files\s+(.*)$", re.M)


def _log_accounts_for_all(tail: str, ids: list[str]) -> bool:
    """True when the runner's own summary counts exactly the failures `ids` names. Suite-level failures (a test file
    that cannot load) are not named by the log parser, so without this check they would hide behind base failures."""
    text = junit._ANSI.sub("", tail)
    vt = _VITEST_TESTS.search(text)
    if vt:
        failed = sum(int(m.group(1)) for m in _COUNT.finditer(vt.group(1)))
        files = _VITEST_FILES.search(text)
        file_failed = sum(int(m.group(1)) for m in _COUNT.finditer(files.group(1))) if files else 0
        named_files = {i.split(" > ")[0] for i in ids}
        return failed == len(ids) and file_failed <= len(named_files)
    # pytest: "=== 2 failed, 1 error, 5 passed in 1.2s ==="
    lines = [ln for ln in text.splitlines() if not ln.startswith(("FAILED", "ERROR")) and _COUNT.search(ln)]
    if not lines:
        return False
    return sum(int(m.group(1)) for m in _COUNT.finditer(lines[-1])) == len(ids)


def compare(run_ids: list[str], base_ids: list[str]) -> tuple[list[str], list[str]]:
    """(new, base): the failing tests that pass on the base, and the ones that fail there too."""
    base = set(base_ids)
    return [t for t in run_ids if t not in base], [t for t in run_ids if t in base]


def usable_base_ids(base: CheckRunResult | None, base_category: str | None) -> list[str] | None:
    """The base's failing ids when its run is a real test failure (not an environment problem or a crash)."""
    if base is None or base.status != "fail" or base.error or base_category == "environment":
        return None
    return base.failed_tests or None
