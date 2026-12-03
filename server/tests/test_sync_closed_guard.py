"""A closed issue is only believed after a per-issue read; a bad open list changes nothing (#338)."""

from __future__ import annotations

import asyncio
import logging

from engine_stubs import Harness
from sqlmodel import Session

from mifal.db import IssueRow
from mifal.runtime.runindex import save_record

CLAIM = "mifal:wf:default"


def run(coro):
    return asyncio.run(coro)


def hide(h: Harness, hidden: set[int]) -> None:
    """The open list lacks `hidden` while `get_issue` stays truthful."""
    real = h.gh.list_open_issues
    h.gh.list_open_issues = lambda *a, **kw: [i for i in real(*a, **kw) if i.number not in hidden]  # type: ignore[method-assign]


def removed(h: Harness) -> list[str]:
    return [c for c in h.gh._state.calls if c.startswith("remove_labels")]


def state(h: Harness, n: int) -> str | None:
    with Session(h.engine) as s:
        row = s.get(IssueRow, n)
        return row.state if row else None


def claimed(h: Harness, n: int) -> bool:
    return CLAIM in h.gh.get_issue(n).labels


def test_a_list_missing_most_issues_changes_nothing(tmp_path, caplog):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        await h.rt.pause()  # runs queue but never start
        nums = [h.issue(labels=(CLAIM,)) for _ in range(12)]
        await h.rt.sync_now()
        caplog.set_level(logging.INFO, logger="mifal.runtime")
        hide(h, set(nums[:10]))
        reads: list[int] = []
        inner = h.gh.get_issue
        h.gh.get_issue = lambda n: (reads.append(n), inner(n))[1]  # type: ignore[method-assign]
        await h.rt.sync_now()
        assert not removed(h) and len(reads) <= 1  # the guard reads at most one per pass
        assert any("not believed" in r.getMessage() for r in caplog.records if r.levelno == logging.WARNING)
        assert all(claimed(h, n) and state(h, n) == "open" for n in nums)
        for _ in range(3):  # one confirmation per pass; GitHub says open, so everything stays claimed
            await h.rt.sync_now()
        assert reads and len(set(reads)) > 1 and not removed(h)  # the guard rotates through the missing issues
        assert all(claimed(h, n) and state(h, n) == "open" for n in nums)
        await h.rt.stop()

    run(main())


def test_an_issue_missing_from_the_list_but_open_keeps_its_claim_and_runs(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        await h.rt.pause()  # runs queue but never start
        n = h.issue(labels=(CLAIM, "mifal:ready"))
        await h.rt.sync_now()  # queues a run (the engine is not started: it stays queued)
        queued = h.rt.index.latest_for_issue(n)
        assert queued is not None and queued.status == "queued"
        hide(h, {n})
        await h.rt.sync_now()
        await h.rt.sync_now()
        assert not removed(h) and claimed(h, n) and state(h, n) == "open"
        assert h.rt.index.latest_for_issue(n).status == "queued"

    run(main())


def test_a_truly_closed_issue_is_unclaimed_and_its_queued_run_cancelled(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        await h.rt.pause()  # runs queue but never start
        n = h.issue(labels=(CLAIM, "mifal:ready"))
        other = h.issue(labels=(CLAIM,))
        await h.rt.sync_now()
        h.gh.close_issue(n)
        await h.rt.sync_now()
        await h.rt.sync_now()
        latest = h.rt.index.latest_for_issue(n)
        assert latest.status == "cancelled"
        assert state(h, n) == "closed"
        assert not claimed(h, n) and claimed(h, other)

    run(main())


def test_a_failing_get_issue_defers_the_decision(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        await h.rt.pause()  # runs queue but never start
        n = h.issue(labels=(CLAIM, "mifal:ready"))
        for _ in range(4):
            h.issue(labels=(CLAIM,))
        await h.rt.sync_now()
        h.gh.close_issue(n)
        inner = h.gh.get_issue

        def broken(num):
            raise RuntimeError("boom")

        h.gh.get_issue = broken  # type: ignore[method-assign]
        await h.rt.sync_now()
        assert state(h, n) == "open" and h.rt.index.latest_for_issue(n).status == "queued"
        assert CLAIM in inner(n).labels
        h.gh.get_issue = inner  # type: ignore[method-assign]
        await h.rt.sync_now()
        await h.rt.sync_now()  # the cancel touched the issue: its row closes on the next pass
        assert h.rt.index.latest_for_issue(n).status == "cancelled" and state(h, n) == "closed"
        assert not claimed(h, n)

    run(main())


def park(h: Harness, n: int, status: str) -> None:
    """Move the issue's queued run to `status` (waiting for an answer, or running)."""
    rec = h.rt.index.latest_for_issue(n)
    assert rec is not None
    rec = rec.model_copy(update={"status": status})
    save_record(h.rt.index.paths, rec)
    h.rt.index.upsert(rec)
    assert h.rt.index.latest_for_issue(n).status == status


def test_a_hidden_but_open_issue_keeps_its_waiting_run_and_labels(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        await h.rt.pause()
        n = h.issue(labels=(CLAIM, "mifal:ready"))
        await h.rt.sync_now()
        park(h, n, "waiting")
        hide(h, {n})
        for _ in range(3):
            await h.rt.sync_now()
        assert not removed(h) and claimed(h, n) and state(h, n) == "open"
        assert h.rt.index.latest_for_issue(n).status == "waiting"

    run(main())


def test_a_truly_closed_issue_cancels_its_waiting_run(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        await h.rt.pause()
        n = h.issue(labels=(CLAIM, "mifal:ready"))
        other = h.issue(labels=(CLAIM,))
        await h.rt.sync_now()
        park(h, n, "waiting")
        h.gh.close_issue(n)
        for _ in range(3):
            await h.rt.sync_now()
        assert h.rt.index.latest_for_issue(n).status == "cancelled"
        assert not claimed(h, n) and claimed(h, other)

    run(main())


def test_a_hidden_but_open_issue_with_a_running_run_keeps_its_claim(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        await h.rt.pause()
        n = h.issue(labels=(CLAIM, "mifal:ready"))
        await h.rt.sync_now()
        park(h, n, "running")
        hide(h, {n})
        for _ in range(3):
            await h.rt.sync_now()
        assert not removed(h) and claimed(h, n) and state(h, n) == "open"
        assert h.rt.index.latest_for_issue(n).status == "running"

    run(main())
