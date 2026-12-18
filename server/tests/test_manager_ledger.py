"""The manager's suggestion ledger (#1032, docs/manager.md, "Scoring"): one row per decision, outcome rules on a fake
clock, who chose and how, the backfill, the scoreboard and the brief. No sleep, no agent, no threads."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from manager_helpers import Spy, decision, patch_action, stub_ports
from sqlmodel import Session, col, select
from test_manager_agent import go, waiting
from test_manager_auto import AutoRuntime, stub
from test_manager_detect import ctx  # noqa: F401  (fixture)
from test_manager_loop import rt  # noqa: F401  (fixture)

from mifal.api.manager_routes import person_of
from mifal.db import ManagerEventRow, ManagerProblemRow, SuggestionRow
from mifal.runtime.manager import agent, apply, auto, detect, ledger, store
from mifal.runtime.manager.sweep import sweep_once

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def minutes(n: float) -> datetime:
    return T0 + timedelta(minutes=n)


def rows(engine) -> list[SuggestionRow]:
    with Session(engine) as s:
        return list(s.exec(select(SuggestionRow).order_by(col(SuggestionRow.id))).all())


def the_row(engine, n: int = 0) -> SuggestionRow:
    return rows(engine)[n]


def decided(ctx, key="k1", kind="run_failed", ticket=1, at=T0, rec=0, confidence=0.9, model=agent.SONNET, options=None,
            prompt_sha="p1", first=None) -> int:
    """A problem with a stored decision and its ledger row; returns the decision event id."""
    store.upsert_problem(ctx.engine, detect.Problem(key=key, kind=kind, ticket=ticket, summary=f"{kind} on #{ticket}"), at)
    data = decision(recommended=rec, confidence=confidence, **({"options": options} if options else {}))
    first_id = None
    if first is not None:
        first_id = store.add_event(ctx.engine, "decision", "first", at=at, problem_key=key, ticket=ticket,
                                   data={"valid": True, "model": agent.SONNET, **decision(recommended=first)})
    eid = store.add_event(ctx.engine, "decision", data["analysis"], at=at, problem_key=key, ticket=ticket,
                          data={"valid": True, "model": model, "effort": "medium", "prompt_sha": prompt_sha, **data})
    problem = store.get_problem(ctx.engine, key)
    store.set_state(ctx.engine, key, "waiting_owner", last_decision_id=eid)
    ledger.record_decision(ctx.engine, problem, eid, at, first_id, first is not None)
    return eid


def apply_it(ctx, eid, action="resume", at=minutes(1), source="inbox", person="owner", params=None):
    ledger.record_choice(ctx.engine, eid, action, params or {}, source, person, at)


# ---- one row per decision ------------------------------------------------------------------------


def test_a_decision_writes_one_row_with_everything_the_ticket_lists(ctx):
    eid = decided(ctx, confidence=0.75)
    (row,) = rows(ctx.engine)
    assert (row.role, row.kind, row.problem_key, row.ticket, row.decision_event_id) == ("manager", "run_failed", "k1", 1, eid)
    assert (row.model, row.effort, row.prompt_sha, row.escalated, row.first_opinion) == (agent.SONNET, "medium", "p1", False, None)
    assert row.recommended == "resume" and row.confidence == 0.75 and row.chosen is None and row.agreed is None
    assert [o["action"] for o in json.loads(row.options_json)] == ["resume", "retry_scratch"]
    assert row.outcome == "pending"
    ledger.record_decision(ctx.engine, store.get_problem(ctx.engine, "k1"), eid, T0)
    assert len(rows(ctx.engine)) == 1  # the same decision is not written twice


def test_sonnets_opinion_is_kept_when_opus_decides(ctx):
    decided(ctx, model=agent.OPUS, rec=1, first=0)
    row = the_row(ctx.engine)
    assert (row.model, row.escalated, row.first_opinion, row.recommended) == (agent.OPUS, True, "resume", "retry_scratch")


def test_a_new_decision_settles_the_earlier_row_first(ctx):
    first = decided(ctx)
    apply_it(ctx, first)  # applied, the cause stayed
    decided(ctx, at=minutes(20), model=agent.OPUS)
    old, new = rows(ctx.engine)
    assert old.outcome == "failed" and "decided again" in old.outcome_reason and new.outcome == "pending"
    decided(ctx, key="k2", ticket=2, at=T0)
    decided(ctx, key="k2", ticket=2, at=minutes(5))  # never chosen
    assert [r.outcome for r in rows(ctx.engine)[2:]] == ["expired", "pending"]


# ---- the outcome rules ---------------------------------------------------------------------------


def resolve(ctx, key, at):
    ledger.on_resolved(ctx.engine, [key], at)


def test_worked_when_the_cause_is_gone_within_the_window(ctx):
    decided(ctx)
    apply_it(ctx, rows(ctx.engine)[0].decision_event_id, at=minutes(1))
    resolve(ctx, "k1", minutes(15))
    row = the_row(ctx.engine)
    assert row.outcome == "worked" and row.agreed is True and row.outcome_reason == "cause gone 14 min after resume"


def test_failed_when_the_cause_is_gone_only_after_the_window(ctx):
    eid = decided(ctx)
    apply_it(ctx, eid, at=minutes(0))
    resolve(ctx, "k1", minutes(61))
    assert the_row(ctx.engine).outcome == "failed"


def test_failed_when_the_cause_is_still_there_after_the_window(ctx):
    eid = decided(ctx)
    apply_it(ctx, eid, at=minutes(0))
    ledger.sweep(ctx.engine, minutes(59))
    assert the_row(ctx.engine).outcome == "pending"
    ledger.sweep(ctx.engine, minutes(61))
    assert the_row(ctx.engine).outcome == "failed"


def test_a_wait_has_its_minutes_plus_fifteen(ctx):
    options = [{"action": "wait", "params": {"minutes": 30}, "label": "Wait", "why": "x"}]
    eid = decided(ctx, options=options)
    apply_it(ctx, eid, action="wait", at=minutes(0), params={"minutes": 30})
    resolve(ctx, "k1", minutes(44))
    assert the_row(ctx.engine).outcome == "worked"
    eid = decided(ctx, key="k2", ticket=2, options=options)
    apply_it(ctx, eid, action="wait", at=minutes(0), params={"minutes": 30})
    resolve(ctx, "k2", minutes(46))
    assert rows(ctx.engine)[1].outcome == "failed"


def test_failed_by_a_new_problem_of_the_same_kind_on_the_same_ticket(ctx):
    eid = decided(ctx, key="run-1")
    apply_it(ctx, eid)
    resolve(ctx, "run-1", minutes(10))
    assert the_row(ctx.engine).outcome == "worked"
    # the cause key changes with the run: the kind and the ticket decide
    store.upsert_problem(ctx.engine, detect.Problem(key="run-2", kind="run_failed", ticket=1, summary="again"), minutes(120))
    row = the_row(ctx.engine)
    assert row.outcome == "failed" and "came up on #1" in row.outcome_reason


def test_a_worked_row_older_than_a_day_is_final_and_other_tickets_do_not_count(ctx):
    eid = decided(ctx, key="run-1")
    apply_it(ctx, eid)
    resolve(ctx, "run-1", minutes(10))
    ledger.on_back(ctx.engine, "run_failed", 2, minutes(30))  # another ticket
    ledger.on_back(ctx.engine, "environment", 1, minutes(30))  # another kind
    assert the_row(ctx.engine).outcome == "worked"
    ledger.on_back(ctx.engine, "run_failed", 1, minutes(24 * 60 + 5))
    assert the_row(ctx.engine).outcome == "worked"


def test_undone(ctx):
    eid = decided(ctx)
    action = store.add_event(ctx.engine, "owner_choice", "chose", at=minutes(1), problem_key="k1", ticket=1,
                             data={"decision": eid, "action": "resume"})
    apply_it(ctx, eid)
    undo = store.add_event(ctx.engine, "undo", "undone", at=minutes(7), problem_key="k1", ticket=1, data={"of": action})
    store.mark_undone(ctx.engine, action, undo)
    row = the_row(ctx.engine)
    assert row.outcome == "undone" and row.outcome_at == minutes(7).isoformat()


def test_dismissed(ctx):
    eid = decided(ctx)
    ledger.on_dismissed(ctx.engine, eid, minutes(3), "inbox", "owner")
    row = the_row(ctx.engine)
    assert (row.outcome, row.chosen, row.agreed, row.person) == ("dismissed", None, None, "owner")


def test_resolved_alone(ctx):
    decided(ctx)
    resolve(ctx, "k1", minutes(30))
    assert the_row(ctx.engine).outcome == "resolved_alone"


def test_expired_after_seven_days(ctx):
    decided(ctx)
    ledger.sweep(ctx.engine, T0 + timedelta(days=6, hours=23))
    assert the_row(ctx.engine).outcome == "pending"
    ledger.sweep(ctx.engine, T0 + timedelta(days=7))
    assert the_row(ctx.engine).outcome == "expired"


def test_the_store_hooks_settle_rows_on_resolve_gone_and_back_again(ctx):
    eid = decided(ctx)
    apply_it(ctx, eid)
    store.resolve_gone(ctx.engine, set(), minutes(20))
    assert the_row(ctx.engine).outcome == "worked"
    store.upsert_problem(ctx.engine, detect.Problem(key="k1", kind="run_failed", ticket=1, summary="Back"), minutes(40))
    assert the_row(ctx.engine).outcome == "failed"


def test_a_ledger_bug_never_breaks_the_store(ctx, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("bug")

    monkeypatch.setattr(ledger, "on_resolved", boom)
    decided(ctx)
    assert store.resolve_gone(ctx.engine, set(), minutes(5)) == ["k1"]


# ---- who chose and how ---------------------------------------------------------------------------


def test_an_inbox_click_is_owner_a_tailnet_click_is_the_login_and_a_chat_card_is_chat(client, ctx, monkeypatch):
    async def resume(c, row, params, label):
        return "Resumed."

    patch_action(monkeypatch, "resume", resume)
    for key, ticket in (("a", 1), ("b", 2), ("c", 3)):
        waiting(ctx, key=key, ticket=ticket)
        problem = store.get_problem(ctx.engine, key)
        ledger.record_decision(ctx.engine, problem, problem.last_decision_id, T0)
    base = "/api/repos/test/manager/problems"
    assert client.post(f"{base}/a/apply", json={"option": 0}).status_code == 200
    login = person_of(SimpleNamespace(headers={"Tailscale-User-Login": " Ann@Example.com "}))  # what the route passes on
    assert person_of(SimpleNamespace(headers={})) == "owner" and login == "ann@example.com"
    go(apply.apply_option(ctx, "b", 0, person=login))
    assert client.post(f"{base}/c/act", json={"action": "resume", "params": {}, "label": "Resume"}).status_code == 200
    a, b, c = rows(ctx.engine)
    assert (a.source, a.person, a.chosen, a.agreed) == ("inbox", "owner", "resume", True)
    assert (b.source, b.person) == ("inbox", "ann@example.com")
    assert (c.source, c.person) == ("chat", "owner")


def test_a_telegram_button_and_dismiss_carry_the_telegram_user(ctx, monkeypatch):
    from mifal.chat import notify

    async def resume(c, row, params, label):
        return "Resumed."

    patch_action(monkeypatch, "resume", resume)
    patch_action(monkeypatch, "retry_scratch", resume)
    for key, ticket in (("a", 1), ("b", 2)):
        waiting(ctx, key=key, ticket=ticket)
        problem = store.get_problem(ctx.engine, key)
        ledger.record_decision(ctx.engine, problem, problem.last_decision_id, T0)
    go(notify._manager_act(ctx, SimpleNamespace(problem_key="a"), "o1", "telegram:42"))  # noqa: SLF001
    go(notify._manager_act(ctx, SimpleNamespace(problem_key="b"), "d", "telegram:42"))  # noqa: SLF001
    a, b = rows(ctx.engine)
    assert (a.source, a.person, a.chosen, a.agreed) == ("telegram", "telegram:42", "retry_scratch", False)
    assert (b.source, b.person, b.outcome) == ("telegram", "telegram:42", "dismissed")


def test_an_automatic_action_has_source_auto_and_no_person(ctx):
    rt = stub(ctx)
    key = waiting(ctx, ticket=3)
    problem = store.get_problem(ctx.engine, key)
    ledger.record_decision(ctx.engine, problem, problem.last_decision_id, T0)
    assert go(auto.maybe_auto(rt, key)) is True
    row = the_row(ctx.engine)
    assert (row.source, row.person, row.chosen, row.agreed) == ("auto", None, "resume", True)


# ---- retention and the backfill ------------------------------------------------------------------


def test_rows_are_kept_for_365_days_and_not_pruned_with_the_activity_log(ctx):
    now = T0 + timedelta(days=400)
    decided(ctx, key="old", ticket=1, at=now - timedelta(days=366))
    decided(ctx, key="mid", ticket=2, at=now - timedelta(days=100))
    store.prune(ctx.engine, now)  # 90 days: the activity log is pruned, the ledger is not
    assert len(rows(ctx.engine)) == 2
    ledger.sweep(ctx.engine, now)
    assert [r.problem_key for r in rows(ctx.engine)] == ["mid"]


def seed_history(ctx) -> None:
    """Kept events of one problem: detected, a decision, the owner's choice, the cause gone; and a dismissed one."""
    store.upsert_problem(ctx.engine, detect.Problem(key="h1", kind="run_failed", ticket=5, summary="x"), T0)
    data = decision(recommended=0)
    d1 = store.add_event(ctx.engine, "decision", "a", at=minutes(1), problem_key="h1", ticket=5,
                         data={"valid": True, "model": agent.SONNET, **data})
    store.add_event(ctx.engine, "owner_choice", "chose", at=minutes(2), problem_key="h1", ticket=5,
                    data={"decision": d1, "action": "retry_scratch", "params": {}, "kind": "run_failed"})
    store.add_event(ctx.engine, "resolved", "gone", at=minutes(10), problem_key="h1", ticket=5)
    store.upsert_problem(ctx.engine, detect.Problem(key="h2", kind="environment", ticket=6, summary="y"), minutes(20))
    d2 = store.add_event(ctx.engine, "decision", "b", at=minutes(21), problem_key="h2", ticket=6,
                         data={"valid": True, "model": agent.OPUS, **data})
    store.add_event(ctx.engine, "owner_choice", "Dismissed", at=minutes(22), problem_key="h2", ticket=6,
                    data={"dismissed": True, "decision": d2})
    store.add_event(ctx.engine, "decision", "bad", at=minutes(30), problem_key="h2", ticket=6, data={"valid": False})


def test_the_backfill_builds_rows_from_the_kept_events_once(ctx):
    seed_history(ctx)
    assert ledger.backfill(ctx.engine, ctx.project, minutes(60)) == 2
    first, second = rows(ctx.engine)
    assert (first.kind, first.chosen, first.agreed, first.outcome, first.source) == ("run_failed", "retry_scratch", False, "worked", "inbox")
    assert (first.prompt_sha, first.person) == (None, None)
    assert (second.kind, second.outcome, second.model) == ("environment", "dismissed", agent.OPUS)
    assert ledger.backfill(ctx.engine, ctx.project, minutes(60)) == 0  # the marker
    assert len(rows(ctx.engine)) == 2


def test_the_backfill_keeps_sonnets_opinion_when_opus_answered_in_the_same_pass(ctx):
    store.upsert_problem(ctx.engine, detect.Problem(key="h1", kind="run_failed", ticket=5, summary="x"), T0)
    for model, rec in ((agent.SONNET, 0), (agent.OPUS, 1)):
        store.add_event(ctx.engine, "decision", "a", at=minutes(1), problem_key="h1", ticket=5,
                        data={"valid": True, "model": model, **decision(recommended=rec)})
    ledger.backfill(ctx.engine, ctx.project, minutes(2))
    (row,) = rows(ctx.engine)
    assert (row.model, row.escalated, row.first_opinion, row.recommended) == (agent.OPUS, True, "resume", "retry_scratch")


def test_the_sweep_runs_the_backfill(ctx, rt):
    from test_manager_detect import turn_on

    turn_on(ctx)
    seed_history(ctx)
    sweep_once(rt)
    assert len(rows(ctx.engine)) == 2


# ---- the scoreboard ------------------------------------------------------------------------------


def make_rows(ctx, n, kind="run_failed", agreed=True, outcome="worked", model=agent.SONNET, confidence=0.9, person=None,
              prompt_sha="p1", start=0):
    for i in range(n):
        key = f"{kind}-{agreed}-{outcome}-{model}-{person}-{prompt_sha}-{start + i}"
        eid = decided(ctx, key=key, kind=kind, ticket=100 + start + i, at=minutes(start + i), model=model,
                      confidence=confidence, prompt_sha=prompt_sha)
        apply_it(ctx, eid, action="resume" if agreed else "retry_scratch", at=minutes(start + i + 1), person=person)
        with Session(ctx.engine) as s:
            row = s.exec(select(SuggestionRow).where(SuggestionRow.decision_event_id == eid)).one()
            row.outcome = outcome
            s.add(row)
            s.commit()


def board(client, **q):
    got = client.get("/api/repos/test/manager/scoreboard", params=q)
    assert got.status_code == 200, got.text
    return got.json()


def test_the_scoreboard_counts_rates_calibration_and_few(client, ctx):
    make_rows(ctx, 4, outcome="worked", confidence=0.9)
    make_rows(ctx, 1, outcome="failed", confidence=0.5, start=10)
    make_rows(ctx, 2, agreed=False, outcome="failed", confidence=0.7, start=20)
    decided(ctx, key="open", ticket=999, at=minutes(40))  # shown, nothing chosen
    got = board(client, days=365)
    kind = next(k for k in got["kinds"] if k["model"] is None)
    assert (kind["shown"], kind["agreed"], kind["overruled"], kind["dismissed"]) == (8, 5, 2, 0)
    assert kind["outcomes"]["worked"] == 4 and kind["outcomes"]["failed"] == 3 and kind["outcomes"]["pending"] == 1
    assert kind["worked_applied"] == {"n": 7, "k": 4, "rate": 0.57, "few": False}
    assert kind["worked_recommended"] == {"n": 5, "k": 4, "rate": 0.8, "few": False}
    cal = {c["bucket"]: c for c in kind["calibration"]}
    assert (cal["<0.6"]["n"], cal["0.6-0.8"]["n"], cal[">0.8"]["n"]) == (1, 2, 4)
    assert cal[">0.8"]["few"] is True and cal[">0.8"]["rate"] == 1.0
    assert kind["people"] == []
    assert any(k["model"] == agent.SONNET for k in got["kinds"])


def test_the_streak_is_broken_by_a_new_prompt(client, ctx):
    make_rows(ctx, 2, agreed=False, prompt_sha="old", start=0)
    make_rows(ctx, 3, agreed=True, prompt_sha="old", start=10)
    make_rows(ctx, 2, agreed=True, prompt_sha="new", start=20)
    kind = next(k for k in board(client, days=365)["kinds"] if k["model"] is None)
    assert kind["streak"] == {"agreed": True, "count": 2}


def test_opus_against_sonnet(client, ctx):
    for i, (first, rec, chosen) in enumerate([(0, 1, "retry_scratch"), (0, 1, "resume"), (1, 1, "retry_scratch")]):
        eid = decided(ctx, key=f"o{i}", ticket=200 + i, at=minutes(i), model=agent.OPUS, rec=rec, first=first)
        apply_it(ctx, eid, action=chosen, at=minutes(i + 1))
        with Session(ctx.engine) as s:
            row = s.exec(select(SuggestionRow).where(SuggestionRow.decision_event_id == eid)).one()
            row.outcome = "worked" if chosen == "retry_scratch" else "failed"
            s.add(row)
            s.commit()
    kind = next(k for k in board(client, days=365)["kinds"] if k["model"] is None)
    vs = kind["opus_vs_sonnet"]
    assert vs["changed"] == 2
    assert vs["opus_worked"] == {"n": 1, "k": 1, "rate": 1.0, "few": True}
    assert vs["sonnet_worked"] == {"n": 1, "k": 0, "rate": 0.0, "few": True}


def test_a_split_per_person_only_with_more_than_one_person(client, ctx):
    make_rows(ctx, 2, person="ann", start=0)
    assert next(k for k in board(client, days=365)["kinds"] if k["model"] is None)["people"] == []
    make_rows(ctx, 1, agreed=False, person="bob", start=10)
    people = next(k for k in board(client, days=365)["kinds"] if k["model"] is None)["people"]
    assert [(p["person"], p["shown"], p["agreed"], p["overruled"]) for p in people] == [("ann", 2, 2, 0), ("bob", 1, 0, 1)]


def test_the_days_filter_and_its_limits(client, ctx):
    old = datetime.now(timezone.utc) - timedelta(days=40)
    decided(ctx, key="old", at=old)
    decided(ctx, key="new", ticket=2, at=datetime.now(timezone.utc))
    assert next(k for k in board(client, days=30)["kinds"] if k["model"] is None)["shown"] == 1
    assert next(k for k in board(client, days=60)["kinds"] if k["model"] is None)["shown"] == 2
    assert client.get("/api/repos/test/manager/scoreboard", params={"days": 0}).status_code == 422
    assert client.get("/api/repos/test/manager/scoreboard", params={"days": 366}).status_code == 422


def test_an_empty_ledger_gives_an_empty_board(client, ctx):
    assert board(client) == {"days": 30, "kinds": []}


# ---- the brief -----------------------------------------------------------------------------------


def brief_for(ctx, now):
    rt = SimpleNamespace(engine=ctx.engine, manager_clock=lambda: now)
    return ledger.track_record_section(rt.engine, "run_failed", rt.manager_clock())


def test_the_track_record_needs_three_rows(ctx):
    now = minutes(100)
    make_rows(ctx, 2, start=0)
    assert brief_for(ctx, now) == []
    make_rows(ctx, 1, agreed=False, outcome="failed", start=10)
    text = "\n".join(brief_for(ctx, now))
    assert text.startswith("## Your track record for run_failed")
    assert "taken 2 of 3" in text and "Chosen instead: retry_scratch x1" in text
    assert "Applied options that worked: 2 of 3" in text and "resume -> retry_scratch -> failed" in text


def test_the_track_record_ignores_old_rows_and_is_cut_at_1000_characters(ctx):
    make_rows(ctx, 3, start=0)
    assert brief_for(ctx, minutes(0) + timedelta(days=31)) == []
    options = [{"action": f"act_{'x' * 200}_{i}", "params": {}, "label": "l", "why": "w"} for i in range(8)]
    for i in range(8):
        eid = decided(ctx, key=f"long{i}", ticket=300 + i, at=minutes(i), options=options, rec=0)
        apply_it(ctx, eid, action=f"act_{'x' * 200}_{i}", at=minutes(i + 1))
    text = "\n".join(brief_for(ctx, minutes(100)))
    assert len(text) <= 1000 and text.endswith("…")


def test_build_brief_carries_the_track_record_only_with_enough_rows(ctx, rt):
    from test_manager_detect import turn_on

    turn_on(ctx)
    row = waiting(ctx, key="cur", ticket=7)
    problem = store.get_problem(ctx.engine, row)
    rt.manager_clock = lambda: datetime.now(timezone.utc)
    assert "track record" not in agent.build_brief(rt, problem)
    now = datetime.now(timezone.utc)
    for i in range(3):
        eid = decided(ctx, key=f"t{i}", ticket=40 + i, at=now - timedelta(days=i + 1))
        apply_it(ctx, eid, at=now - timedelta(days=i + 1))
    assert "## Your track record for run_failed" in agent.build_brief(rt, problem)


def test_decide_writes_the_row_with_the_prompt_sha_and_the_escalation(ctx, rt):
    from test_manager_agent import switch_on

    switch_on(ctx.project)
    replies = iter([decision(recommended=0, confidence=0.4), decision(recommended=1, confidence=0.9)])
    rt.ports = stub_ports(Spy(lambda req: next(replies)))
    store.upsert_problem(ctx.engine, detect.Problem(key="d1", kind="run_failed", ticket=None, summary="x"), rt.manager_clock())
    rt.manager_clock.now += timedelta(minutes=30)  # settled
    outcome = go(agent.decide(rt, "d1"))
    assert outcome == "decided", store.list_events(ctx.engine)[:3]
    (row,) = rows(ctx.engine)
    assert (row.escalated, row.first_opinion, row.recommended, row.model) == (True, "resume", "retry_scratch", agent.OPUS)
    assert row.prompt_sha and len(row.prompt_sha) == 64 and row.effort
