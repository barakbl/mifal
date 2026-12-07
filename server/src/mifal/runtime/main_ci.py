"""What main's own GitHub CI already says about a test (#472, docs/repo-knowledge.md §7).

When Run tests finds failures it asks "did they already fail on the base commit?". If the base commit has a finished CI
run with a JUnit report of the full suite, that run answers it and no local baseline is needed. Anything short of a
clear answer (checks still running, no report, a test the report does not list) is `unknown`: the caller falls back to
the local baseline for those ids only."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

from . import junit
from .ports import GitHubError

log = logging.getLogger("mifal.main_ci")


@dataclass
class MainCiAnswer:
    failed: list[str] = field(default_factory=list)  # ids that fail on the base (as the branch names them)
    passed: list[str] = field(default_factory=list)  # ids that ran there and passed
    unknown: list[str] = field(default_factory=list)  # ids the report does not list


def _same(a: str, b: str) -> bool:
    """The same test, tolerant of a path prefix (`server/tests/x.py::t` vs `tests/x.py::t`)."""
    return a == b or a.endswith("/" + b) or b.endswith("/" + a)


def _find(results: dict[str, bool], test_id: str) -> bool | None:
    """Whether the report lists `test_id` as failed (True) or passed (False); None when it does not list it."""
    if test_id in results:
        return results[test_id]
    hits = [failed for nid, failed in results.items() if _same(nid, test_id)]
    if not hits:
        return None
    return any(hits)


class MainCi:
    """Reads the finished CI run of a commit once; the parsed report is cached per sha (a run reads many ids)."""

    def __init__(self) -> None:
        self._reports: dict[str, dict[str, bool]] = {}

    async def _results(self, hub: Any, sha: str) -> dict[str, bool] | None:
        from .. import merge_ci  # not at module level: merge_ci imports the runtime package
        from .. import merge_manager as mm

        if sha in self._reports:
            return self._reports[sha]
        checks = mm.counted(await asyncio.to_thread(hub.list_checks, sha))
        if not checks or any(c.state == "pending" for c in checks):
            return None  # no CI, or it still runs: it has no answer yet
        run_id, _ = merge_ci.run_id_of(checks)
        if run_id is None:
            return None
        report = await asyncio.to_thread(hub.run_report, run_id, merge_ci.TEST_REPORT)
        if report is None:
            return None
        try:
            parsed = junit.parse_junit(report)
        except ValueError as exc:
            log.info("main's CI report of %s is unreadable: %s", sha[:7], exc)
            return None
        if not parsed:
            return None
        results = {r.nodeid: r.failed for r in parsed}
        self._reports[sha] = results
        return results

    async def answer(self, hub: Any, sha: str, ids: list[str]) -> MainCiAnswer | None:
        """main's answer for `ids` at `sha`, None when its CI has no usable report. Never raises."""
        if hub is None or not sha or not ids:
            return None
        try:
            results = await self._results(hub, sha)
        except GitHubError as exc:
            log.info("main's CI for %s could not be read: %s", sha[:7], exc)
            return None
        except Exception:  # noqa: BLE001 - a best-effort shortcut: the local baseline decides then
            log.exception("main's CI for %s could not be read", sha[:7])
            return None
        if results is None:
            return None
        out = MainCiAnswer()
        for i in ids:
            hit = _find(results, i)
            (out.unknown if hit is None else out.failed if hit else out.passed).append(i)
        return out
