"""Causes, tickets and the watch (#1486, docs/manager.md): one card per cause, where the cause lies, the ticket draft and its
second case, and the 14 days after the fix merged. A fake agent and a fake GitHub; no sleep, the manager's clock is a fake."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from types import SimpleNamespace

import pytest
from api_helpers import write_run
from manager_circles_helpers import at, write_gathering_workflow, write_recorded
from manager_helpers import Spy, decision, stub_ports
from test_manager_agent import events, go, switch_on
from test_manager_detect import problems  # noqa: F401
from test_manager_loop import ctx, rt  # noqa: F401  (fixtures)

from mifal import attention as attention_mod
from mifal.api import manager_routes
from mifal.db import IssueRow
from mifal.github.fake import FakeGitHub
from mifal.runtime.manager import actions, agent, apply, auto, causes, store
from mifal.runtime.manager.sweep import sweep_once
from mifal.runtime.ports import GitHubError
from mifal.schemas import PrRef
from sqlmodel import Session

MIFAL = {"where": "mifal", "text": "The audit job fails the same way in every round, whatever the code.",
         "evidence": ["Steps 34 and 46 of #1471 failed in phone-audit-run with no test id"], "sure": False}


def reply(origin=None, **over):
    """A decision for a cause card: only what the card may offer."""
    options = [{"action": "wait", "params": {"minutes": 30, "for": "a fix"}, "label": "Leave it for now", "why": "Nothing is lost."},
               {"action": "open_ticket", "params": {"title": "A follow-up", "body": "b"}, "label": "Open a follow-up", "why": "x"}]
    return lambda req: decision(options=options, origin=origin if origin is not None else MIFAL, **over)


@pytest.fixture
def world(ctx, rt, monkeypatch):
    from mifal.runtime.manager import track

    monkeypatch.setattr(track, "is_mifal_repo", lambda project: True)  # mifal's own repo: a ticket on it can fix the cause
    switch_on(ctx.project)
    write_gathering_workflow(ctx)
    gh = FakeGitHub()
    spy = Spy(reply())
    rt.ports = stub_ports(spy, github=gh)
    c = SimpleNamespace(id="test", engine=ctx.engine, project=ctx.project, runtime=rt, bus=ctx.bus)
    return SimpleNamespace(ctx=ctx, rt=rt, gh=gh, spy=spy, c=c)


def sweep_at(w, hms: str, day: str = "2026-12-25"):
    w.rt.manager_clock.now = at(hms, day)
    return sweep_once(w.rt)


def cause_rows(w):
    return [p for p in store.list_problems(w.ctx.engine) if store.data_of(p).get("cause_card")]


def make_card(w, upto: int = 22) -> str:
    write_recorded(w.ctx, "1471", upto=upto)
    sweep_at(w, "17:07:15")
    [row] = cause_rows(w)
    return row.key


def decide(w) -> int:
    return go(agent.decide_pending(w.rt))


def shown(w, key):
    items, _ = attention_mod._manager_items(w.ctx, "test")  # noqa: SLF001
    return next(i for i in items if i.problem_key == key)


def decision_of(w, key) -> dict:
    row = store.get_problem(w.ctx.engine, key)
    return store.data_of(store.get_event(w.ctx.engine, row.last_decision_id))


# ---- where the cause lies ------------------------------------------------------------------------


def test_the_model_says_mifal_with_evidence_and_the_card_offers_the_ticket_first(world):
    key = make_card(world)
    assert decide(world) == 1
    data = decision_of(world, key)
    assert "Cause: mifal (a guess)." in data["analysis"] and data["origin"]["where"] == "mifal"
    assert [o["action"] for o in data["options"]] == ["open_cause_ticket", "wait", "open_ticket"]
    draft = data["options"][0]["params"]
    assert draft["title"] and "Cause: mifal (a guess)" in draft["body"] and "no test id" in draft["body"]  # the cause and its evidence
    assert "extra round" in draft["body"] and "minutes of work" in draft["body"]  # what it cost
    first = [ln for ln in draft["body"].split("## Done when")[1].splitlines() if ln.startswith("- [ ]")][0]
    assert "fails with today's code" in first and "passes with the fix" in first  # the first criterion
    item = shown(world, key)
    assert item.options[0].label == "Open a ticket for the cause" and draft["body"] in item.options[0].why  # shown = opened
    assert item.options[data["recommended"]].action in ("wait", "open_ticket")


def test_a_sure_cause_is_not_marked_as_a_guess(world):
    world.spy.reply = reply({**MIFAL, "sure": True})
    key = make_card(world)
    decide(world)
    assert "Cause: mifal." in decision_of(world, key)["analysis"]


def test_an_origin_in_mifal_or_the_checks_without_evidence_becomes_unknown(world):
    world.spy.reply = reply({"where": "checks", "text": "Looks like CI.", "evidence": [], "sure": True})
    key = make_card(world)
    decide(world)
    data = decision_of(world, key)
    assert data["origin"]["where"] == "unknown" and "Cause: unknown (a guess)." in data["analysis"]
    assert "open_cause_ticket" not in [o["action"] for o in data["options"]]


def test_unknown_is_a_valid_answer_and_a_ticket_cause_has_no_ticket_offer(world):
    world.spy.reply = reply({"where": "ticket", "text": "Only this ticket's own change.", "evidence": ["x"], "sure": True})
    key = make_card(world)
    decide(world)
    data = decision_of(world, key)
    assert "Cause: this ticket." in data["analysis"]
    assert "open_cause_ticket" not in [o["action"] for o in data["options"]]


def test_an_answer_without_origin_is_invalid_and_the_card_says_unknown(world):
    world.spy.reply = lambda req: decision(options=[{"action": "wait", "params": {}, "label": "Wait", "why": "x"},
                                                     {"action": "open_ticket", "params": {"title": "t"}, "label": "T", "why": "x"}])
    key = make_card(world)
    assert decide(world) == 1
    assert len(world.spy.calls) == 2  # asked twice
    data = decision_of(world, key)
    assert "Cause: unknown (a guess)." in data["analysis"] and "did not run" in data["analysis"] and data["search_pending"] is True
    assert store.get_problem(world.ctx.engine, key).state == "waiting_owner"
    world.spy.reply = reply()  # later: a valid answer, in the same card
    world.rt.manager_clock.now = at("19:00:00")
    assert decide(world) == 1
    assert [p.key for p in cause_rows(world)] == [key]
    assert "Cause: mifal" in decision_of(world, key)["analysis"]


def test_the_budget_used_up_shows_unknown_without_a_call_and_searches_later_in_the_same_card(world):
    switch_on(world.ctx.project, cap=0.0)
    key = make_card(world)
    assert decide(world) == 1 and world.spy.calls == []  # no model call
    assert "did not run (the search did not run: the daily budget is used up)" in decision_of(world, key)["analysis"]
    assert decide(world) == 0 and world.spy.calls == []  # still capped: nothing new, no second card
    switch_on(world.ctx.project, cap=5.0)  # the budget is back
    assert decide(world) == 1 and len(world.spy.calls) == 1
    assert decision_of(world, key)["origin"]["where"] == "mifal"
    assert [p.key for p in cause_rows(world)] == [key]


def test_the_brief_lists_the_tickets_and_offers_no_ticket_changing_action(world):
    key = make_card(world)
    write_recorded(world.ctx, "1474", upto=9)
    sweep_at(world, "17:08:00")
    decide(world)
    brief = world.spy.calls[0].prompt
    assert "Tickets stuck at the same time" in brief and "#1474" in brief and "job:phone-audit-run" in brief
    offered = [ln for ln in brief.split("Use exactly these names:")[1].splitlines() if ln.startswith("- `")]
    assert {ln.split("`")[1] for ln in offered} == {"wait", "open_ticket", "change_setting"}
    assert "open_cause_ticket" not in brief and key in brief


def test_same_as_joins_two_causes_before_the_card_is_shown(world):
    first = make_card(world)
    write_recorded(world.ctx, "1474")
    sweep_at(world, "20:16:00")
    [other] = [p for p in cause_rows(world) if p.key != first and "review:1474:n_rev_ui" in store.data_of(p)["sigs"]]
    world.spy.reply = reply(same_as=first)
    # the card of 1474 is decided on its own: its model says it is the same cause as the 1471 card
    go(agent.decide(world.rt, other.key))
    data = decision_of(world, other.key)
    assert "same cause as one it knew before" in data["analysis"]
    assert causes.get(world.ctx.engine, first) is None  # the first cause joined the second
    assert store.get_problem(world.ctx.engine, first).state == "resolved"
    assert {"job:phone-audit-run", "review:1474:n_rev_ui"} <= set(causes.get(world.ctx.engine, other.key)["sigs"])


# ---- never by itself -----------------------------------------------------------------------------


def test_a_cause_card_is_never_applied_by_itself_whatever_the_levels(world):
    switch_on(world.ctx.project, levels={"wait": "auto", "open_ticket": "auto", "change_setting": "auto"})
    world.spy.reply = reply(recommended=1)
    key = make_card(world)
    assert decide(world) == 1
    assert store.get_problem(world.ctx.engine, key).state == "waiting_owner"
    assert go(auto.maybe_auto(world.rt, key)) is False
    assert events(world.ctx.engine, "action", key) == []


def test_open_cause_ticket_is_the_owners_click_only(world):
    assert "open_cause_ticket" in actions.OWNER_CLICK
    from mifal.runtime.manager import levels

    assert "open_cause_ticket" in levels.OWNER_ONLY
    # a plain problem refuses it, however it is asked
    from test_manager_agent import waiting

    key = waiting(world.ctx, key="plain", ticket=3, options=[{"action": "open_cause_ticket", "params": {"title": "t", "body": "b"},
                                                              "label": "x", "why": "x"}, {"action": "wait", "params": {}, "label": "w", "why": "w"}])
    with pytest.raises(apply.ApplyError) as exc:
        go(apply.apply_option(world.c, key, 0))
    assert exc.value.status == 409 and "cause card" in exc.value.message
    with pytest.raises(apply.ApplyError):
        go(apply.apply_action(world.c, key, "open_cause_ticket", {"title": "t", "body": "b"}, "x"))


# ---- the ticket, its undo and a second case ---------------------------------------------------------


def click(w, key):
    return go(apply.apply_option(w.c, key, 0))


def test_the_click_opens_the_drafted_ticket_and_undo_closes_it(world):
    key = make_card(world)
    decide(world)
    draft = decision_of(world, key)["options"][0]["params"]
    message = click(world, key)
    number = causes.get(world.ctx.engine, key)["ticket_no"]
    assert f"#{number}" in message and world.gh.get_issue(number).title == draft["title"]
    assert world.gh.get_issue(number).body == draft["body"]  # what was shown is what was opened
    assert store.get_problem(world.ctx.engine, key).state == "handling"
    event = events(world.ctx.engine, "owner_choice", key)[-1]
    go(apply.undo_event(world.c, event.id))
    assert world.gh.get_issue(number).state == "closed" and causes.get(world.ctx.engine, key)["ticket_no"] is None


def test_one_cause_is_one_ticket(world):
    key = make_card(world)
    decide(world)
    click(world, key)
    store.set_state(world.ctx.engine, key, "waiting_owner")
    with pytest.raises(apply.ApplyError) as exc:
        click(world, key)
    assert exc.value.status == 409 and "open for this cause already" in exc.value.message


def test_a_cause_with_an_open_ticket_is_not_offered_again(world):
    key = make_card(world)
    decide(world)
    click(world, key)
    calls = len(world.spy.calls)
    world.rt.manager_clock.now = at("19:00:00")  # well after SETTLE
    sweep_at(world, "19:00:00")
    assert decide(world) == 0 and len(world.spy.calls) == calls


def test_a_second_case_is_one_comment_on_the_open_ticket_and_never_posted_twice(world):
    key = make_card(world)
    decide(world)
    click(world, key)
    number = causes.get(world.ctx.engine, key)["ticket_no"]
    decide(world)
    assert world.gh.get_issue(number).comments == []  # the case in the ticket is not commented again
    write_recorded(world.ctx, "1474", upto=9)  # another ticket hits the same cause
    sweep_at(world, "17:08:00")
    decide(world)
    comments = world.gh.get_issue(number).comments
    assert len(comments) == 1 and "#1474" in comments[0].body
    decide(world)
    sweep_at(world, "17:09:00")
    decide(world)
    assert len(world.gh.get_issue(number).comments) == 1


def test_a_comment_github_refused_is_tried_again_on_the_next_pass(world, monkeypatch):
    key = make_card(world)
    decide(world)
    click(world, key)
    number = causes.get(world.ctx.engine, key)["ticket_no"]
    write_recorded(world.ctx, "1474", upto=9)
    sweep_at(world, "17:08:00")
    real = world.gh.create_comment
    monkeypatch.setattr(world.gh, "create_comment", lambda n, b: (_ for _ in ()).throw(GitHubError("HTTP 502")))
    decide(world)
    assert world.gh.get_issue(number).comments == [] and causes.get(world.ctx.engine, key)["posted"] == [1471]
    monkeypatch.setattr(world.gh, "create_comment", real)
    decide(world)
    assert len(world.gh.get_issue(number).comments) == 1


def test_a_second_case_before_the_ticket_is_opened_rewrites_the_draft_in_the_card(world):
    key = make_card(world)
    decide(world)
    before = decision_of(world, key)["options"][0]["params"]["body"]
    assert "#1474" not in before
    write_recorded(world.ctx, "1474", upto=9)
    sweep_at(world, "17:08:00")
    option = decision_of(world, key)["options"][0]
    assert "#1474" in option["params"]["body"] and "#1474" in option["why"]  # no model call: the code rewrote it
    assert len(world.spy.calls) == 1


def test_the_draft_names_cause_evidence_cost_and_a_first_criterion(world):
    key = make_card(world, upto=46)
    cause = causes.get(world.ctx.engine, key)
    cause["origin"] = {**MIFAL, "sure": True}
    title, body = causes.draft(cause, "abc1234")
    assert "phone-audit-run" in title
    assert "## What happened" in body and "#1471" in body
    assert "Cause: mifal." in body and "no test id" in body
    assert "## What it cost" in body and "extra round(s)" in body
    done = body.split("## Done when")[1]
    assert "fails with today's code (`abc1234`)" in done.splitlines()[2]


def test_a_mifal_cause_in_another_repo_is_offered_as_a_report_not_a_ticket(world, monkeypatch):
    from mifal.runtime.manager import track

    monkeypatch.setattr(track, "is_mifal_repo", lambda project: False)
    key = make_card(world)
    decide(world)
    first = decision_of(world, key)["options"][0]
    assert first["action"] == "report_mifal" and first["params"]["body"]  # redacted, and sent only on the owner's click
    assert causes.get(world.ctx.engine, key)["ticket_no"] is None


# ---- the watch ---------------------------------------------------------------------------------------


def merge_ticket(w, number: int, merged_at: str) -> None:
    with Session(w.ctx.engine) as s:
        s.add(IssueRow(number=number, title="Fix the cause", body="", state="open")) if s.get(IssueRow, number) is None else None
        s.commit()
    write_run(w.ctx.project, w.ctx.engine, str(number), 1, status="succeeded", workflow_id="default", started_at=merged_at,
              pr=PrRef(number=900, url="u", state="merged", merged_at=merged_at))


def opened(w) -> tuple[str, int]:
    key = make_card(w)
    decide(w)
    click(w, key)
    return key, causes.get(w.ctx.engine, key)["ticket_no"]


def test_14_days_without_the_cause_say_so_once_in_the_inbox(world):
    key, number = opened(world)
    merge_ticket(world, number, "2026-12-26T10:00:00+00:00")
    sweep_at(world, "11:00:00", "2026-12-26")
    cause = causes.get(world.ctx.engine, key)
    assert cause["merged_at"].startswith("2026-12-26T10:00") and cause["watch_until"].startswith("2027-01-09T10:00")
    assert not [p for p in store.list_problems(world.ctx.engine) if p.kind == "cause_watch"]
    sweep_at(world, "10:30:00", "2027-01-09")
    [row] = [p for p in store.list_problems(world.ctx.engine) if p.kind == "cause_watch"]
    assert row.state == "waiting_owner" and row.summary == f"The cause of #{number} did not come back in 14 days."
    item = shown_text(world, row.key)
    assert "did not come back" in item
    assert manager_routes._status(world.ctx).waiting == 0  # noqa: SLF001
    sweep_at(world, "11:30:00", "2027-01-09")  # said once, and no sweep resolves it
    assert [(p.key, p.state) for p in store.list_problems(world.ctx.engine) if p.kind == "cause_watch"] == [(row.key, "waiting_owner")]
    assert causes.get(world.ctx.engine, key)["outcome"] == "gone"


def shown_text(w, key) -> str:
    items, _ = attention_mod._manager_items(w.ctx, "test")  # noqa: SLF001
    return next(i.summary for i in items if i.problem_key == key)


def test_the_cause_coming_back_after_the_fix_merged_is_a_new_card_that_says_so(world):
    key, number = opened(world)
    merge_ticket(world, number, "2026-12-26T10:00:00+00:00")
    sweep_at(world, "11:00:00", "2026-12-26")
    # a round that began before the merge ran without the fix: nothing
    sweep_at(world, "12:00:00", "2026-12-26")
    assert [p for p in cause_rows(world) if p.key != key and p.state == "open"] == []
    # three days later 1471 goes red in the audit again, in rounds that began after the merge
    from manager_circles_helpers import recorded, write_steps

    raws = []
    for step in recorded("1471")["steps"][:2]:
        shift = timedelta(days=3)
        from datetime import datetime

        raw = dict(step)
        raw["started_at"] = (datetime.fromisoformat(step["started_at"]) + shift).isoformat()
        raw["finished_at"] = (datetime.fromisoformat(step["finished_at"]) + shift).isoformat()
        raws.append(raw)
    write_steps(world.ctx, 1471, 2, raws)
    write_run(world.ctx.project, world.ctx.engine, "1471", 3, status="running", workflow_id="default")  # keep the ticket's latest run running
    sweep_at(world, "18:00:00", "2026-12-29")
    # (the copied rounds also repeat two failing tests of the old rounds: those are causes of their own and say nothing of the fix)
    new = [p for p in cause_rows(world) if p.key != key and p.summary.startswith("Came back")]
    assert len(new) == 1 and new[0].summary.startswith(f"Came back 3 days after #{number} merged")
    assert causes.get(world.ctx.engine, key)["outcome"] == "came_back"
    assert store.data_of(new[0])["episode"] == 2


def test_a_ticket_closed_without_a_merge_is_forgotten_so_the_cause_can_raise_a_card_again(world):
    key, number = opened(world)
    with Session(world.ctx.engine) as s:
        s.add(IssueRow(number=number, title="x", body="", state="closed"))
        s.commit()
    sweep_at(world, "17:30:00")
    assert causes.get(world.ctx.engine, key)["ticket_no"] is None
    decide(world)  # offered again
    assert decision_of(world, key)["options"][0]["action"] == "open_cause_ticket"


def test_a_cause_unseen_for_a_week_comes_back_as_a_new_episode(world):
    key = make_card(world)
    sweep_at(world, "17:07:15", "2027-01-05")  # nothing red any more: the card resolves
    assert store.get_problem(world.ctx.engine, key).state == "resolved"
    write_recorded(world.ctx, "1471", upto=22)
    sweep_at(world, "17:07:15", "2027-01-06")
    keys = [p.key for p in cause_rows(world)]
    assert len(keys) == 2 and store.data_of(next(p for p in cause_rows(world) if p.key != key))["episode"] == 2


def test_the_detectors_call_no_model(world):
    make_card(world)
    write_recorded(world.ctx, "1474")
    sweep_at(world, "20:16:00")
    assert world.spy.calls == []  # detecting and grouping never ask the agent: only `decide` does


# ---- the decided card follows the cause (#1486 review) -----------------------------------------------


def test_the_decided_card_says_what_stands_still_and_names_a_ticket_that_joins_later(world):
    key = make_card(world)
    decide(world)
    first = shown(world, key).summary
    assert "#1471 goes in circles" in first and "Cause: mifal" in first and "#1474" not in first
    write_recorded(world.ctx, "1474", upto=9)  # a second ticket hits the same cause after the decision
    sweep_at(world, "17:08:00")
    again = shown(world, key).summary
    assert "#1471" in again and "#1474" in again and "Cause: mifal" in again
    assert store.get_problem(world.ctx.engine, key).last_decision_id is not None  # the same decision: nothing is sent again


def test_the_decided_card_of_a_cause_that_came_back_says_so(world):
    key, number = opened(world)
    merge_ticket(world, number, "2026-12-26T10:00:00+00:00")
    sweep_at(world, "11:00:00", "2026-12-26")
    from datetime import datetime

    from manager_circles_helpers import recorded, write_steps

    raws = []
    for step in recorded("1471")["steps"][:2]:
        raw = dict(step)
        for field in ("started_at", "finished_at"):
            raw[field] = (datetime.fromisoformat(step[field]) + timedelta(days=3)).isoformat()
        raws.append(raw)
    write_steps(world.ctx, 1471, 2, raws)
    write_run(world.ctx.project, world.ctx.engine, "1471", 3, status="running", workflow_id="default")
    sweep_at(world, "18:00:00", "2026-12-29")
    [new] = [p for p in cause_rows(world) if p.summary.startswith("Came back")]
    decide(world)
    assert shown(world, new.key).summary.startswith(f"Came back 3 days after #{number} merged")


def test_an_open_ticket_keeps_its_cause_after_eight_quiet_days(world):
    key, number = opened(world)
    sweep_at(world, "10:00:00", "2027-01-03")  # nobody looked for 8 days
    mine = [c for c in causes.load(world.ctx.engine) if c.get("ticket_no") == number]
    assert [c["key"] for c in mine] == [key] and mine[0]["episode"] == 1
    assert [p.key for p in cause_rows(world)] == [key]


def test_report_to_mifal_is_once_per_cause(world, monkeypatch):
    from mifal.runtime.manager import track

    monkeypatch.setattr(track, "is_mifal_repo", lambda project: False)
    key = make_card(world)
    decide(world)
    click(world, key)
    assert len(world.gh._state.outside_issues) == 1  # noqa: SLF001
    assert causes.get(world.ctx.engine, key)["reported"] is True
    store.set_state(world.ctx.engine, key, "waiting_owner")
    calls = len(world.spy.calls)
    world.rt.manager_clock.now = at("19:00:00")
    assert decide(world) == 0 and len(world.spy.calls) == calls  # not decided (and not offered) again
    with pytest.raises(apply.ApplyError) as exc:
        click(world, key)
    assert exc.value.status == 409 and "already" in exc.value.message


def test_same_as_of_a_weak_first_answer_merges_nothing_when_the_stronger_one_disagrees(world):
    first = make_card(world)
    write_recorded(world.ctx, "1474")
    sweep_at(world, "20:16:00")
    [other] = [p for p in cause_rows(world) if p.key != first and "review:1474:n_rev_ui" in store.data_of(p)["sigs"]]
    answers = [reply(same_as=first, confidence=0.2), reply(confidence=0.9)]
    world.spy.reply = lambda req: answers.pop(0)(req)
    go(agent.decide(world.rt, other.key))
    assert len(world.spy.calls) == 2
    assert causes.get(world.ctx.engine, first) is not None  # the answer that is shown did not say "same"
    assert store.get_problem(world.ctx.engine, first).state != "resolved"


def test_a_finished_watch_is_not_joined_by_same_as(world):
    key, number = opened(world)
    merge_ticket(world, number, "2026-12-26T10:00:00+00:00")
    sweep_at(world, "11:00:00", "2026-12-26")
    sweep_at(world, "10:30:00", "2027-01-09")
    assert causes.get(world.ctx.engine, key)["outcome"] == "gone"
    assert causes.merge(world.ctx.engine, "other", key) == ""
    assert causes.get(world.ctx.engine, key) is not None


# ---- same_as keeps kinds apart, and does not bring back spent offers -----------------------------


def _stored(key, sigs, **extra):
    return {"key": key, "episode": 1, "sigs": sigs, "kind": "loop", "tickets": [], "cases": [], "first_seen": "2026-12-25T10:00:00+00:00",
            "last_seen": "2026-12-25T10:00:00+00:00", "ticket_no": None, "merged_at": None, "watch_until": None, "outcome": None, **extra}


def test_same_as_never_joins_causes_of_different_kinds(world):
    engine = world.ctx.engine
    causes.save(engine, [_stored("c-circle", ["job:lint"]), _stored("c-stand", ["standstill:12"]), _stored("c-slow", ["slow:test"])])
    for keep, drop in (("c-circle", "c-stand"), ("c-stand", "c-circle"), ("c-circle", "c-slow"), ("c-slow", "c-stand")):
        assert causes.merge(engine, keep, drop) == ""
    assert {c["key"] for c in causes.load(engine)} == {"c-circle", "c-stand", "c-slow"}
    assert causes.kind_of(causes.get(engine, "c-stand")) == causes.STANDSTILL
    assert causes.merge(engine, "c-circle", "c-circle2") == ""


def test_joining_a_cause_with_an_open_ticket_removes_the_spent_offers(world):
    first = make_card(world)
    write_recorded(world.ctx, "1474")
    sweep_at(world, "20:16:00")
    [other] = [p for p in cause_rows(world) if p.key != first and "review:1474:n_rev_ui" in store.data_of(p)["sigs"]]
    causes.set_ticket(world.ctx.engine, first, 900)
    causes._mutate(world.ctx.engine, first, reported=True)
    world.spy.reply = reply(same_as=first)
    go(agent.decide(world.rt, other.key))
    kept = causes.get(world.ctx.engine, other.key)
    assert kept["ticket_no"] == 900 and kept["reported"]
    actions_left = [o["action"] for o in decision_of(world, other.key)["options"]]
    assert "open_cause_ticket" not in actions_left and "report_mifal" not in actions_left
    assert actions_left
