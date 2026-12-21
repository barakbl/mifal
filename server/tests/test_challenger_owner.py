"""Challenger patterns about the owner's decisions (#1211): O1 to O7 at 3 cases and 2, the cap, rulings and the toggle."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import Session, select

from mifal import challenges, features
from mifal.db import (
    ChallengeEffectRow, ChallengeRow, IssueRow, RulingRow, RunRow, ScorecardRow, SuggestionRow, TriageRow, create_tables, make_engine,
)
from mifal.runtime import challenger_cards, challenger_owner as co
from mifal.runtime.paths import RuntimePaths

TOGGLE = "mifal-1204-challenger"
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def paths(project) -> RuntimePaths:
    return RuntimePaths(project)


@pytest.fixture
def engine(project):
    eng = make_engine(project.db_path)
    create_tables(eng)
    return eng


def ago(days: float) -> datetime:
    return NOW - timedelta(days=days)


def add_run(engine, ticket, seq=1, *, days=1, status="succeeded", reason=None, **card):
    base = {
        "result": {"status": status, "error_reason": reason}, "plan": {"planner_steps": 1, "questions_settled_by": {"skipped": 0}},
        "code": {"limits_hit": 0}, "review": {"rounds": 1, "serious_findings": {}}, "help": {"owner_reruns": 0},
        "rework": {"steps": 0, "share": 0.0}, "clean_pass": True,
    }
    for k, v in card.items():
        base[k] = {**base.get(k, {}), **v} if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    with Session(engine) as s:
        s.add(RunRow(ticket=str(ticket), seq=seq, kind="issue", status=status, finished_at=ago(days).isoformat()))
        s.add(ScorecardRow(ticket=str(ticket), seq=seq, version=1, data_json=json.dumps(base)))
        s.commit()


def add_issue(engine, number, body="", autonomy=None):
    with Session(engine) as s:
        s.add(IssueRow(number=number, body=body, url=f"https://example.test/{number}", autonomy=autonomy))
        s.commit()


def data(engine, paths, now=NOW):
    return co.load(paths, engine, now)


def one(patterns, key):
    found = [p for p in patterns if p.key == key]
    assert len(found) == 1, [p.key for p in patterns]
    p = found[0]
    assert p.title.endswith("?")
    return p


def test_has_criteria():
    assert co.has_criteria("## Acceptance criteria\n- x")
    assert co.has_criteria("- [ ] a\n- [x] b")
    assert not co.has_criteria("- [ ] only one")


@pytest.mark.parametrize("n,expected", [(3, 1), (2, 0)])
def test_o1_skipped_questions_then_a_second_plan(engine, paths, n, expected):
    for t in range(1, n + 1):
        add_run(engine, t, plan={"planner_steps": 2, "questions_settled_by": {"skipped": 2}})
    add_run(engine, 90, plan={"planner_steps": 2, "questions_settled_by": {"skipped": 0}})  # no skipped question: not a case
    patterns = co.rule_o1(data(engine, paths), NOW)
    assert len(patterns) == expected
    if expected:
        assert one(patterns, "O1").count == 3 and "6 questions" in patterns[0].text


def test_o1_counts_a_serious_finding_but_not_a_false_alarm(engine, paths):
    serious = {"R": {"total": 1, "not_confirmed": 0}}
    false_alarm = {"R": {"total": 1, "not_confirmed": 1}}
    for t in (1, 2, 3):
        add_run(engine, t, plan={"questions_settled_by": {"skipped": 1}}, review={"serious_findings": serious})
    add_run(engine, 4, plan={"questions_settled_by": {"skipped": 1}}, review={"serious_findings": false_alarm})
    assert one(co.rule_o1(data(engine, paths), NOW), "O1").count == 3


@pytest.mark.parametrize("n,expected", [(3, 1), (2, 0)])
def test_o2_tickets_without_criteria_and_review_rounds(engine, paths, n, expected):
    for t in range(1, n + 1):
        add_issue(engine, t, "just do it")
        add_run(engine, t, review={"rounds": 3})
    add_issue(engine, 50, "## Acceptance criteria\n- ok")
    add_run(engine, 50, review={"rounds": 1})
    patterns = co.rule_o2(data(engine, paths), NOW)
    assert len(patterns) == expected
    if expected:
        assert "3 of 3" in patterns[0].text and "1.0 rounds" in patterns[0].text and patterns[0].cases[0]["url"]


def retired(i, approved=20, retired_days=5):
    return co.RetiredNote(f"n{i}", ago(approved), ago(retired_days), "recheck", "r")


@pytest.mark.parametrize("n,expected", [(3, 1), (2, 0)])
def test_o3_notes_retired_within_30_days_of_approval(n, expected):
    notes = [retired(i) for i in range(n)] + [retired(9, approved=100, retired_days=5)]  # lived long: not a case
    patterns = co.rule_o3(notes, NOW)
    assert len(patterns) == expected
    if expected:
        one(patterns, "O3")


def test_o3_ignores_a_retirement_outside_the_window():
    assert co.rule_o3([retired(i, approved=90, retired_days=40) for i in range(3)], NOW) == []


@pytest.mark.parametrize("n,expected", [(3, 1), (2, 0)])
def test_o4_manual_retries_that_failed_the_same_way(engine, paths, monkeypatch, n, expected):
    for t in range(1, n + 1):
        add_run(engine, t, 1, days=3, status="failed", reason="limit:turns")
        add_run(engine, t, 2, days=2, status="failed", reason="limit:turns", help={"owner_reruns": 1})
    add_run(engine, 70, 1, days=3, status="failed", reason="a")
    add_run(engine, 70, 2, days=2, status="failed", reason="b", help={"owner_reruns": 1})  # a different failure
    add_run(engine, 71, 1, days=3, status="failed", reason="a")
    add_run(engine, 71, 2, days=2, status="failed", reason="a")  # not started by the owner
    patterns = co.rule_o4(data(engine, paths), NOW)
    assert len(patterns) == expected
    if expected:
        assert one(patterns, "O4").count == 3


def suggestion(i, *, agreed=None, outcome="pending", key="p", at=5):
    return SuggestionRow(id=i, at=ago(at).isoformat(), problem_key=key, agreed=agreed, outcome=outcome, outcome_at=ago(at).isoformat())


@pytest.mark.parametrize("n,expected", [(3, 1), (2, 0)])
def test_o5_agreed_failures_and_dismissed_problems_that_stayed(n, expected):
    rows = [suggestion(1, agreed=True, outcome="failed", key="a"), suggestion(2, agreed=True, outcome="failed", key="b")]
    if n == 3:
        rows.append(suggestion(3, outcome="dismissed", key="c", at=6))
        rows.append(suggestion(4, key="c", at=2))  # the same problem came back
    rows.append(suggestion(5, outcome="dismissed", key="gone", at=6))  # never came back: not a case
    patterns = co.rule_o5(rows, NOW)
    assert len(patterns) == expected
    if expected:
        p = one(patterns, "O5")
        assert "2 manager suggestions" in p.text and "1 dismissed" in p.text


@pytest.mark.parametrize("n,expected", [(3, 1), (2, 0)])
def test_o6_autonomy_against_how_tickets_went(engine, paths, n, expected):
    for t in range(1, 5):
        add_issue(engine, t, autonomy=1)
        bad = t <= n
        add_run(engine, t, rework={"steps": 2 if bad else 0, "share": 0.5 if bad else 0.0}, clean_pass=not bad)
    patterns = co.rule_o6(data(engine, paths), NOW)
    assert len(patterns) == expected
    if expected:
        p = one(patterns, "O6:autonomy=1")
        assert "3 of 4" in p.text and "0.4" in p.text


def test_o6_priority_from_triage(engine, paths):
    with Session(engine) as s:
        for t in (1, 2, 3):
            s.add(TriageRow(number=t, priority="high"))
        s.commit()
    for t in (1, 2, 3):
        add_run(engine, t, clean_pass=False)
    one(co.rule_o6(data(engine, paths), NOW), "O6:priority=high")


def test_a_case_older_than_30_days_does_not_count(engine, paths):
    for t in (1, 2):
        add_run(engine, t, days=1, plan={"planner_steps": 2, "questions_settled_by": {"skipped": 1}})
    add_run(engine, 3, days=45, plan={"planner_steps": 2, "questions_settled_by": {"skipped": 1}})
    assert co.rule_o1(data(engine, paths), NOW) == []


@pytest.mark.parametrize("n,expected", [(3, 1), (2, 0)])
def test_o7_a_setting_that_was_hit_often(engine, paths, monkeypatch, n, expected):
    for t in range(1, n + 1):
        add_run(engine, t, status="failed", reason="limit:turns", code={"limits_hit": 1})
    d = data(engine, paths)
    for r in d.runs:
        r.limits = ["turns"]
    patterns = co.rule_o7(d, NOW)
    assert len(patterns) == expected
    if expected:
        assert one(patterns, "O7:turns").count == 3


# --- cards: the cap, the queue and the rulings -------------------------------------------------------------------------


def pat(key, count=3):
    return co.Pattern(key, key, f"{key}?", "text", [{"ref": str(i), "url": "", "fact": "f"} for i in range(count)])


def cards(engine):
    with Session(engine) as s:
        return {c.pattern_key: c for c in s.exec(select(ChallengeRow).where(ChallengeRow.target == "owner")).all()}


def open_keys(engine):
    return {k for k, c in cards(engine).items() if c.state != "closed"}


def run_sweep(engine, patterns, cap=3, now=NOW):
    challenger_cards.raise_cards(engine, patterns, now)
    return challenger_cards.promote(engine, patterns, cap, now)


def test_a_fourth_card_waits_until_one_is_answered(engine):
    ps = [pat(k) for k in ("A", "B", "C", "D")]
    for i, p in enumerate(ps):  # one pattern appears per sweep: A is the oldest
        run_sweep(engine, ps[: i + 1], now=ago(10 - i))
    assert open_keys(engine) == {"A", "B", "C"}
    assert run_sweep(engine, ps) == 0
    assert "D" not in cards(engine)
    # the owner dismisses B through the same call the API uses: its card closes and the ruling is written
    challenges.dismiss(engine, cards(engine)["B"].id, NOW, "owner", "decided")
    assert run_sweep(engine, [p for p in ps if p.key != "B"]) == 1
    assert open_keys(engine) == {"A", "C", "D"}


def test_an_owner_card_without_a_proposal_waits_in_your_call_and_a_fourth_card_waits_in_the_queue(engine):
    ps = [pat(k) for k in ("A", "B", "C", "D")]
    run_sweep(engine, ps)
    assert {c.pattern_key: c.state for c in cards(engine).values()} == {"A": "your_call", "B": "your_call", "C": "your_call"}
    assert all(c.proposal_kind == "none" and c.source == "owner" for c in cards(engine).values())
    assert "D" not in cards(engine)


def test_agree_on_an_owner_card_records_the_answer_and_nothing_else(engine):
    run_sweep(engine, [pat("A")])
    card = cards(engine)["A"]
    row = challenges.accept(engine, card.id, NOW, "owner")
    assert row.state == "applied"
    with Session(engine) as s:
        assert s.exec(select(ChallengeEffectRow)).all() == []


def test_owner_cards_that_wait_in_new_move_to_your_call_once(engine):
    run_sweep(engine, [pat("A")])
    with Session(engine) as s:
        c = s.exec(select(ChallengeRow)).one()
        c.state = "new"  # a card made before #1281
        s.add(c)
        s.commit()
    assert challenger_cards.ask_waiting(engine, NOW) == 1
    assert cards(engine)["A"].state == "your_call"
    assert challenger_cards.ask_waiting(engine, NOW) == 0


def test_an_owner_card_shows_in_the_inbox_list_with_its_cases(engine):
    run_sweep(engine, [pat("A", 4)])
    card = cards(engine)["A"]
    assert card in challenges.attention_cards(engine)
    assert len(challenges.cases_of(engine, card.id)) == 4
    assert len(json.loads(card.evidence_json)) == 4


def test_the_oldest_waiting_pattern_opens_first_and_a_zero_cap_opens_none(engine):
    challenger_cards.raise_cards(engine, [pat("NEW")], ago(1))
    challenger_cards.raise_cards(engine, [pat("OLD")], ago(5))
    both = [pat("NEW"), pat("OLD")]
    assert challenger_cards.promote(engine, both, 0, NOW) == 0
    assert cards(engine) == {}
    assert challenger_cards.promote(engine, both, 1, NOW) == 1
    assert open_keys(engine) == {"OLD"}


def test_a_pattern_raised_again_refreshes_its_card(engine):
    run_sweep(engine, [pat("A", 3)], now=ago(2))
    run_sweep(engine, [pat("A", 4)], now=ago(1))
    (card,) = cards(engine).values()
    assert len(challenges.cases_of(engine, card.id)) == 4 and len(json.loads(card.evidence_json)) == 4


def test_a_pattern_the_owner_answered_is_not_raised_again_until_its_cases_grow(engine):
    run_sweep(engine, [pat("A", 3)], now=ago(2))
    card = cards(engine)["A"]
    assert card.state == "your_call"  # #1281: an owner card waits for the owner's answer at once
    challenges.accept(engine, card.id, ago(2), "owner")
    assert run_sweep(engine, [pat("A", 3)]) == 0
    assert run_sweep(engine, [pat("A", 4)]) == 1
    assert len(challenges.list_challenges(engine, target="owner")) == 2


def test_a_pattern_that_goes_away_leaves_the_queue(engine):
    ps = [pat(k) for k in ("A", "B")]
    run_sweep(engine, ps, cap=1)
    assert open_keys(engine) == {"A"}
    run_sweep(engine, [ps[0]], cap=1)  # B is no longer a pattern
    challenges.dismiss(engine, cards(engine)["A"].id, NOW, "owner", "decided")
    assert run_sweep(engine, [ps[1]], cap=1) == 1  # B comes back as a new pattern, not from a stale queue entry


def ruling(engine, key, cases, revoked=False, days=1):
    with Session(engine) as s:
        s.add(RulingRow(pattern_key=key, case_count=cases, created_at=ago(days).isoformat(),
                        revoked_at=NOW.isoformat() if revoked else None))
        s.commit()


def test_a_ruling_stops_the_pattern_until_the_cases_doubled(engine):
    ruling(engine, "A", 3)
    rulings = challenger_cards.active_rulings(engine)
    assert challenger_cards.gate([pat("A", 3)], rulings) == []
    assert challenger_cards.gate([pat("A", 5)], rulings) == []
    assert len(challenger_cards.gate([pat("A", 6)], rulings)) == 1
    assert len(challenger_cards.gate([pat("B", 3)], rulings)) == 1  # another pattern is untouched


def test_a_revoked_ruling_stops_counting(engine):
    ruling(engine, "A", 3, revoked=True)
    assert len(challenger_cards.gate([pat("A", 3)], challenger_cards.active_rulings(engine))) == 1


def test_a_newer_ruling_replaces_an_older_one(engine):
    ruling(engine, "A", 3, days=10)
    ruling(engine, "A", 6, days=1)
    assert challenger_cards.gate([pat("A", 6)], challenger_cards.active_rulings(engine)) == []
    assert len(challenger_cards.gate([pat("A", 12)], challenger_cards.active_rulings(engine))) == 1


def test_dismissing_a_card_makes_the_ruling_the_gate_reads(engine):
    run_sweep(engine, [pat("A", 3)])
    challenges.dismiss(engine, cards(engine)["A"].id, NOW, "owner", "decided")
    rulings = challenger_cards.active_rulings(engine)
    assert challenger_cards.gate([pat("A", 5)], rulings) == []
    assert len(challenger_cards.gate([pat("A", 6)], rulings)) == 1
    (r,) = challenges.list_rulings(engine)
    challenges.revoke_ruling(engine, r.id, NOW, "owner")
    assert len(challenger_cards.gate([pat("A", 3)], challenger_cards.active_rulings(engine))) == 1


# --- the toggle and the whole sweep -------------------------------------------------------------------------------------


def seed_o1(engine):
    for t in (1, 2, 3):
        add_run(engine, t, plan={"planner_steps": 2, "questions_settled_by": {"skipped": 1}})


def test_off_nothing_runs_and_nothing_is_written(engine, paths, project):
    seed_o1(engine)
    assert challenger_cards.sweep(paths, engine, project.home, NOW) == []
    assert cards(engine) == {}


def test_on_a_sweep_opens_a_card_once(engine, paths, project):
    seed_o1(engine)
    features.set_feature(project.home, TOGGLE, "on")
    assert [p.key for p in challenger_cards.sweep(paths, engine, project.home, NOW)] == ["O1"]
    challenger_cards.sweep(paths, engine, project.home, NOW)
    (card,) = cards(engine).values()
    assert card.state == "your_call" and len(challenges.cases_of(engine, card.id)) == 3
    ruling(engine, "O1", 3)
    assert challenger_cards.sweep(paths, engine, project.home, NOW) == []


def test_a_sweep_holds_the_lock_while_it_reads_and_writes(engine, paths, project, monkeypatch):
    features.set_feature(project.home, TOGGLE, "on")
    seen = []

    def spy(*a, **k):
        seen.append(challenger_cards._SWEEP_LOCK.locked())
        return []

    monkeypatch.setattr(challenger_cards.challenger_owner, "collect", spy)
    challenger_cards.sweep(paths, engine, project.home, NOW)
    assert seen == [True]
    assert not challenger_cards._SWEEP_LOCK.locked()
