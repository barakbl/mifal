"""Cancelling a run that never started (issue #282): it must not mark a closed ticket failed, and a cancelled queued
feedback run leaves its ticket where it was, so "Retry merge" still works on the last succeeded run."""

from __future__ import annotations

import asyncio

from engine_stubs import Harness, slow, wait_for
from sqlmodel import Session, select

from mifal.board import build_board
from mifal.db import IssueRow, RunRow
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
    assert is_withdrawn_feedback("feedback", "failed", None)  # failed before it started (#358)
    assert not is_withdrawn_feedback("feedback", "failed", "2026-12-01T00:00:00+00:00")
    assert not is_withdrawn_feedback("issue", "failed", None)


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


def test_retry_merge_after_cancelling_a_queued_feedback_run_still_looks_at_the_merge(tmp_path):
    """The user-visible outcome (#692): the cancelled feedback run does not hide the last succeeded run from Retry merge."""
    from mifal import merge_manager
    from mifal.home import load_global_settings, open_home, save_global_settings

    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        await h.rt.pause()
        await h.rt.send_back(n, "change X <!-- mifal:fake -->")
        await h.rt.cancel_issue(n)
        assert h.record(n, 2).status == "cancelled"
        home = open_home()
        object.__setattr__(h.project, "home", home.root)  # the merge manager reads its switch from the project's home
        save_global_settings(home, load_global_settings(home).model_copy(update={"merge_manager": True}))
        result = await asyncio.to_thread(
            merge_manager.run, h.project, h.engine, h.rt, h.workflow, n)
        outcome = next((o for o in result.outcomes if o.number == n), None)
        assert outcome is not None, "the card was skipped as if it had no finished run with a PR"
        assert not (outcome.detail or "").startswith("Not retried")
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


def test_a_feedback_run_that_failed_before_it_started_is_not_the_latest_run(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        await h.rt.pause()
        await h.rt.send_back(n, "change X <!-- mifal:fake -->")
        with Session(h.engine) as s:  # the run died on its setup: failed, no steps, never started
            row = s.exec(select(RunRow).where(RunRow.ticket == str(n), RunRow.seq == 2)).one()
            row.status, row.started_at = "failed", None
            s.add(row)
            s.commit()
        latest = h.rt.index.latest_for_issue(n)
        assert latest is not None and latest.seq == 1 and latest.status == "succeeded"
        board = build_board(h.project, h.engine, h.rt, h.workflow)
        card = next(c for c in board.cards if c.number == n)
        assert card.run is not None and card.run.seq == 1 and card.run.status == "succeeded"
        await h.rt.resume()  # send back is accepted again, on the run before it
        summary = await h.rt.send_back(n, "try again <!-- mifal:fake -->")
        assert summary.seq == 3 and summary.kind == "feedback"
        await h.rt.stop()

    run(main())


def test_a_feedback_run_that_failed_after_it_started_still_counts(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        await h.rt.pause()
        await h.rt.send_back(n, "change X <!-- mifal:fake -->")
        with Session(h.engine) as s:
            row = s.exec(select(RunRow).where(RunRow.ticket == str(n), RunRow.seq == 2)).one()
            row.status, row.started_at = "failed", "2026-12-01T00:00:00+00:00"
            s.add(row)
            s.commit()
        latest = h.rt.index.latest_for_issue(n)
        assert latest is not None and latest.seq == 2  # (it started: it is the ticket's state)
        await h.rt.stop()

    run(main())


def test_queued_feedback_runs_on_one_pr_read_it_once_per_pass():
    from types import SimpleNamespace

    from mifal.runtime.sync import Syncer

    def record(ticket: str, number: int):
        return SimpleNamespace(
            ticket=ticket, seq=2, status="queued", started_at=None, kind="issue",
            issue=SimpleNamespace(number=number), feedback=SimpleNamespace(kind="review", pr_number=7))

    calls: list[int] = []
    gh = SimpleNamespace(get_pr=lambda n: calls.append(n) or SimpleNamespace(state="open"))
    rt = SimpleNamespace(index=SimpleNamespace(active=lambda: [record("1", 1), record("2", 2), record("3", 3)]),
                         sync_may_touch=lambda number, started: True)
    asyncio.run(Syncer(rt)._cancel_closed_queued(gh, set()))
    assert calls == [7]
