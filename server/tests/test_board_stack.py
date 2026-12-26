"""Stacked umbrellas UI data (docs/workflows.md, "Stack UI"): the umbrella card's sub-tickets and their states, the
run page's stack strip, and the issue sheet's umbrella fields. Real git with a bare origin, as test_stacked_runs.py."""

from __future__ import annotations

import asyncio

from engine_stubs import Harness
from test_stacked_runs import UMBRELLA, failed_stack, make, stacked_pair, umbrella

from mifal.api.runtime_routes import _fill_umbrella
from mifal.board import build_board, stack_of
from mifal.schemas import IssueDetail


def umbrella_card(h: Harness):
    board = build_board(h.project, h.engine, h.rt, "default")
    return next(c for c in board.cards if c.number == UMBRELLA), board


def test_the_umbrella_card_lists_its_sub_tickets_in_order_with_the_blocker_chain(tmp_path):
    async def main():
        h = make(tmp_path)
        a, b, c = umbrella(h, 3)
        await h.rt.start()
        await h.rt.sync_now()
        card, _ = umbrella_card(h)
        assert card.umbrella and card.stack_enabled is True and card.stack_hold is None
        assert [t.number for t in card.sub_tickets] == [a, b, c]
        assert [t.blocked_by for t in card.sub_tickets] == [[], [a], [b]]
        await h.rt.stop()

    asyncio.run(main())


def test_states_follow_the_run_and_a_stacked_run_names_its_blocker(tmp_path):
    async def main():
        h = await stacked_pair(tmp_path)
        card, _ = umbrella_card(h)
        a, b = card.sub_tickets
        assert (a.stack_state, a.stack_on, a.pr is not None) == ("ready_to_merge", None, True)
        assert (b.stack_state, b.stack_on) == ("ready_to_merge", a.number)
        await h.rt.stop()

    asyncio.run(main())


def test_a_blocked_sub_ticket_waits_for_its_blocker(tmp_path):
    async def main():
        h = make(tmp_path)
        a, b = umbrella(h, 2)
        await h.rt.start()
        await h.rt.sync_now()
        card, _ = umbrella_card(h)
        states = {t.number: t.stack_state for t in card.sub_tickets}
        assert states[b] == "waiting_blocker"
        assert states[a] != "waiting_blocker"
        await h.rt.stop()

    asyncio.run(main())


def test_a_closed_sub_ticket_without_a_merged_pr_is_closed_not_planned(tmp_path):
    async def main():
        h = make(tmp_path)
        a, b = umbrella(h, 2)
        await h.rt.start()
        await h.rt.sync_now()
        h.gh.close_issue(b, reason="not_planned")
        await h.rt.sync_now()  # cancels the queued run of the closed ticket
        await h.rt.sync_now()  # then closes the ticket's row
        card, _ = umbrella_card(h)
        assert {t.number: t.stack_state for t in card.sub_tickets}[b] == "closed_not_planned"
        await h.rt.stop()

    asyncio.run(main())


def test_a_failed_blocker_pauses_the_stack_and_the_card_carries_the_hold(tmp_path):
    async def main():
        h, a, b, c = await failed_stack(tmp_path)
        card, _ = umbrella_card(h)
        states = {t.number: t.stack_state for t in card.sub_tickets}
        assert states == {a: "paused", b: "paused", c: "paused"}
        assert card.stack_hold is not None and card.stack_hold.blocker == a
        assert card.stack_hold.reason == f"Blocker #{a} failed"
        await h.rt.stop()

    asyncio.run(main())


def test_stack_enabled_is_off_for_the_repo_setting(tmp_path):
    async def main():
        h = make(tmp_path, stack=False)
        umbrella(h, 2)
        await h.rt.start()
        await h.rt.sync_now()
        card, _ = umbrella_card(h)
        assert card.stack_enabled is False and len(card.sub_tickets) == 2
        await h.rt.stop()

    asyncio.run(main())


def test_stack_enabled_is_off_for_the_no_stack_label(tmp_path):
    async def main():
        h = make(tmp_path)
        umbrella(h, 2, labels=("mifal:no-stack",))
        await h.rt.start()
        await h.rt.sync_now()
        card, _ = umbrella_card(h)
        assert card.stack_enabled is False and card.no_stack
        await h.rt.stop()

    asyncio.run(main())


def test_a_sub_ticket_card_carries_its_parent_and_the_stack_on(tmp_path):
    async def main():
        h = await stacked_pair(tmp_path)
        _, board = umbrella_card(h)
        by = {c.number: c for c in board.cards}
        a, b = sorted(n for n in by if n != UMBRELLA)
        assert by[b].parent == UMBRELLA and by[b].run is not None and by[b].run.stack_on == a
        assert by[a].sub_tickets == [] and by[a].stack_enabled is None
        await h.rt.stop()

    asyncio.run(main())


def test_the_run_page_stack_has_the_blocker_below_and_the_runs_above(tmp_path):
    async def main():
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        below = stack_of(h.engine, h.rt.index, str(b), h.record(b).stack_on)
        assert below is not None and below.on is not None and below.above == []
        assert (below.on.number, below.on.title, below.on.stack_state) == (a, "Part 1", "ready_to_merge")
        above = stack_of(h.engine, h.rt.index, str(a), None)
        assert above is not None and above.on is None and [r.number for r in above.above] == [b]
        assert above.above[0].run_seq == 1
        assert stack_of(h.engine, h.rt.index, str(UMBRELLA), None) is None
        await h.rt.stop()

    asyncio.run(main())


def test_the_issue_sheet_gets_the_umbrella_fields(tmp_path):
    async def main():
        h = make(tmp_path)
        a, b = umbrella(h, 2)
        await h.rt.start()
        await h.rt.sync_now()
        fields = dict(title="u", body="", url="", state="open", labels=[], author=None, assignees=[],
                      created_at="", updated_at="")
        detail = IssueDetail(number=UMBRELLA, **fields)
        _fill_umbrella(detail, h.rt, h.engine, h.project)
        assert detail.umbrella and detail.stack_enabled is True and [t.number for t in detail.sub_tickets] == [a, b]
        child = IssueDetail(number=b, **fields)
        _fill_umbrella(child, h.rt, h.engine, h.project)
        assert child.parent == UMBRELLA and not child.umbrella and child.sub_tickets == []
        await h.rt.stop()

    asyncio.run(main())


def test_a_closed_issue_whose_pr_was_closed_unmerged_is_not_counted_merged():
    from mifal.board import _stack_state
    from mifal.db import IssueRow, RunRow

    issue = IssueRow(number=5, title="t", state="closed")
    base = {"ticket": 5, "seq": 1, "status": "succeeded", "pr_number": 9}
    assert _stack_state(issue, RunRow(**base, pr_state="closed"), False) == "closed_not_planned"
    assert _stack_state(issue, RunRow(**base, pr_state="merged"), False) == "merged"
    assert _stack_state(issue, RunRow(**base, pr_state=None), False) == "merged"


def test_a_queued_feedback_run_waits_for_a_slot_until_it_starts():
    from mifal.board import _stack_state
    from mifal.db import IssueRow, RunRow

    issue = IssueRow(number=5, title="t", state="open")
    base = {"ticket": 5, "seq": 2, "kind": "feedback", "feedback_kind": "sendback"}
    queued = RunRow(**base, status="queued")
    assert _stack_state(issue, queued, False) == "waiting_slot"
    assert _stack_state(issue, queued, True) == "waiting_slot"
    assert _stack_state(issue, RunRow(**base, status="running", started_at=1.0), False) == "coding"
    assert _stack_state(issue, RunRow(**base, status="queued", started_at=1.0), False) == "in_review"
    conflict = RunRow(ticket=5, seq=2, kind="feedback", feedback_kind="conflict", status="queued")
    assert _stack_state(issue, conflict, False) == "restacking"


def test_a_pr_that_still_carries_a_merged_blockers_commits_shows_carried_from(tmp_path):
    """#1489: the stack tick finds open sub-ticket PRs that lead with a merged blocker's commits (local refs only)."""
    from test_manager_rebase import stale_stack
    from test_stacked_runs import pr_of

    from mifal.runtime.runindex import save_record

    async def main():
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        stale_stack(h, a, b)
        for n in (a, b):  # the runs know their PRs: A's merged, B's open
            rec = h.record(n)
            rec.pr = rec.pr.model_copy(update={"state": "merged" if n == a else "open"})
            save_record(h.paths, rec)
            h.rt.index.upsert(rec)
        rb = h.record(b)
        rb.stack_on = rb.stack_pr = rb.stack_base_sha = None  # (the stack was dropped, the commits were not)
        rb.base_branch = "main"
        save_record(h.paths, rb)
        h.rt.index.upsert(rb)
        h.git.fetch("main")
        await h.rt.stack.tick()
        assert h.rt.stack.carried_from == {b: a}
        board = build_board(h.project, h.engine, h.rt, "default")
        assert {c.number: c.carried_from for c in board.cards if c.number in (a, b)} == {a: None, b: a}
        await h.rt.stack_rebase(b)
        await h.rt.stack.tick()
        assert h.rt.stack.carried_from == {}
        assert pr_of(h, b).base == "main"
        await h.rt.stop()

    asyncio.run(main())
