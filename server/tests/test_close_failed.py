"""Close a failed task with an optional reason: logged, GitHub issue closed, every local trace deleted (#74)."""

from __future__ import annotations

import asyncio
import logging

import pytest
from engine_stubs import Harness

from mifal.db import IssueRow
from mifal.schemas import CloseFailedRequest
from sqlmodel import Session

FAIL = [{"match": {"role": "planner"}, "error": "boom"}]


def run(coro):
    return asyncio.run(coro)


async def failed_issue(h: Harness) -> int:
    await h.rt.start()
    n = h.issue()
    await h.run_to_idle()
    assert h.record(n).status == "failed"
    return n


def gone(h: Harness, n: int) -> bool:
    with Session(h.rt.engine) as s:
        row = s.get(IssueRow, n)
    return row is None and h.rt.index.latest_for_issue(n) is None and not h.paths.ticket_dir(str(n)).exists()


def test_close_failed_with_reason(tmp_path, caplog):
    async def main():
        h = Harness(tmp_path, responses=FAIL)
        n = await failed_issue(h)
        with caplog.at_level(logging.INFO, logger="mifal.run"):
            await h.rt.close_failed(n, CloseFailedRequest(reason="  flaky upstream  "))
        assert h.gh.get_issue(n).state == "closed"
        assert gone(h, n)
        assert any("Closed from mifal: flaky upstream" in r.getMessage() for r in caplog.records)
        await h.rt.sync_now()  # a sync pass must not bring it back
        assert gone(h, n)
        await h.rt.stop()

    run(main())


def test_close_failed_without_reason(tmp_path, caplog):
    async def main():
        h = Harness(tmp_path, responses=FAIL)
        n = await failed_issue(h)
        with caplog.at_level(logging.INFO, logger="mifal.run"):
            await h.rt.close_failed(n, CloseFailedRequest())
        assert gone(h, n) and h.gh.get_issue(n).state == "closed"
        assert any("no reason given" in r.getMessage() for r in caplog.records)
        await h.rt.stop()

    run(main())


def test_close_failed_accepts_cancelled_run(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=FAIL)
        n = await failed_issue(h)
        rec = h.record(n)
        rec.status = "cancelled"
        from mifal.runtime.runindex import save_record

        save_record(h.paths, rec)
        h.rt.index.upsert(rec)
        await h.rt.close_failed(n, CloseFailedRequest())
        assert gone(h, n)
        await h.rt.stop()

    run(main())


def test_close_failed_rejects_other_states(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        with pytest.raises(ValueError):
            await h.rt.close_failed(n, CloseFailedRequest())
        assert not gone(h, n) and h.gh.get_issue(n).state == "open"
        with pytest.raises(LookupError):
            await h.rt.close_failed(9999, CloseFailedRequest())
        await h.rt.stop()

    run(main())


def test_close_failed_github_failure_keeps_task(tmp_path):
    async def main():
        from mifal.runtime.ports import GitHubError

        h = Harness(tmp_path, responses=FAIL)
        n = await failed_issue(h)

        def boom(*a, **k):
            raise GitHubError("down")

        h.gh.close_issue = boom
        with pytest.raises(GitHubError):
            await h.rt.close_failed(n, CloseFailedRequest(reason="x"))
        assert not gone(h, n) and h.record(n).status == "failed"
        await h.rt.stop()

    run(main())


def test_close_failed_collapses_multiline_reason(tmp_path, caplog):
    async def main():
        h = Harness(tmp_path, responses=FAIL)
        n = await failed_issue(h)
        with caplog.at_level(logging.INFO, logger="mifal.run"):
            await h.rt.close_failed(n, CloseFailedRequest(reason="a\nFAKE line\n\nb"))
        msgs = [r.getMessage() for r in caplog.records if "Closed from mifal" in r.getMessage()]
        assert msgs and all("\n" not in m for m in msgs) and "a FAKE line b" in msgs[0]
        await h.rt.stop()

    run(main())
