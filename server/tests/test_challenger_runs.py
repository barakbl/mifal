"""The Challenger's run and setup rules (#1209): code only, no model, behind `mifal-1204-challenger`. Each rule has a case
at its threshold and nothing just below it; a second case joins the card; the weekly pass runs once per ISO week."""

from __future__ import annotations

import ast
import asyncio
import itertools
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from engine_stubs import Harness
from sqlmodel import Session, select

from mifal import features
from mifal.db import (
    ChallengeCaseRow, ChallengeEventRow, ChallengeRow, FindingRow, ScorecardRow, SettingRow, SuggestionRow,
    create_tables, make_engine,
)
from mifal.runtime import challenger_runs as cr
from mifal.runtime import scorecard
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.runindex import RunIndex, save_record
from mifal.schemas import RunError, RunRecord, StepRecord
from mifal.schemas.run_origin import RunActor

TOGGLE = "mifal-1204-challenger"
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
CLOCK = NOW + timedelta(hours=1)  # the fake "now": every seeded run finished at NOW + 30 minutes


def _at(minutes: int) -> str:
    return (NOW + timedelta(minutes=minutes)).isoformat()


def step(i: int, role: str | None, name: str, **kw) -> StepRecord:
    base = dict(id=f"{i:02d}-{name.lower().replace(' ', '-')}", index=i, node_id=name.lower().replace(" ", "-"),
                node_type="agent" if role else "check", node_name=name, role=role, status="succeeded", cost_usd=0.5)
    return StepRecord(**{**base, **kw})


def record(ticket="101", seq=1, status="succeeded", cost=2.0, steps=None, **kw) -> RunRecord:
    return RunRecord(ticket=ticket, seq=seq, kind="issue", status=status, created_at=_at(0), finished_at=_at(30),
                     steps=steps if steps is not None else [step(1, "coder", "Coder")], cost_usd=cost, **kw)


@pytest.fixture
def paths(project) -> RuntimePaths:
    return RuntimePaths(project)


@pytest.fixture
def engine(project):
    eng = make_engine(project.db_path)
    create_tables(eng)
    features.set_feature(project.home, TOGGLE, "on")
    return eng


@pytest.fixture
def home(project):
    return project.home


def seed(paths, engine, rec: RunRecord) -> dict:
    """Write the run, index it, build its scorecard; returns the card as a dict (a test may then edit it)."""
    save_record(paths, rec)
    RunIndex(paths.project, engine).upsert(rec)
    row = scorecard.ensure(paths, engine, rec.ticket, rec.seq)
    assert row is not None
    return json.loads(row.data_json)


def cases(engine, kind: str | None = None) -> list[ChallengeCaseRow]:
    with Session(engine) as s:
        rows = s.exec(select(ChallengeCaseRow)).all()
    return [r for r in rows if kind is None or r.kind == kind]


def after(paths, engine, home, card: dict) -> int:
    return cr.after_scorecard(paths, engine, card, CLOCK, home)


_ORD = itertools.count(1)


def finding(engine, ticket: str, seq: int, reviewer: str, outcome: str, *, severity="blocking", n=1, round_=1,
            file: str | None = None) -> None:
    with Session(engine) as s:
        for i in range(n):
            s.add(FindingRow(run_ticket=ticket, run_seq=seq, round=round_, step_id=f"04-{reviewer}", node_id=reviewer,
                             reviewer=reviewer, ordinal=next(_ORD), severity=severity, outcome=outcome, file=file))
        s.commit()


# ---- the per-run rules: a case at the threshold, nothing just below ------------------------------------------------


@pytest.mark.parametrize("share,hit", [(0.40, True), (0.39, False)])
def test_r1_rework_share(paths, engine, home, share, hit):
    card = seed(paths, engine, record())
    card["rework"]["share"] = share
    assert after(paths, engine, home, card) == int(hit)
    assert [c.kind for c in cases(engine)] == (["R1"] if hit else [])


def test_r1_a_rerun_is_not_review_rework(paths, engine, home):
    card = seed(paths, engine, record(seq=2))  # scorecard.build counts a rerun's whole cost as rework (share 1.0)
    assert card["rework"]["share"] >= cr.R1_REWORK_SHARE and card["rework"]["ticket_prior_runs"] > 0
    assert after(paths, engine, home, card) == 0
    assert "R1" not in {c.kind for c in cases(engine)}


@pytest.mark.parametrize("cost,hit", [(4.0, True), (3.99, False)])
def test_r1_twice_the_median_cost_of_passed_runs(paths, engine, home, cost, hit):
    for i in range(cr.R1_MIN_PASSED):  # five passed runs at $2: the median
        seed(paths, engine, record(ticket=str(200 + i), cost=2.0))
    card = seed(paths, engine, record(ticket="300", cost=cost))
    card["rework"]["share"] = 0.0
    assert after(paths, engine, home, card) == int(hit)


def test_r1_needs_a_median_and_a_passed_run(paths, engine, home):
    card = seed(paths, engine, record(cost=50.0))  # no median to compare with, no rework
    card["rework"]["share"] = 0.0
    assert after(paths, engine, home, card) == 0
    failed = seed(paths, engine, record(ticket="102", status="failed", error=RunError(reason="step_error", message="x")))
    failed["rework"]["share"] = 0.9
    after(paths, engine, home, failed)  # a failed run is R6's, not R1's
    assert "R1" not in {c.kind for c in cases(engine)}


@pytest.mark.parametrize("outcomes,hit", [(["not_confirmed", "not_confirmed"], True), (["not_confirmed", "fixed"], False)])
def test_r3_a_round_whose_findings_all_ended_not_confirmed(paths, engine, home, outcomes, hit):
    card = seed(paths, engine, record())
    for o in outcomes:
        finding(engine, "101", 1, "Spec review", o)
    after(paths, engine, home, card)
    assert [c.kind for c in cases(engine, "R3")] == (["R3"] if hit else [])


@pytest.mark.parametrize("rule,outcome,status", [("R4", "raised_again", "succeeded"), ("R5", "open_at_delivery", "succeeded")])
@pytest.mark.parametrize("count,hit", [(1, True), (0, False)])
def test_r4_r5_serious_findings_raised_again_or_open(paths, engine, home, rule, outcome, status, count, hit):
    card = seed(paths, engine, record(status=status))
    card["review"]["serious_findings"] = {"Code review": {"total": 1, outcome: count}}
    after(paths, engine, home, card)
    assert len(cases(engine, rule)) == int(hit)


def test_r5_is_for_a_delivered_run(paths, engine, home):
    card = seed(paths, engine, record(status="failed", error=RunError(reason="step_error", message="x")))
    card["review"]["serious_findings"] = {"Code review": {"total": 1, "open_at_delivery": 1}}
    after(paths, engine, home, card)
    assert cases(engine, "R5") == []


def test_r6_names_the_reason_the_first_cause_and_an_earlier_failure(paths, engine, home):
    err = RunError(reason="step_error", message="step 04 failed after 12 turns")
    bad = step(1, "coder", "Coder", status="failed")
    first = seed(paths, engine, record(ticket="110", status="failed", error=err, steps=[bad]))
    after(paths, engine, home, first)
    with Session(engine) as s:
        assert "the same failure text before: no" in json.loads(s.exec(select(ChallengeCaseRow)).one().evidence_json)[0]["fact"]
    again = record(ticket="111", status="failed", error=RunError(reason="step_error", message="step 07 failed after 30 turns"),
                   steps=[bad])
    again.created_at, again.finished_at = _at(40), _at(50)  # later than the first
    second = seed(paths, engine, again)
    after(paths, engine, home, second)
    facts = [json.loads(c.evidence_json)[0]["fact"] for c in cases(engine, "R6")]
    assert len(facts) == 2 and "failed with step_error; first cause: step 01-coder" in facts[1]
    assert "the same failure text before: yes" in facts[1]
    assert {c.subject for c in cases(engine, "R6")} == {"step_error"}


def test_r6_is_for_a_failed_run(paths, engine, home):
    after(paths, engine, home, seed(paths, engine, record()))
    assert cases(engine, "R6") == []


@pytest.mark.parametrize("seq,hit", [(3, True), (2, False)])
def test_r10_the_third_run_of_a_ticket(paths, engine, home, seq, hit):
    after(paths, engine, home, seed(paths, engine, record(seq=seq)))
    assert len(cases(engine, "R10")) == int(hit)


def test_r10_explore_runs_are_not_a_ticket(paths, engine, home):
    after(paths, engine, home, seed(paths, engine, record(ticket="explore", seq=3)))
    assert cases(engine, "R10") == []


@pytest.mark.parametrize("status,hit", [("cancelled", True), ("failed", False)])
def test_r12_a_cancelled_run_and_who_cancelled(paths, engine, home, status, hit):
    by = RunActor(kind="owner", actor="owner", action="cancel")
    rec = record(status=status, cancelled_by=by, error=RunError(reason="cancelled", message="stopped"))
    after(paths, engine, home, seed(paths, engine, rec))
    got = cases(engine, "R12")
    assert [c.subject for c in got] == (["owner:owner"] if hit else [])


def test_r12_with_nobody_recorded_says_unknown(paths, engine, home):
    rec = record(status="cancelled", error=RunError(reason="cancelled", message="stopped"))
    after(paths, engine, home, seed(paths, engine, rec))
    assert [c.subject for c in cases(engine, "R12")] == ["unknown"]


# ---- cards: joining, the card rule, no double cases ------------------------------------------------------------------


def test_a_second_case_joins_the_open_card_and_a_costly_one_makes_it(paths, engine, home):
    a = seed(paths, engine, record(ticket="120", cost=12.0))
    a["rework"]["share"] = 0.5
    after(paths, engine, home, a)  # $12: a card at once
    with Session(engine) as s:
        card = s.exec(select(ChallengeRow)).one()
    assert card.kind == "R1" and card.title.endswith("?") and card.ugly and card.cost_amount == 12.0
    b = seed(paths, engine, record(ticket="121", cost=1.0))
    b["rework"]["share"] = 0.5
    after(paths, engine, home, b)
    with Session(engine) as s:
        assert [c.challenge_id for c in s.exec(select(ChallengeCaseRow)).all()] == [card.id, card.id]
        assert "case_added" in {e.kind for e in s.exec(select(ChallengeEventRow)).all()}
        assert len(s.exec(select(ChallengeRow)).all()) == 1


def test_three_cases_in_30_days_make_a_card_and_a_note_before(paths, engine, home):
    for seq in (3, 4):
        after(paths, engine, home, seed(paths, engine, record(seq=seq)))
    with Session(engine) as s:
        assert [c for c in s.exec(select(ChallengeRow)).all() if c.kind == "R10"] == []  # two notes
    after(paths, engine, home, seed(paths, engine, record(seq=5)))
    with Session(engine) as s:
        assert [c.kind for c in s.exec(select(ChallengeRow)).all() if c.kind == "R10"] == ["R10"]


def test_the_same_run_twice_adds_no_second_case(paths, engine, home):
    card = seed(paths, engine, record(seq=3))
    first = after(paths, engine, home, card)
    assert first >= 1 and after(paths, engine, home, card) == 0
    assert len(cases(engine, "R10")) == 1


# ---- the weekly rules --------------------------------------------------------------------------------------------------


def _limit_runs(paths, engine, n: int) -> None:
    for i in range(n):
        rec = record(ticket=str(400 + i), status="failed", error=RunError(reason="limit:agent_timeout", message="slow"))
        seed(paths, engine, rec)


@pytest.mark.parametrize("n,hit", [(cr.LIMIT_MIN_HITS, True), (cr.LIMIT_MIN_HITS - 1, False)])
def test_r7_and_s8_a_limit_hit_often(paths, engine, home, n, hit):
    _limit_runs(paths, engine, n)
    cr.weekly(paths, engine, CLOCK, home)
    got = {(c.kind, c.target, c.subject) for c in cases(engine)}
    want = {("R7", "run", "limit:agent_timeout"), ("S8", "setup", "limit:agent_timeout")}
    assert got == (want if hit else set())


def _checked_runs(paths, engine, n: int, *, failing: int = 0, category=None) -> None:
    for i in range(n):
        status = "failed" if i < failing else "succeeded"
        steps = [step(1, "coder", "Coder"), step(2, None, "Tests", check_path="checks/tests.sh", status=status,
                                                  failure_category=category if status == "failed" else None),
                 step(3, "reviewer", "Code review", verdict="approve")]
        seed(paths, engine, record(ticket=str(500 + i), steps=steps))


@pytest.mark.parametrize("n,hit", [(cr.R11_MIN_RUNS, True), (cr.R11_MIN_RUNS - 1, False)])
def test_r11_a_check_that_never_fails(paths, engine, home, n, hit):
    _checked_runs(paths, engine, n)
    cr.weekly(paths, engine, CLOCK, home)
    assert [c.subject for c in cases(engine, "R11")] == (["checks/tests.sh"] if hit else [])


@pytest.mark.parametrize("fails,hit", [(cr.R11_MIN_NOISE_FAILS, True), (cr.R11_MIN_NOISE_FAILS - 1, False)])
def test_r11_a_check_that_fails_for_the_environment(paths, engine, home, fails, hit):
    _checked_runs(paths, engine, 6, failing=fails, category="environment")
    cr.weekly(paths, engine, CLOCK, home)
    assert len(cases(engine, "R11")) == int(hit)


def test_r11_a_failure_in_the_code_is_not_noise(paths, engine, home):
    _checked_runs(paths, engine, 6, failing=4, category="code")
    cr.weekly(paths, engine, CLOCK, home)
    assert cases(engine, "R11") == []


@pytest.mark.parametrize("n,hit", [(cr.S1_MIN_RUNS, True), (cr.S1_MIN_RUNS - 1, False)])
def test_s1_a_reviewer_that_never_blocks(paths, engine, home, n, hit):
    _checked_runs(paths, engine, n)
    cr.weekly(paths, engine, CLOCK, home)
    assert [(c.target, c.subject) for c in cases(engine, "S1")] == ([("setup", "Code review")] if hit else [])


def test_s1_a_reviewer_that_blocked_once_is_fine(paths, engine, home):
    _checked_runs(paths, engine, cr.S1_MIN_RUNS)
    finding(engine, "500", 1, "Code review", "fixed", severity="blocking")
    cr.weekly(paths, engine, CLOCK, home)
    assert cases(engine, "S1") == []


@pytest.mark.parametrize("serious,unconfirmed,hit", [
    (10, 3, True), (10, 2, False), (9, 9, False),  # 30% / 20% / one finding short
])
def test_s2_a_reviewer_whose_findings_are_not_confirmed(paths, engine, home, serious, unconfirmed, hit):
    seed(paths, engine, record(steps=[step(1, "coder", "Coder"), step(2, "reviewer", "Spec review", cost_usd=3.0)]))
    finding(engine, "101", 1, "Spec review", "not_confirmed", n=unconfirmed)
    finding(engine, "101", 1, "Spec review", "fixed", n=serious - unconfirmed, file="a.py")
    cr.weekly(paths, engine, CLOCK, home)
    got = cases(engine, "S2")
    assert len(got) == int(hit)
    if hit:
        fact = json.loads(got[0].evidence_json)[0]["fact"]
        assert "30% not confirmed" in fact and "$0.43 per kept finding" in fact and "10 no other reviewer raised" in fact
        assert cr.UGLY["S2"] == "Not confirmed may also mean the Coder argued its way out."


def _suggestions(engine, kind: str, worked: int, failed: int) -> None:
    with Session(engine) as s:
        for outcome, n in (("worked", worked), ("failed", failed)):
            for _ in range(n):
                s.add(SuggestionRow(at=_at(10), kind=kind, outcome=outcome))
        s.commit()


@pytest.mark.parametrize("worked,failed,hit", [(5, 5, True), (6, 4, False), (0, 9, False)])
def test_s9_the_managers_actions_worked_against_failed(paths, engine, home, worked, failed, hit):
    seed(paths, engine, record())  # a run to cite
    _suggestions(engine, "retry", worked, failed)
    cr.weekly(paths, engine, CLOCK, home)
    assert [(c.target, c.subject) for c in cases(engine, "S9")] == ([("setup", "retry")] if hit else [])


def test_weekly_runs_once_per_iso_week_with_a_fake_clock(paths, engine, home):
    _limit_runs(paths, engine, cr.LIMIT_MIN_HITS)
    assert cr.weekly(paths, engine, CLOCK, home) == 2
    with Session(engine) as s:
        assert json.loads(s.get(SettingRow, cr.WEEK_KEY).value_json) == "2026-W51"
    assert cr.weekly(paths, engine, CLOCK + timedelta(hours=5), home) == 0  # the same Sunday, the same week
    assert len(cases(engine)) == 2
    assert cr.weekly(paths, engine, datetime(2026, 12, 28, 9, 0, tzinfo=timezone.utc), home) == 2  # the next ISO week
    assert {c.run_ref for c in cases(engine)} == {"week:2026-W51", "week:2026-W53"}
    with Session(engine) as s:
        assert json.loads(s.get(SettingRow, cr.WEEK_KEY).value_json) == "2026-W53"


# ---- the toggle and no model -------------------------------------------------------------------------------------------


def test_toggle_off_nothing_runs(paths, engine, home):
    _limit_runs(paths, engine, cr.LIMIT_MIN_HITS)
    card = seed(paths, engine, record(seq=3))
    features.set_feature(home, TOGGLE, "off")
    assert after(paths, engine, home, card) == 0
    assert cr.weekly(paths, engine, CLOCK, home) == 0
    assert cases(engine) == []
    with Session(engine) as s:
        assert s.get(SettingRow, cr.WEEK_KEY) is None


def test_the_module_calls_no_model():
    tree = ast.parse(Path(cr.__file__).read_text(encoding="utf-8"))
    imported = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    imported |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not [m for m in imported if "agent" in m or "claude" in m or "anthropic" in m]


def _done(h: Harness, key=("101", 1)) -> None:
    async def go():
        h.rt._run_done(key)  # noqa: SLF001
        await asyncio.gather(*list(h.rt._background))  # noqa: SLF001 - the side job the run end spawned

    asyncio.run(go())


def test_the_engine_runs_the_rules_after_a_scorecard_and_records_no_request(tmp_path):
    h = Harness(tmp_path)
    rec = record(seq=3)
    rec.finished_at = datetime.now(timezone.utc).isoformat()
    save_record(h.paths, rec)
    RunIndex(h.paths.project, h.engine).upsert(rec)
    _done(h, ("101", 3))  # toggle off (the default): nothing is built, nothing is opened
    assert cases(h.engine) == []
    features.set_feature(h.project.home, TOGGLE, "on")
    _done(h, ("101", 3))
    assert "R10" in {c.kind for c in cases(h.engine)}
    with Session(h.engine) as s:
        assert s.exec(select(ScorecardRow)).one().seq == 3
        assert s.get(SettingRow, cr.WEEK_KEY) is not None
    assert h.agents.prompts_seen == []


def _drafts(monkeypatch) -> list:
    got: list = []
    real = cr.challenges.open_challenge

    def spy(engine, paths, draft, *a, **kw):
        got.append(draft)
        return real(engine, paths, draft, *a, **kw)

    monkeypatch.setattr(cr.challenges, "open_challenge", spy)
    return got


def test_s9_counts_only_the_managers_rows(paths, engine, home):
    seed(paths, engine, record())
    with Session(engine) as s:
        for _ in range(10):
            s.add(SuggestionRow(at=_at(10), kind="R1", outcome="failed", role="challenger"))
        s.commit()
    cr.weekly(paths, engine, CLOCK, home)
    assert cases(engine, "S9") == []


def test_r11_and_s9_cards_show_the_number_of_runs_and_actions(paths, engine, home, monkeypatch):
    got = _drafts(monkeypatch)
    _checked_runs(paths, engine, cr.R11_MIN_RUNS)
    _suggestions(engine, "retry", 4, 6)
    cr.weekly(paths, engine, CLOCK, home)
    by = {d.kind: d for d in got}
    assert (by["R11"].cost_usd, by["R11"].cost_amount) == (0.0, cr.R11_MIN_RUNS)
    assert (by["S9"].cost_usd, by["S9"].cost_amount) == (0.0, 10)


def test_s1_says_what_to_change_with_its_numbers(paths, engine, home):
    _checked_runs(paths, engine, cr.S1_MIN_RUNS)
    cr.weekly(paths, engine, CLOCK, home)
    with Session(engine) as s:
        card = s.exec(select(ChallengeRow).where(ChallengeRow.kind == "S1")).one()
    assert "Code review" in card.proposal_text and f"{cr.S1_MIN_RUNS} runs" in card.proposal_text
    assert "`paths`" in card.proposal_text and card.trade.strip()


def test_no_setting_change_of_a_rule_is_drafted_without_a_text(paths, engine, home, monkeypatch):
    """The weekly pass over a window that fires S1, S2, S8 and S9: every draft that proposes a setting change has a text
    and a trade (a later rule that forgets one fails here)."""
    got = _drafts(monkeypatch)
    _limit_runs(paths, engine, cr.LIMIT_MIN_HITS)
    _checked_runs(paths, engine, cr.S1_MIN_RUNS)
    seed(paths, engine, record(ticket="900", steps=[step(1, "coder", "Coder"), step(2, "reviewer", "Spec review", cost_usd=3.0)]))
    finding(engine, "900", 1, "Spec review", "not_confirmed", n=3)
    finding(engine, "900", 1, "Spec review", "fixed", n=7, file="a.py")
    with Session(engine) as s:
        for outcome in ("worked",) * 5 + ("failed",) * 5:
            s.add(SuggestionRow(at=_at(10), kind="retry", outcome=outcome, role="manager"))
        s.commit()
    cr.weekly(paths, engine, CLOCK, home)
    changes = [d for d in got if d.proposal_kind == "setting_change"]
    assert {d.kind for d in changes} >= {"S1", "S2", "S8", "S9"}
    for d in changes:
        assert d.proposal_text.strip() and d.trade.strip(), d.kind


def test_a_pass_that_opens_nothing_still_gives_back_the_place_of_a_queued_note(paths, engine, home):
    from mifal.db import BrainRecheck

    note = "repos/acme/app/gotchas/n1"
    with Session(engine) as s:
        s.add(ChallengeRow(
            target="brain", kind="B1", subject="n1", pattern_key="B1:n1", title="Why?", state="your_call", source="rule",
            proposal_kind="own_action", action="queue_rewrite", action_note=note, created_at=_at(0), updated_at=_at(0),
        ))
        s.add(BrainRecheck(note_id=note))
        s.commit()
    cr.weekly(paths, engine, CLOCK, home)  # no run, no draft
    with Session(engine) as s:
        assert s.exec(select(ChallengeRow)).one().state == "new"


def test_a_run_like_1356_fixed_in_other_files_opens_no_r5_case(paths, engine, home):
    from mifal.runtime.paths import DIFF_PATCH, VERDICT_JSON

    steps = [step(1, "reviewer", "Code review"), step(2, "coder", "Coder"), step(3, "reviewer", "Code review")]
    rec = record(ticket="1356", steps=steps)
    for sid, body in (("01-code-review", [{"severity": "should_fix", "summary": "Cap is not applied", "file": "a.py"},
                                          {"severity": "should_fix", "summary": "Docs are stale", "file": "x.md"}]),
                      ("03-code-review", [])):
        d = paths.step_dir("1356", 1, sid)
        d.mkdir(parents=True, exist_ok=True)
        (d / VERDICT_JSON).write_text(json.dumps({"verdict": "approve", "summary": "s", "findings": body}))
    d = paths.step_dir("1356", 1, "02-coder")
    d.mkdir(parents=True, exist_ok=True)
    (d / DIFF_PATCH).write_text("diff --git a/other.py b/other.py\n")
    card = seed(paths, engine, rec)
    assert card["review"]["serious_findings"]["Code review"]["fixed"] == 2
    after(paths, engine, home, card)
    assert cases(engine, "R5") == []
