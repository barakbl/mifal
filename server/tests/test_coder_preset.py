"""Issue #1066: the model and effort a send-back to the Coder is preset with, decided by code from why the run is stuck."""

from __future__ import annotations

from types import SimpleNamespace

from api_helpers import R, ctx_of, step
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import seed

from mifal.db import ManagerProblemRow
from mifal.runtime import coder_preset as cp
from mifal.runtime.manager import store
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.runindex import save_record
from mifal.schemas import CoderTip, Finding, ModelEffort, RunRecord, StepReview

SONNET = ModelEffort(model="sonnet", effort="medium")
OPUS_HIGH = ModelEffort(model="opus", effort="high")


def finding(summary: str = "The retry loop never stops", file: str | None = "src/a.py", line: int | None = 10,
            severity: str = "blocking") -> Finding:
    return Finding(severity=severity, summary=summary, file=file, line=line)  # type: ignore[arg-type]


def record(tip: str | None = None) -> RunRecord:
    return RunRecord(
        ticket="1", seq=1, kind="issue", status="waiting", created_at="2026-01-01T00:00:00+00:00",
        coder_tip=CoderTip(model=tip, effort="high", why="a hard change") if tip else None,  # type: ignore[arg-type]
    )


# ---- the rules -----------------------------------------------------------------------------------------------


def test_cause_skill_presets_opus_high():
    preset, why = cp.decide(record(), "skill", SONNET, [])
    assert preset == OPUS_HIGH and "lacked the skill" in why


def test_the_same_blocking_finding_after_two_coder_rounds_presets_opus_high():
    f = finding()
    preset, why = cp.decide(record(), None, SONNET, [[[f], [f], [f]]])
    assert preset == OPUS_HIGH and "survived two Coder rounds" in why and "src/a.py:10" in why


def test_the_same_requirement_id_counts_as_the_same_finding_when_the_lines_moved():
    rounds = [[[finding("R2 is not met: nothing logs it", line=5)], [finding("Requirement R2 still unmet", file="b.py", line=90)],
               [finding("R2 not met", file="c.py", line=1)]]]
    assert cp.decide(record(), None, SONNET, rounds)[0] == OPUS_HIGH


def test_a_finding_that_survived_only_one_round_or_is_not_blocking_keeps_the_model():
    f = finding()
    assert cp.decide(record(), None, SONNET, [[[f], [f]]])[0] == SONNET
    s = finding(severity="should_fix")
    assert cp.decide(record(), None, SONNET, [[[s], [s], [s]]])[0] == SONNET
    other = [[finding("A")], [finding("B", file="x.py", line=300)], [finding("C", file="y.py", line=7)]]
    assert cp.decide(record(), None, SONNET, [other])[0] == SONNET


def test_the_planners_opus_tip_presets_opus_high():
    preset, why = cp.decide(record("opus"), None, SONNET, [])
    assert preset == OPUS_HIGH and why == "the Planner advised opus, high"
    assert cp.decide(record("sonnet"), None, SONNET, [])[0] == SONNET


def test_missing_input_and_an_ask_that_cannot_be_done_keep_the_current_model_even_with_an_opus_tip():
    f = finding()
    for cause, words in (("missing_input", "missing input: a stronger model would not help"), ("not_doable_in_run", "not doable")):
        preset, why = cp.decide(record("opus"), cause, SONNET, [[[f], [f], [f]]])
        assert preset == SONNET and words in why


def test_nothing_to_go_on_keeps_the_current_model():
    preset, why = cp.decide(record(), "other", SONNET, [])
    assert preset == SONNET and "no reason" in why
    assert cp.decide(None, None, SONNET, [])[0] == SONNET


def test_stronger_means_a_stronger_family_not_a_higher_effort():
    assert cp.stronger(OPUS_HIGH, SONNET)
    assert not cp.stronger(ModelEffort(model="opus", effort="max"), ModelEffort(model="opus", effort="low"))
    assert not cp.stronger(SONNET, OPUS_HIGH)


# ---- the route -----------------------------------------------------------------------------------------------


def park(live, number: int, tip: str | None = None) -> None:
    """A waiting "not done" review on the ticket, as the gate leaves it."""
    seed(live, number, "low")
    ctx = ctx_of(live)
    st = step(1, "n1", "Not done?", "review", status="waiting", review=StepReview(kind="not_done"))
    rec = record(tip).model_copy(update={"ticket": str(number), "steps": [st], "waiting_step": st.id})
    save_record(RuntimePaths(ctx.project), rec)
    ctx.runtime.index.upsert(rec)


def decide_cause(live, number: int, cause: str) -> None:
    ctx = ctx_of(live)
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    eid = store.add_event(ctx.engine, "decision", "d", at=now, problem_key=f"k{number}", ticket=number, data={"cause": cause})
    store.upsert_problem(ctx.engine, SimpleNamespace(key=f"k{number}", kind="run_failed", ticket=number, summary="x", link="", detail={}), now)
    store.set_state(ctx.engine, f"k{number}", "waiting_owner", last_decision_id=eid)


def test_the_route_returns_the_preset_why_current_and_the_estimate(live):
    park(live, 701, tip="opus")
    body = live.get(f"{R}/issues/701/review/coder-model").json()
    assert body["preset"] == {"model": "opus", "effort": "high"} and body["why"] == "the Planner advised opus, high"
    assert body["current"]["model"] == "sonnet"
    same = live.get(f"{R}/issues/701/model/estimate", params={"model": "opus", "effort": "high"}).json()
    assert body["estimate"] == same  # the same numbers as the estimate route gives for the same pair


def test_the_route_reads_the_cause_of_the_latest_decision(live):
    park(live, 702, tip="opus")
    decide_cause(live, 702, "missing_input")
    body = live.get(f"{R}/issues/702/review/coder-model").json()
    assert body["preset"] == body["current"] and "missing input" in body["why"]
    park(live, 703)
    decide_cause(live, 703, "skill")
    assert live.get(f"{R}/issues/703/review/coder-model").json()["preset"] == {"model": "opus", "effort": "high"}


def test_the_current_pair_is_the_tickets_override(live):
    park(live, 704)
    assert live.put(f"{R}/issues/704/model", json={"model": "opus", "effort": "low"}).status_code == 200
    body = live.get(f"{R}/issues/704/review/coder-model").json()
    assert body["current"] == {"model": "opus", "effort": "low"} and body["preset"] == body["current"]


def test_the_route_refuses_an_unknown_issue_and_a_ticket_that_waits_for_nothing(live):
    assert live.get(f"{R}/issues/9999/review/coder-model").status_code == 404
    seed(live, 705, "low")
    r = live.get(f"{R}/issues/705/review/coder-model")
    assert r.status_code == 409 and r.json()["reason"] == "not_waiting"
