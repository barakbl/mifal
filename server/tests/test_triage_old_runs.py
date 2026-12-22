"""#1311: a run decides about an untriaged ticket only when it is active or was created after the ticket's
`arrived_at`. A ticket sent back to Triage stays there whatever its old runs were."""

from __future__ import annotations

import logging
from datetime import timedelta

import pytest
from engine_stubs import Harness
from sqlmodel import Session, select
from test_triage import START, Clock, _harness, _new, _ready, _row, run

from mifal import triage
from mifal.db import IssueRow, RunRow, SettingRow, TriageRow


def _stamp(clock: Clock, **kw: float) -> str:
    return (clock.now + timedelta(**kw)).isoformat()


def _make_run(h: Harness, n: int, status: str, created_at: str) -> None:
    """A run of the ticket with this status and creation time (the run hook may settle the row: tests reopen it)."""
    rec = h.rt.create_run("issue", str(n), workflow_id="docs")
    rec = rec.model_copy(update={"status": status, "created_at": created_at})
    h.rt.paths.run_json(str(n), rec.seq).write_text(rec.model_dump_json(), encoding="utf-8")  # the index reads run.json
    h.rt.index.upsert(rec)


def _back(h: Harness, clock: Clock, n: int, status: str) -> None:
    """The ticket had a run (created before it came back) and was sent back to Triage."""
    _make_run(h, n, status, _stamp(clock, minutes=-5))
    triage.reopen(h.rt, n)


@pytest.mark.parametrize("status", ["cancelled", "failed", "succeeded"])
def test_a_ticket_sent_back_to_triage_stays_there_whatever_its_old_run(tmp_path, status):
    async def main():
        h, clock = _harness(tmp_path)
        await _ready(h)
        n = _new(h)
        await h.run_to_idle()
        clock.advance(hours=1)
        _back(h, clock, n, status)
        for _ in range(2):
            await h.rt.sync_now()
            await h.run_to_idle()
        assert _row(h, n).state == "untriaged"
        listing = triage.list_tickets(h.rt, "r")
        assert [t.number for t in listing.items] == [n] and listing.untriaged_count == 1

    run(main())


def test_such_a_ticket_can_be_assigned_seen_on_the_board_and_undone(tmp_path):
    async def main():
        h, clock = _harness(tmp_path)
        await _ready(h)
        n = _new(h)
        await h.run_to_idle()
        clock.advance(hours=1)
        _back(h, clock, n, "cancelled")
        await triage.triage_one(h.rt, n, "docs", "normal", [])
        with Session(h.engine) as s:
            assert s.get(IssueRow, n).workflow_id == "docs"
        assert _row(h, n).state == "triaged"
        await triage.undo_one(h.rt, n)  # the old run does not block the undo
        assert _row(h, n).state == "untriaged"
        with Session(h.engine) as s:
            assert s.get(IssueRow, n).workflow_id is None

    run(main())


def test_such_a_ticket_can_be_closed_from_triage_and_reopened_with_undo(tmp_path):
    async def main():
        h, clock = _harness(tmp_path)
        await _ready(h)
        n = _new(h)
        await h.run_to_idle()
        clock.advance(hours=1)
        _back(h, clock, n, "failed")
        await triage.close_one(h.rt, n, "not_planned", None, None)
        assert _row(h, n).via == "closed"
        await triage.undo_one(h.rt, n)
        assert _row(h, n).state == "untriaged"

    run(main())


def test_apply_suggestions_includes_such_a_ticket(tmp_path):
    async def main():
        h, clock = _harness(tmp_path)
        await _ready(h)
        a, b = _new(h, "A", body="[fake:board=docs]"), _new(h, "B", body="[fake:board=docs]")
        await h.run_to_idle()
        clock.advance(hours=1)
        _back(h, clock, b, "succeeded")
        res = await triage.apply_suggestions(h.rt, [a, b])
        assert sorted(res.applied) == sorted([a, b]) and res.skipped == []

    run(main())


def test_a_run_created_after_arrival_settles_and_an_active_one_always_does(tmp_path):
    async def main():
        h, clock = _harness(tmp_path)
        await _ready(h)
        late, active, old = (_new(h, t) for t in ("late", "active", "old"))
        await h.run_to_idle()
        clock.advance(hours=1)
        for n in (late, active, old):
            triage.reopen(h.rt, n)
        for n in (late, active, old):  # reopen only resets settled rows: put them back by hand
            with Session(h.engine) as s:
                r = s.get(TriageRow, n)
                r.state, r.via, r.arrived_at = "untriaged", None, START + timedelta(hours=1)
                s.add(r)
                s.commit()
        _make_run(h, late, "cancelled", _stamp(clock, minutes=5))
        _make_run(h, active, "running", _stamp(clock, minutes=-30))
        _make_run(h, old, "cancelled", _stamp(clock, minutes=-30))
        for n in (late, active, old):
            with Session(h.engine) as s:
                r = s.get(TriageRow, n)
                r.state, r.via, r.board = "untriaged", None, None
                s.add(r)
                s.commit()
        triage.reconcile(h.rt)
        assert _row(h, late).via == "run" and _row(h, active).via == "run"
        assert _row(h, old).state == "untriaged"

    run(main())


def test_restore_hidden_brings_back_only_the_tickets_an_old_run_hid(tmp_path, caplog):
    async def main():
        h, clock = _harness(tmp_path)
        await _ready(h)
        names = ("hidden", "late", "board", "closed", "active")
        hidden, late, board, closed, active = (_new(h, t) for t in names)
        await h.run_to_idle()
        arrived = START + timedelta(hours=1)
        clock.advance(hours=2)
        _make_run(h, hidden, "cancelled", _stamp(clock, hours=-1.5))
        _make_run(h, late, "cancelled", _stamp(clock, hours=-0.5))
        _make_run(h, board, "cancelled", _stamp(clock, hours=-1.5))
        _make_run(h, closed, "cancelled", _stamp(clock, hours=-1.5))
        _make_run(h, active, "running", _stamp(clock, hours=-1.5))
        with Session(h.engine) as s:
            for n in (hidden, late, board, closed, active):
                r = s.get(TriageRow, n)
                r.state, r.via, r.arrived_at = "triaged", "run", arrived
                r.board = "docs" if n == board else None
                r.suggestion_json = '{"board": "docs"}' if n == hidden else r.suggestion_json
                s.add(r)
            s.get(IssueRow, closed).state = "closed"
            s.get(IssueRow, board).workflow_id = "docs"
            s.add(s.get(IssueRow, closed))
            s.add(s.get(IssueRow, board))
            s.delete(s.get(SettingRow, triage.RESTORE_KEY)) if s.get(SettingRow, triage.RESTORE_KEY) else None
            s.commit()
        before = {n: _row(h, n).model_dump() for n in (late, board, closed, active)}
        with caplog.at_level(logging.INFO, logger="mifal.triage"):
            triage.restore_hidden(h.rt)
        row = _row(h, hidden)
        assert row.state == "untriaged" and row.via is None and row.arrived_at.replace(tzinfo=None) == arrived.replace(tzinfo=None)
        assert row.suggestion_json == '{"board": "docs"}'
        said = " ".join(r.getMessage() for r in caplog.records if r.name == "mifal.triage")
        assert f"#{hidden}" in said and f"#{late}" not in said
        for n, was in before.items():
            assert _row(h, n).model_dump() == was
        after = _row(h, hidden).model_dump()
        triage.restore_hidden(h.rt)  # a second start changes nothing
        assert _row(h, hidden).model_dump() == after
        await h.run_to_idle()

    run(main())
