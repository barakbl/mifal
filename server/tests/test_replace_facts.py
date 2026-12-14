"""The pure facts and recommendation of the `replaces_pr` 409 (#468)."""

from __future__ import annotations

from types import SimpleNamespace as NS

from mifal.runtime import replace_facts
from mifal.schemas import RunError, RunRecord, StepRecord

PR = NS(number=7, url="https://x/pull/7", head_sha="abc1234567")


def step(id_, role=None, node_type="agent", kind=None, status="succeeded"):
    return StepRecord(
        id=id_, index=1, node_id=id_, node_type=node_type, node_name=id_, role=role, check_kind=kind, status=status,
    )


def record(steps, failed=None, verified="abc1234567"):
    return RunRecord(
        ticket="1", seq=4, kind="issue", status="failed", created_at="t", steps=steps, verified_sha=verified,
        error=RunError(reason="step_error", message="m", step=failed) if failed else None,
    )


def test_a_ci_failure_after_green_checks_recommends_continue():
    rec = record(
        [step("planner", "planner"), step("coder", "coder"), step("tc", node_type="check", kind="typecheck"),
         step("t", node_type="check", kind="test"), step("ci", node_type="check", kind="ci", status="failed")],
        failed="ci",
    )
    out = replace_facts.build(rec, PR, [NS(state="pending")], {"duration_ms": 5})
    assert out["recommend"] == "continue" and out["recommend_why"]
    assert out["typecheck"] is True and out["tests"] is True and out["ci"] == "pending"
    assert out["run"] == {"seq": 4, "status": "failed", "failed_step": "ci", "reason": "step_error"}
    assert out["head_sha"] == "abc1234567" and out["estimate"] == {"duration_ms": 5}


def test_a_planner_or_coder_failure_recommends_start_over():
    for role in ("planner", "coder"):
        out = replace_facts.build(record([step("s", role, status="failed")], failed="s"), PR, None, None)
        assert out["recommend"] == "start_over"


def test_a_check_judged_by_its_last_step():
    def at(i, status):
        s = step(f"t{i}", node_type="check", kind="test", status=status)
        s.index = i
        return s

    assert replace_facts._check_passed(record([at(1, "failed"), at(2, "succeeded")]), "test") is True
    assert replace_facts._check_passed(record([at(1, "succeeded"), at(2, "failed")]), "test") is False
    assert replace_facts._check_passed(record([at(2, "succeeded"), at(1, "failed")]), "test") is True  # by index
    assert replace_facts._check_passed(record([]), "test") is None


def test_red_tests_recommend_start_over():
    rec = record([step("coder", "coder"), step("t", node_type="check", kind="test", status="failed")], failed="t")
    out = replace_facts.build(rec, PR, None, None)
    assert out["tests"] is False and out["recommend"] == "start_over"


def test_missing_facts_are_left_out():
    out = replace_facts.build(None, NS(number=7, url="", head_sha=""), None, None)
    assert out == {"pr": 7}
    stale = replace_facts.build(record([step("t", node_type="check", kind="test")], verified="old"), PR, [], None)
    assert "tests" not in stale and "ci" not in stale and "estimate" not in stale


def test_ci_state_orders_failure_over_pending_over_success():
    assert replace_facts.ci_state([NS(state="success"), NS(state="pending")]) == "pending"
    assert replace_facts.ci_state([NS(state="success"), NS(state="failure"), NS(state="pending")]) == "failure"
    assert replace_facts.ci_state([]) is None
