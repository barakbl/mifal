"""Issue #622: at autonomy 3 a high-risk decision holds the merge (not the run) until the owner approves."""

from __future__ import annotations

import json

from api_helpers import R, ctx_of
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import (  # noqa: F401  (fixtures)
    fake, merge, merge_on, merge_started, outcome_of, seed, state_of,
)

from mifal import autonomy
from mifal.runtime.paths import PLANNER_JSON, RuntimePaths
from mifal.schemas import Decision, PlannerOutput, PrRef, Risk, RunRecord, StepFiles, StepRecord


def decision(i: str, risk: str) -> Decision:
    return Decision(id=i, title=f"Decision {i}", choice="A", alternatives=["B"], risk=risk)  # type: ignore[arg-type]


def seed_decisions(live, number: int, risks: list[str], level: str = "low") -> int:
    """A finished run whose Planner listed one decision per entry of `risks`; returns the PR number."""
    pr = seed(live, number, level)
    paths = RuntimePaths(ctx_of(live).project)
    step = StepRecord(
        id="02-planner", index=2, node_id="planner", node_type="agent", node_name="Planner", role="planner",
        status="succeeded", outcome="done", files=StepFiles(planner=PLANNER_JSON),
    )
    pr_ref = PrRef(number=pr, url=f"https://example.test/pull/{pr}", state="open")
    run = RunRecord(
        ticket=str(number), seq=1, kind="issue", status="succeeded", created_at="t", steps=[step], pr=pr_ref,
        workflow_id="default", branch=f"mifal/issue-{number}",
    )
    paths.run_json(str(number), 1).parent.mkdir(parents=True, exist_ok=True)
    paths.run_json(str(number), 1).write_text(run.model_dump_json(), encoding="utf-8")
    out = PlannerOutput(risk=Risk(level="low", note=""), decisions=[decision(f"d{n}", r) for n, r in enumerate(risks, 1)])
    d = paths.step_dir(str(number), 1, step.id)
    d.mkdir(parents=True, exist_ok=True)
    (d / PLANNER_JSON).write_text(out.model_dump_json(), encoding="utf-8")
    return pr


def test_a_high_risk_decision_holds_the_merge_with_its_count(live, merge_on):
    pr = seed_decisions(live, 400, ["high", "high", "low"])
    o = outcome_of(live, 400)
    assert o["outcome"] == "needs_review"
    assert o["detail"] == "Waiting for your approval of 2 high-risk decisions"
    assert state_of(live, pr) == "open"
    hold = live.get(f"{R}/runs/400/1/decisions-hold").json()
    assert hold == {"pending": 2, "unreadable": False, "approved": False, "ids": ["d1", "d2"]}


def test_the_hold_text_starts_with_the_prefix_the_board_shows(live):
    for count in (1, 2):
        assert autonomy.hold_detail(count).startswith("Waiting for your approval")  # web/src/features/autonomy/lib.ts HOLD_PREFIX


def test_the_board_card_says_the_merge_is_held(live, merge_on):
    from test_merge_manager import board_card

    seed_decisions(live, 403, ["high"])
    outcome_of(live, 403)
    card = board_card(live, 403)
    assert card["merge_held"] is True and card["merge_detail"] == "Waiting for your approval of 1 high-risk decision"


def test_a_hold_keeps_its_own_text_over_a_stored_reason(live, merge_on):
    from test_merge_manager import board_card

    from mifal import merge_store
    from mifal.schemas import MergeOutcome

    pr = seed_decisions(live, 404, ["high"])
    outcome_of(live, 404)
    merge_store.remember_outcomes(
        ctx_of(live).engine, [MergeOutcome(number=404, pr=pr, outcome="needs_review", detail="review before merging")]
    )
    assert board_card(live, 404)["merge_detail"] == "Waiting for your approval of 1 high-risk decision"


def test_one_decision_is_singular(live, merge_on):
    seed_decisions(live, 401, ["high"])
    assert outcome_of(live, 401)["detail"] == "Waiting for your approval of 1 high-risk decision"


def test_approving_releases_the_merge(live, merge_on):
    pr = seed_decisions(live, 402, ["high", "high"])
    assert merge_started(live, 402) == {402: "needs_review"}
    r = live.post(f"{R}/runs/402/1/approve-decisions")
    assert r.status_code == 200 and r.json() == {"pending": 0, "unreadable": False, "approved": True, "ids": ["d1", "d2"]}
    assert merge(live, 402) == {402: "merged"}
    assert state_of(live, pr) == "merged"


def test_no_high_risk_decision_no_hold(live, merge_on):
    pr = seed_decisions(live, 403, ["low", "medium"])
    assert merge(live, 403) == {403: "merged"} and state_of(live, pr) == "merged"


def test_levels_two_and_one_do_not_hold(live, merge_on):
    pr = seed_decisions(live, 404, ["high"])
    assert live.put(f"{R}/issues/404/autonomy", json={"level": 2}).status_code == 200
    assert merge(live, 404) == {404: "merged"} and state_of(live, pr) == "merged"
    pr = seed_decisions(live, 405, ["high"])
    assert live.put(f"{R}/issues/405/autonomy", json={"level": 1}).status_code == 200
    assert merge(live, 405) == {405: "merged"} and state_of(live, pr) == "merged"


def test_the_board_default_decides_when_the_ticket_has_no_level(live, merge_on):
    pr = seed_decisions(live, 406, ["high"])
    assert live.put(f"{R}/workflows/default/autonomy", json={"level": 2}).status_code == 200
    assert merge(live, 406) == {406: "merged"} and state_of(live, pr) == "merged"


def test_a_new_run_needs_its_own_approval(live):
    engine = ctx_of(live).engine
    autonomy.approve(engine, 407, 1)
    assert autonomy.is_approved(engine, 407, 1) and not autonomy.is_approved(engine, 407, 2)


def test_a_changed_decision_sends_a_feedback_run_with_the_new_choice(live, merge_on):
    seed_decisions(live, 408, ["high"])
    r = live.post(f"{R}/runs/408/1/decisions/d1/change", json={"choice": "B", "note": "Clients cannot do A"})
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["kind"] == "feedback" and run["seq"] == 2
    record = json.loads(RuntimePaths(ctx_of(live).project).run_json("408", 2).read_text(encoding="utf-8"))
    note = record["feedback"]["note"]
    assert "`d1`" in note and '"A"' in note and '"B"' in note and "Clients cannot do A" in note
    assert live.post(f"{R}/runs/408/1/decisions/nope/change", json={"choice": "B"}).status_code == 404
    assert not autonomy.is_approved(ctx_of(live).engine, 408, 2)


def test_an_unreadable_plan_holds_the_merge(live, merge_on):
    pr = seed_decisions(live, 409, ["high"])
    path = RuntimePaths(ctx_of(live).project).step_dir("409", 1, "02-planner") / PLANNER_JSON
    path.write_text("{not json", encoding="utf-8")
    o = outcome_of(live, 409)
    assert o["outcome"] == "needs_review" and "could not read" in o["detail"]
    assert state_of(live, pr) == "open"
    assert live.post(f"{R}/runs/409/1/approve-decisions").status_code == 200
    assert merge(live, 409) == {409: "merged"}


def test_a_long_option_list_is_not_rejected_by_the_model():
    from mifal.schemas import PlannerQuestion

    q = PlannerQuestion.model_validate({"id": "q1", "question": "?", "options": [{"id": str(i), "label": str(i)} for i in range(6)]})
    assert len(q.options) == 6  # roles._clean_questions trims to 4
