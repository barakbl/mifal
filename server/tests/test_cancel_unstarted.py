"""Cancelling a run that never started (issue #282): it must not mark a closed ticket failed, and a cancelled queued
feedback run leaves its ticket where it was, so "Retry merge" still works on the last succeeded run."""

from __future__ import annotations

import asyncio

from engine_stubs import Harness, slow, wait_for
from sqlmodel import Session

from mifal.board import build_board
from mifal.db import IssueRow
from mifal.runtime.runindex import is_withdrawn_feedback


def run(coro):
    return asyncio.run(coro)


def close_locally(h: Harness, n: int) -> None:
    with Session(h.engine) as s:
        row = s.get(IssueRow, n)
        row.state = "closed"
        s.add(row)
        s.commit()


def test_predicate():
    assert is_withdrawn_feedback("feedback", "cancelled", None)
    assert not is_withdrawn_feedback("feedback", "cancelled", "2026-12-01T00:00:00+00:00")
    assert not is_withdrawn_feedback("issue", "cancelled", None)
    assert not is_withdrawn_feedback("feedback", "failed", None)


def test_cancel_queued_run_of_a_closed_ticket_keeps_labels(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        await h.rt.pause()
        n = h.issue()
        await h.rt.sync_now()
        assert h.record(n).status == "queued"
        close_locally(h, n)
        before = sorted(h.gh.labels_of(n))
        summary = await h.rt.cancel_issue(n)
        assert summary.status == "cancelled"
        assert "mifal:failed" not in h.gh.labels_of(n)
        assert "mifal:failed" not in before
        await h.rt.stop()

    run(main())


def test_cancel_queued_feedback_run_returns_the_ticket_to_its_state(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        first = h.record(n)
        assert first.status == "succeeded"
        await h.rt.pause()
        await h.rt.send_back(n, "change X <!-- mifal:fake -->")
        assert h.record(n, 2).status == "queued"
        before = sorted(h.gh.labels_of(n))
        await h.rt.cancel_issue(n)
        assert h.record(n, 2).status == "cancelled"
        assert sorted(h.gh.labels_of(n)) == before and "mifal:failed" not in before
        latest = h.rt.index.latest_for_issue(n)
        assert latest is not None and latest.seq == 1 and latest.status == "succeeded"
        board = build_board(h.project, h.engine, h.rt, h.workflow)
        card = next(c for c in board.cards if c.number == n)
        assert card.run is not None and card.run.seq == 1 and card.run.status == "succeeded"
        await h.rt.stop()

    run(main())


def test_cancel_running_run_still_marks_failed(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 5)])
        await h.rt.start()
        n = h.issue()
        await h.rt.sync_now()
        await wait_for(lambda: any(s.node_name == "Coder" and s.status == "running" for s in h.record(n).steps))
        await h.rt.cancel_issue(n)
        assert "mifal:failed" in h.gh.labels_of(n)
        await h.rt.stop()

    run(main())
