"""Triage (docs/triage.md): intake of new issues, the Haiku suggestion, triage, bulk apply and undo.

A fake clock drives the undo window; the suggestion job is a side job of the runtime that `run_to_idle` awaits."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest
from engine_stubs import Harness
from sqlmodel import Session

from mifal import triage
from mifal.db import IssueRow, TriageRow
from mifal.runtime.ports import GitHubError
from mifal.schemas import MoveIssueRequest

START = datetime.now(timezone.utc)


_STARTED: list[Harness] = []


def run(coro):
    """Runs the scenario and stops every runtime it started, so no task or thread is left behind."""

    async def guarded():
        try:
            return await coro
        finally:
            while _STARTED:
                await _STARTED.pop().rt.stop()

    return asyncio.run(guarded())


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kw: float) -> None:
        self.now += timedelta(**kw)


def _harness(tmp_path, **kw) -> tuple[Harness, Clock]:
    h = Harness(tmp_path, **kw)
    h.add_workflow("docs", trigger="mifal:docs-ready")
    clock = Clock()
    h.rt.triage_clock = clock
    return h, clock


async def _ready(h: Harness) -> None:
    """The first pass sets the watermark: what is on GitHub now is not new."""
    await h.rt.start()
    _STARTED.append(h)
    await h.rt.sync_now()


def _new(h: Harness, title: str = "Docs are wrong", body: str = "", **kw) -> int:
    return h.gh.add_issue(title, body=body, labels=kw.pop("labels", ()), **kw).number


def _row(h: Harness, number: int) -> TriageRow | None:
    with Session(h.engine) as s:
        return s.get(TriageRow, number)


def _drain(q) -> list[dict]:
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out


# ---- intake -------------------------------------------------------------------------------------------------


def test_only_a_new_issue_of_someone_else_becomes_untriaged(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        before = _new(h, "Old issue")
        await _ready(h)
        q = h.bus.subscribe()
        fresh = _new(h, "New issue")
        by_mifal = _new(h, "By mifal", labels=("mifal:ready",))
        marked = _new(h, "Marked", body="text\n<!-- mifal:design 1 -->")
        recorded = _new(h, "Recorded")
        triage.mark_mifal_created(h.engine, recorded)
        await h.run_to_idle()
        assert _row(h, fresh) is not None
        for number in (before, by_mifal, marked, recorded):
            assert _row(h, number) is None
        events = _drain(q)
        assert [e["number"] for e in events if e["type"] == "triage_new"] == [fresh]
        assert any(e["type"] == "triage" for e in events)
        await h.run_to_idle()  # a second pass creates nothing new
        assert [t.number for t in triage.list_tickets(h.rt, "r").items] == [fresh]

    run(main())


def test_an_issue_that_was_there_before_the_first_pass_is_not_new(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        _new(h)
        await h.rt.start()
        _STARTED.append(h)
        await h.run_to_idle()
        assert triage.list_tickets(h.rt, "r").untriaged_count == 0

    run(main())


# ---- the suggestion -----------------------------------------------------------------------------------------


def test_a_sure_suggestion_is_stored_with_two_runner_ups(tmp_path):
    answer = {
        "board": "docs", "reason": "It is about the docs.", "confidence": 0.8,
        "runner_ups": [
            {"board": "default", "confidence": 0.15}, {"board": "nowhere", "confidence": 0.4},
            {"board": "docs", "confidence": 0.3}, {"board": "default", "confidence": 0.12},
        ],
    }

    async def main():
        h, _ = _harness(tmp_path, responses=[{"match": {"role": "triager"}, "structured": answer}])
        await _ready(h)
        n = _new(h)
        await h.run_to_idle()
        s = triage.list_tickets(h.rt, "r").items[0].suggestion
        assert s is not None and s.board == "docs" and s.confidence == 0.8
        assert [(u.board, u.confidence) for u in s.runner_ups] == [("default", 0.15)]
        assert n == triage.list_tickets(h.rt, "r").items[0].number

    run(main())


def test_the_fake_triager_picks_the_marked_board(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        _new(h, body="Fix the page [fake:board=docs]")
        await h.run_to_idle()
        item = triage.list_tickets(h.rt, "r").items[0]
        assert item.suggestion is not None and item.suggestion.board == "docs"

    run(main())


def test_a_suggestion_waits_for_a_card_that_is_not_cached_yet(tmp_path, monkeypatch):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        monkeypatch.setattr(triage, "_ROW_WAIT_S", 30.0)
        monkeypatch.setattr(triage, "_ROW_POLL_S", 0.01)
        n = _new(h, body="Fix the page [fake:board=docs]")
        with Session(h.engine) as s:  # arrived (untriaged) but the card is not cached yet
            s.add(TriageRow(number=n, arrived_at=START))
            s.commit()
        task = asyncio.ensure_future(triage.suggest(h.rt, n))
        await asyncio.sleep(0)
        assert not task.done()  # waiting for the row
        await h.rt.sync_now()  # the card arrives
        await asyncio.wait_for(task, 60)
        row = _row(h, n)
        assert row is not None and row.suggestion_json is not None and json.loads(row.suggestion_json)["board"] == "docs"

    run(main())


def test_a_card_that_never_arrives_stores_nothing_and_says_so(tmp_path, monkeypatch, caplog):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        monkeypatch.setattr(triage, "_ROW_WAIT_S", 0.05)
        monkeypatch.setattr(triage, "_ROW_POLL_S", 0.01)
        with Session(h.engine) as s:
            s.add(TriageRow(number=999, arrived_at=START))
            s.commit()
        with caplog.at_level("INFO"):
            await triage.suggest(h.rt, 999)
        row = _row(h, 999)
        assert row is not None and row.suggestion_json is None
        assert "#999" in caplog.text and "not in the issues cache" in caplog.text

    run(main())


@pytest.mark.parametrize("script", [
    {"structured": {"board": "docs", "reason": "?", "confidence": 0.3}},  # unsure
    {"structured": {"board": "nowhere", "reason": "?", "confidence": 0.9}},  # unknown board
    {"structured": {"board": "docs"}},  # unusable
    {"error": "Haiku is down"},
    {"limit": "agent_timeout"},  # slow
    {"usage_limit": "You've hit your 5-hour limit · resets 7:20pm (Asia/Jerusalem) (HTTP 429)"},
])
def test_no_suggestion_when_haiku_fails_is_slow_or_unsure_and_the_ticket_is_still_listed(tmp_path, script):
    async def main():
        h, _ = _harness(tmp_path, responses=[{"match": {"role": "triager"}, **script}])
        await _ready(h)
        n = _new(h)
        await h.run_to_idle()
        item = triage.list_tickets(h.rt, "r").items[0]
        assert item.number == n and item.suggestion is None
        assert _row(h, n).suggestion_json is None  # type: ignore[union-attr]

    run(main())


# ---- triage -------------------------------------------------------------------------------------------------


def test_nothing_is_assigned_until_the_owner_triages(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        n = _new(h, body="[fake:board=docs]")
        await h.run_to_idle()
        assert not [x for x in h.gh.labels_of(n) if x.startswith("mifal:wf:")]
        with Session(h.engine) as s:
            assert s.get(IssueRow, n).workflow_id is None  # type: ignore[union-attr]

    run(main())


def test_triage_assigns_board_priority_and_labels(tmp_path):
    async def main():
        h, clock = _harness(tmp_path)
        await _ready(h)
        n = _new(h)
        await h.run_to_idle()
        res = await triage.triage_one(h.rt, n, "docs", "low", ["bug", " bug ", "area: web"])
        assert res.state == "triaged" and res.board == "docs" and res.priority == "low"
        assert res.labels == ["bug", "area: web"] and res.undo_available and res.seconds_left == 600
        assert {"bug", "area: web", "mifal:wf:docs"} <= set(h.gh.labels_of(n))
        with Session(h.engine) as s:
            issue = s.get(IssueRow, n)
            assert issue.workflow_id == "docs" and issue.low_priority and issue.ready_since is None  # type: ignore[union-attr]
        with Session(h.engine) as s:
            assert "mifal:wf:docs" in json.loads(s.get(IssueRow, n).labels_json)  # type: ignore[union-attr]
        assert h.rt.index.latest_for_issue(n) is None  # no run is queued
        listing = triage.list_tickets(h.rt, "r")
        assert listing.untriaged_count == 0 and [r.number for r in listing.recent] == [n]
        clock.advance(minutes=4)
        assert triage.list_tickets(h.rt, "r").recent[0].seconds_left == 360

    run(main())


def test_triage_is_refused_twice_for_a_bad_board_and_for_mifal_labels(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        n = _new(h)
        await h.run_to_idle()
        with pytest.raises(triage.TriageError) as bad_board:
            await triage.triage_one(h.rt, n, "nowhere", "normal", [])
        assert bad_board.value.status == 422
        with pytest.raises(triage.TriageError) as bad_label:
            await triage.triage_one(h.rt, n, "docs", "normal", ["mifal:ready"])
        assert bad_label.value.status == 422
        assert _row(h, n).state == "untriaged"  # type: ignore[union-attr]
        await triage.triage_one(h.rt, n, "docs", "normal", [])
        with pytest.raises(triage.TriageError) as twice:
            await triage.triage_one(h.rt, n, "docs", "normal", [])
        assert twice.value.status == 409
        with pytest.raises(triage.TriageError) as unknown:
            await triage.triage_one(h.rt, 999, "docs", "normal", [])
        assert unknown.value.status == 404

    run(main())


def test_a_github_failure_leaves_the_ticket_untriaged(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        n = _new(h)
        await h.run_to_idle()

        def boom(*args, **kw):
            raise GitHubError("down")

        h.gh.add_labels = boom  # type: ignore[method-assign]
        with pytest.raises(triage.TriageError) as err:
            await triage.triage_one(h.rt, n, "docs", "normal", ["bug"])
        assert err.value.status == 502
        assert _row(h, n).state == "untriaged"  # type: ignore[union-attr]
        assert "bug" not in h.gh.labels_of(n)

    run(main())


# ---- bulk apply ---------------------------------------------------------------------------------------------


def test_bulk_apply_uses_the_suggestions_in_one_batch_and_skips_the_rest(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        a, b = _new(h, "A", body="[fake:board=docs]"), _new(h, "B")
        await h.run_to_idle()
        with Session(h.engine) as s:  # B: no suggestion; A: the fake picked docs
            row = s.get(TriageRow, b)
            row.suggestion_json = None  # type: ignore[union-attr]
            s.add(row)
            s.commit()
        res = await triage.apply_suggestions(h.rt, [a, b, a, 404])
        assert res.applied == [a]
        assert {(x.number, x.reason) for x in res.skipped} == {(b, "no suggestion"), (404, "not a ticket to triage")}
        row = _row(h, a)
        assert row.batch == res.batch and row.board == "docs" and row.priority == "normal"  # type: ignore[union-attr]
        again = await triage.apply_suggestions(h.rt, [a])
        assert again.applied == [] and again.skipped[0].reason == "already triaged"

    run(main())


def test_bulk_apply_with_a_level_sets_it_on_every_ticket_and_undo_restores_it(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        a, b = _new(h, "A", body="[fake:board=docs]"), _new(h, "B", body="[fake:board=docs]")
        await h.run_to_idle()
        res = await triage.apply_suggestions(h.rt, [a, b], autonomy=1)
        assert res.applied == [a, b]
        with Session(h.engine) as s:
            assert [s.get(IssueRow, n).autonomy for n in (a, b)] == [1, 1]  # type: ignore[union-attr]
        await triage.undo_batch(h.rt, res.batch)
        with Session(h.engine) as s:
            assert [s.get(IssueRow, n).autonomy for n in (a, b)] == [None, None]  # type: ignore[union-attr]

    run(main())


# ---- undo ---------------------------------------------------------------------------------------------------


def test_undo_one_puts_the_ticket_back_and_keeps_the_suggestion(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        n = _new(h, body="[fake:board=docs]", labels=("existing",))
        await h.run_to_idle()
        await triage.triage_one(h.rt, n, "docs", "low", ["bug", "existing"])
        res = await triage.undo_one(h.rt, n)
        assert res.state == "untriaged" and res.board is None
        labels = h.gh.labels_of(n)
        assert "bug" not in labels and "existing" in labels and not [x for x in labels if x.startswith("mifal:wf:")]
        with Session(h.engine) as s:
            issue = s.get(IssueRow, n)
            assert issue.workflow_id is None and not issue.low_priority  # type: ignore[union-attr]
        item = triage.list_tickets(h.rt, "r").items[0]
        assert item.number == n and item.suggestion is not None and item.suggestion.board == "docs"
        with pytest.raises(triage.TriageError) as err:
            await triage.undo_one(h.rt, n)
        assert err.value.status == 409

    run(main())


def test_undo_batch_undoes_every_ticket_that_can_still_be_undone(tmp_path):
    async def main():
        h, clock = _harness(tmp_path)
        await _ready(h)
        a, b = _new(h, "A", body="[fake:board=docs]"), _new(h, "B", body="[fake:board=docs]")
        await h.run_to_idle()
        batch = (await triage.apply_suggestions(h.rt, [a, b])).batch
        res = await triage.undo_batch(h.rt, batch)
        assert res.undone == [a, b] and res.skipped == []
        assert triage.list_tickets(h.rt, "r").untriaged_count == 2
        with pytest.raises(triage.TriageError) as err:
            await triage.undo_batch(h.rt, batch)
        assert err.value.status == 404
        # one member moves on (a run exists): the rest are still undone
        batch = (await triage.apply_suggestions(h.rt, [a, b])).batch
        await h.rt.move_issue(b, MoveIssueRequest(to="ready", workflow="docs"))
        res = await triage.undo_batch(h.rt, batch)
        assert res.undone == [a] and [s.number for s in res.skipped] == [b]
        clock.advance(minutes=11)

    run(main())


def test_undo_expires_after_the_window(tmp_path):
    async def main():
        h, clock = _harness(tmp_path)
        await _ready(h)
        n = _new(h)
        await h.run_to_idle()
        await triage.triage_one(h.rt, n, "docs", "normal", [])
        clock.advance(minutes=10, seconds=1)
        recent = triage.list_tickets(h.rt, "r").recent[0]
        assert not recent.undo_available and recent.seconds_left == 0 and recent.undo_blocked
        with pytest.raises(triage.TriageError) as err:
            await triage.undo_one(h.rt, n)
        assert err.value.status == 409 and err.value.reason == "undo_expired"
        assert _row(h, n).state == "triaged"  # type: ignore[union-attr]

    run(main())


def test_undo_is_refused_once_the_ticket_moved_on(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        n = _new(h)
        await h.run_to_idle()
        await triage.triage_one(h.rt, n, "docs", "normal", [])
        await h.rt.move_issue(n, MoveIssueRequest(to="ready", workflow="docs"))
        recent = triage.list_tickets(h.rt, "r").recent[0]
        assert not recent.undo_available and recent.undo_blocked
        with pytest.raises(triage.TriageError) as err:
            await triage.undo_one(h.rt, n)
        assert err.value.status == 409 and err.value.reason == "moved_on"

    run(main())


# ---- Save & Ready (issue #581) ------------------------------------------------------------------------------


def test_save_and_ready_triages_then_moves_to_ready_and_cannot_be_undone(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        n = _new(h)
        await h.run_to_idle()
        res = await triage.triage_one(h.rt, n, "docs", "normal", [], ready=True)
        assert res.state == "triaged" and res.ready and res.ready_error is None and not res.undo_available
        with Session(h.engine) as s:
            assert s.get(IssueRow, n).ready_since is not None  # type: ignore[union-attr]
        recent = triage.list_tickets(h.rt, "r").recent[0]
        assert not recent.undo_available and recent.undo_blocked == triage.READY_NO_UNDO
        with pytest.raises(triage.TriageError) as err:
            await triage.undo_one(h.rt, n)
        assert err.value.status == 409 and err.value.reason == "moved_on" and triage.READY_NO_UNDO in err.value.detail

    run(main())


def test_a_plain_triage_stays_in_backlog_and_can_be_undone(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        n = _new(h)
        await h.run_to_idle()
        res = await triage.triage_one(h.rt, n, "docs", "normal", [])
        assert not res.ready and res.undo_available
        with Session(h.engine) as s:
            assert s.get(IssueRow, n).ready_since is None  # type: ignore[union-attr]

    run(main())


def test_a_failed_move_to_ready_keeps_the_backlog_save_and_the_undo(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        n = _new(h)
        await h.run_to_idle()

        async def boom(*_a, **_k):
            raise RuntimeError("no luck")

        h.rt.move_issue = boom  # type: ignore[method-assign]
        res = await triage.triage_one(h.rt, n, "docs", "normal", [], ready=True)
        assert res.state == "triaged" and not res.ready and res.ready_error == "no luck" and res.undo_available
        assert _row(h, n).board == "docs"  # type: ignore[union-attr]

    run(main())


def test_bulk_apply_with_ready_moves_every_ticket_to_ready(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        a = _new(h, "A", body="[fake:board=docs]")
        await h.run_to_idle()
        res = await triage.apply_suggestions(h.rt, [a], ready=True)
        assert res.applied == [a]
        with Session(h.engine) as s:
            assert s.get(IssueRow, a).ready_since is not None  # type: ignore[union-attr]

    run(main())


def test_repo_labels_lists_names_and_colours_and_never_mifal_labels(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        h.gh.add_labels(_new(h), ["Bug", "mifal:docs-ready", "MIFAL:x", "area"])
        out = await triage.repo_labels(h.rt)
        names = [x.name for x in out.labels]
        assert "Bug" in names and "area" in names
        assert not [x for x in names if x.lower().startswith("mifal:")]
        assert names == sorted(names, key=str.lower) and all(x.color for x in out.labels)

    run(main())


# ---- listing ------------------------------------------------------------------------------------------------


def test_the_age_filters_and_closed_issues(tmp_path):
    async def main():
        h, clock = _harness(tmp_path)
        await _ready(h)
        old = _new(h, "Old")
        await h.run_to_idle()
        clock.advance(days=3)
        young = _new(h, "Young")
        gone = _new(h, "Gone")
        await h.run_to_idle()
        assert [t.number for t in triage.list_tickets(h.rt, "r").items] == [old, young, gone]
        assert [t.number for t in triage.list_tickets(h.rt, "r", min_age_days=2).items] == [old]
        assert [t.number for t in triage.list_tickets(h.rt, "r", max_age_days=2).items] == [young, gone]
        assert triage.list_tickets(h.rt, "r", min_age_days=2).untriaged_count == 3  # the count ignores the filters
        h.gh.close_issue(gone)
        await h.run_to_idle()
        listing = triage.list_tickets(h.rt, "r")
        assert listing.untriaged_count == 2 and [t.number for t in listing.items] == [old, young]

    run(main())


def _settled(h: Harness, number: int, at: datetime, title: str | None = "Ticket") -> None:
    """A ticket triaged at `at`; `title=None`: its cached issue is gone (closed, never had a run)."""
    with Session(h.engine) as s:
        s.add(TriageRow(number=number, state="triaged", board="docs", arrived_at=at, triaged_at=at))
        if title is not None:
            s.add(IssueRow(number=number, title=title, state="closed"))
        s.commit()


def test_recent_keeps_the_last_ones_after_a_quiet_day_and_all_of_a_busy_one(tmp_path):
    h, clock = _harness(tmp_path)
    old = triage.MIN_RECENT + 5
    for n in range(1, old + 1):  # the higher the number, the later it was triaged; all of them days ago
        _settled(h, n, clock.now - timedelta(days=3) + timedelta(minutes=n))
    recent = triage.list_tickets(h.rt, "r").recent
    assert [r.number for r in recent] == list(range(old, old - triage.MIN_RECENT, -1))
    assert not any(r.undo_available or r.seconds_left for r in recent)  # listed longer, undone no longer
    busy = [100 + n for n in range(triage.MIN_RECENT + 3)]
    for n in busy:
        _settled(h, n, clock.now - timedelta(hours=2) + timedelta(minutes=n - 100))
    assert [r.number for r in triage.list_tickets(h.rt, "r").recent] == busy[::-1]


def test_a_recent_ticket_whose_issue_is_no_longer_cached_still_has_a_title(tmp_path):
    h, clock = _harness(tmp_path)
    _settled(h, 1, clock.now - timedelta(days=2), title=None)
    assert [(r.number, r.title) for r in triage.list_tickets(h.rt, "r").recent] == [(1, "Closed ticket")]


def test_the_suggestion_is_stored_as_json_the_schema_reads(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        n = _new(h)
        await h.run_to_idle()
        data = json.loads(_row(h, n).suggestion_json)  # type: ignore[union-attr, arg-type]
        assert set(data) == {"board", "reason", "confidence", "runner_ups", "autonomy", "autonomy_reason"}

    run(main())


# ---- decisions made elsewhere (#522) ------------------------------------------------------------------------


def test_a_board_claim_settles_the_ticket_via_board_with_no_undo(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        n = _new(h)
        await h.run_to_idle()
        assert [t.number for t in triage.list_tickets(h.rt, "r").items] == [n]
        await h.rt.claim_issue(n, "docs")
        listing = triage.list_tickets(h.rt, "r")
        assert listing.untriaged_count == 0 and listing.items == []
        (recent,) = listing.recent
        assert (recent.number, recent.via, recent.board) == (n, "board", "docs")
        assert not recent.undo_available and recent.undo_blocked
        with pytest.raises(triage.TriageError) as err:
            await triage.undo_one(h.rt, n)
        assert err.value.status == 409
        from mifal.board import build_board

        assert n in [c.number for c in build_board(h.project, h.engine, h.rt, "docs").cards if c.column == "backlog"]
        assert n not in [c.number for c in build_board(h.project, h.engine, h.rt, "default").cards]

    run(main())


def test_moving_to_ready_settles_via_board_but_returning_to_backlog_does_not(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        a, b = _new(h, "A"), _new(h, "B")
        await h.run_to_idle()
        await h.rt.move_issue(b, MoveIssueRequest(to="backlog"))  # no board: nothing was decided
        assert _row(h, b).state == "untriaged"
        await h.rt.move_issue(a, MoveIssueRequest(to="ready", workflow="docs"))
        assert (_row(h, a).state, _row(h, a).via, _row(h, a).board) == ("triaged", "board", "docs")

    run(main())


def test_a_label_on_github_settles_via_github_after_a_sync_pass(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        n = _new(h)
        await h.run_to_idle()
        h.gh.add_labels(n, ["mifal:wf:docs"])
        await h.rt.sync_now()
        row = _row(h, n)
        assert (row.state, row.via, row.board) == ("triaged", "github", "docs")
        assert triage.list_tickets(h.rt, "r").recent[0].via == "github"

    run(main())


def test_a_run_starting_settles_via_run(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        n = _new(h)
        await h.run_to_idle()
        h.rt.create_run("issue", str(n), workflow_id="docs")
        row = _row(h, n)
        assert (row.state, row.via) == ("triaged", "run")
        assert triage.list_tickets(h.rt, "r").untriaged_count == 0

    run(main())


def test_the_list_checks_itself_on_read(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        claimed, running, closed, waiting = (_new(h, t) for t in ("claimed", "running", "closed", "waiting"))
        await h.run_to_idle()
        with Session(h.engine) as s:  # the DB still says untriaged: a hook was missed
            s.get(IssueRow, claimed).workflow_id = "docs"
            s.add(s.get(IssueRow, claimed))
            s.commit()
        h.rt.create_run("issue", str(running), workflow_id="docs")
        with Session(h.engine) as s:  # ... and the row is put back, as if the hook had missed it
            r = s.get(TriageRow, running)
            r.state, r.via, r.board, r.triaged_at = "untriaged", None, None, None
            s.add(r)
            s.commit()
        with Session(h.engine) as s:
            s.get(IssueRow, closed).state = "closed"
            s.add(s.get(IssueRow, closed))
            s.commit()
        listing = triage.list_tickets(h.rt, "r")
        assert [t.number for t in listing.items] == [waiting] and listing.untriaged_count == 1
        assert _row(h, claimed).state == "untriaged"  # only the read hid it
        triage.reconcile(h.rt)  # what the sync pass runs: it fixes the rows
        assert _row(h, claimed).via == "board" and _row(h, running).via == "run"

    run(main())


def test_backfill_adds_unclaimed_tickets_and_settles_claimed_ones_once(tmp_path):
    async def main():
        h, _ = _harness(tmp_path)
        await _ready(h)
        n = _new(h, "Waiting")
        claimed = _new(h, "Claimed", labels=("mifal:wf:docs",))
        with Session(h.engine) as s:
            s.add(TriageRow(number=claimed, arrived_at=START))
            from mifal.db import SettingRow

            s.delete(s.get(SettingRow, triage.BACKFILL_KEY))
            s.commit()
        await h.rt.sync_now()  # syncs the issues, then the one-time step
        await h.run_to_idle()
        assert _row(h, n) is not None and _row(h, n).state == "untriaged"
        assert _row(h, claimed).via == "board"
        assert [t.number for t in triage.list_tickets(h.rt, "r").items] == [n]
        triage.backfill(h.rt)  # twice changes nothing
        assert _row(h, claimed).via == "board"

    run(main())
