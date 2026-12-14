"""#839: Backlog keeps the board, "Back to Triage" is explicit, a run cancelled before it started is no column."""

from __future__ import annotations

import asyncio

from api_helpers import set_features
from engine_stubs import Harness
from sqlmodel import Session, select

from mifal import board as board_mod
from mifal.db import IssueRow, RunRow
from mifal.home import open_home
from mifal.runtime.runindex import is_cancelled_unstarted
from mifal.schemas import MoveIssueRequest


def make(tmp_path, umbrellas: bool = False) -> Harness:
    h = Harness(tmp_path, defaults={})
    if umbrellas:
        home = open_home()
        object.__setattr__(h.project, "home", home.root)
        set_features(home, umbrellas=True)
    return h


def card(h: Harness, number: int):
    board = board_mod.build_board(h.project, h.engine, h.rt, "default")
    return next((c for c in board.cards if c.number == number), None)


def row(h: Harness, number: int) -> IssueRow:
    with Session(h.engine) as s:
        r = s.get(IssueRow, number)
        assert r is not None
        s.expunge(r)
        return r


def labels(h: Harness, number: int) -> list[str]:
    return list(h.gh.get_issue(number).labels)


def test_a_queued_ticket_moved_to_backlog_keeps_its_board_and_is_not_failed(tmp_path):
    async def main():
        h = make(tmp_path)
        n = h.issue("a", labels=())
        await h.rt.sync_now()
        await h.rt.move_issue(n, MoveIssueRequest(to="ready", workflow="default"))
        queued = h.record(n)
        assert queued.status == "queued"

        await h.rt.move_issue(n, MoveIssueRequest(to="backlog", workflow="default"))

        assert row(h, n).workflow_id == "default"
        assert "mifal:wf:default" in labels(h, n) and "mifal:ready" not in labels(h, n)
        rec = h.record(n)
        assert rec.status == "cancelled" and not rec.started_at  # the record stays for history
        c = card(h, n)
        assert c is not None and c.column == "backlog" and c.run is None and c.workflow_id == "default"
        assert h.paths.list_seqs(str(n)) == [queued.seq]
        await h.rt.stop()

    asyncio.run(main())


def test_back_to_triage_removes_the_claim(tmp_path):
    async def main():
        h = make(tmp_path)
        n = h.issue("a", labels=())
        await h.rt.sync_now()
        await h.rt.move_issue(n, MoveIssueRequest(to="backlog", workflow="default"))
        assert row(h, n).workflow_id == "default"

        await h.rt.move_issue(n, MoveIssueRequest(to="triage"))

        assert row(h, n).workflow_id is None
        assert not [x for x in labels(h, n) if x.startswith("mifal:wf:")]
        await h.rt.stop()

    asyncio.run(main())


def test_backlog_without_a_workflow_still_returns_to_triage(tmp_path):
    async def main():
        h = make(tmp_path)
        n = h.issue("a", labels=())
        await h.rt.sync_now()
        await h.rt.move_issue(n, MoveIssueRequest(to="backlog", workflow="default"))
        await h.rt.move_issue(n, MoveIssueRequest(to="backlog"))
        assert row(h, n).workflow_id is None
        await h.rt.stop()

    asyncio.run(main())


def test_a_cancelled_never_started_run_is_ignored_but_a_started_one_shows(tmp_path):
    assert is_cancelled_unstarted("issue", "cancelled", None)
    assert not is_cancelled_unstarted("issue", "cancelled", "2026-12-14T10:00:00Z")
    assert not is_cancelled_unstarted("issue", "failed", None)
    assert not is_cancelled_unstarted("feedback", "cancelled", None)

    async def main():
        h = make(tmp_path)
        n = h.issue("a", labels=())
        await h.rt.sync_now()
        await h.rt.move_issue(n, MoveIssueRequest(to="ready", workflow="default"))
        await h.rt.claim_issue(n, "default")  # held while queued: the run is cancelled before it starts
        assert card(h, n).column == "backlog"
        assert h.rt.index.latest_for_issue(n) is None

        with Session(h.engine) as s:  # the same run, but it had started
            r = s.exec(select(RunRow)).first()
            r.started_at = "2026-12-14T10:00:00Z"
            s.add(r)
            s.commit()
        assert card(h, n).column == "failed"
        assert h.rt.index.latest_for_issue(n) is not None
        await h.rt.stop()

    asyncio.run(main())


def test_umbrella_to_backlog_holds_open_sub_tickets_and_ready_queues_them_again(tmp_path):
    async def main():
        h = make(tmp_path, umbrellas=True)
        a, b, done = h.issue("a", labels=()), h.issue("b", labels=()), h.issue("done", labels=())
        u = h.issue("umbrella", labels=())
        h.gh.set_sub_issues(u, [a, b, done])
        h.gh.close_issue(done)
        await h.rt.start()
        await h.rt.pause()  # nothing starts: the queued runs stay queued
        await h.rt.sync_now()
        await h.rt.move_issue(u, MoveIssueRequest(to="ready", workflow="default"))
        assert h.record(a).status == "queued" and h.record(b).status == "queued"

        await h.rt.move_issue(u, MoveIssueRequest(to="backlog", workflow="default", hold_sub_tickets=True))

        for n in (a, b):
            assert h.record(n).status == "cancelled"
            assert row(h, n).workflow_id == "default"
            assert card(h, n).column == "backlog"
        assert not [x for x in labels(h, done) if x.startswith("mifal:wf:")]  # a closed sub-ticket is left alone
        assert row(h, u).workflow_id == "default" and not row(h, u).tracking

        await h.rt.move_issue(u, MoveIssueRequest(to="ready", workflow="default"))
        assert h.record(a).status == "queued" and h.record(b).status == "queued"
        assert h.record(a).seq == 2 and h.record(b).seq == 2
        await h.rt.stop()

    asyncio.run(main())


def test_umbrella_to_backlog_only_the_umbrella_leaves_the_sub_tickets_queued(tmp_path):
    async def main():
        h = make(tmp_path, umbrellas=True)
        a = h.issue("a", labels=())
        u = h.issue("umbrella", labels=())
        h.gh.set_sub_issues(u, [a])
        await h.rt.start()
        await h.rt.pause()
        await h.rt.sync_now()
        await h.rt.move_issue(u, MoveIssueRequest(to="ready", workflow="default"))
        await h.rt.move_issue(u, MoveIssueRequest(to="backlog", workflow="default"))
        assert h.record(a).status == "queued"
        await h.rt.stop()

    asyncio.run(main())


def test_a_retry_held_in_backlog_is_not_put_back_in_failed_by_the_earlier_failure(tmp_path):
    async def main():
        h = make(tmp_path)
        n = h.issue("a", labels=())
        await h.rt.sync_now()
        await h.rt.move_issue(n, MoveIssueRequest(to="ready", workflow="default"))
        with Session(h.engine) as s:  # run 1 ran and failed
            r = s.exec(select(RunRow)).first()
            r.started_at = "2026-12-14T10:00:00Z"
            r.status = "failed"
            s.add(r)
            s.commit()
        await h.rt.claim_issue(n, "default")  # out of Ready, then back in: a retry
        await h.rt.move_issue(n, MoveIssueRequest(to="ready", workflow="default"))  # retry: a new queued run
        with Session(h.engine) as s:
            assert len(s.exec(select(RunRow)).all()) == 2

        await h.rt.move_issue(n, MoveIssueRequest(to="backlog", workflow="default"))

        c = card(h, n)
        assert c is not None and c.column == "backlog" and c.run is None
        await h.rt.stop()

    asyncio.run(main())
