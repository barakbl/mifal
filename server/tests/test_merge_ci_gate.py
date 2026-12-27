"""A merge needs finished checks on the exact head (#298, docs/merge-stage.md): "clean" with no check yet is a wait."""

from __future__ import annotations

from api_helpers import ctx_of
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import (  # noqa: F401  (merge_on, waits: fixtures)
    eventually,
    fake,
    merge,
    merge_on,
    merge_started,
    seed,
    sha_of,
    stage_of,
    state_of,
    wait_for_stages,
    waits,
)

from mifal import merge_manager
from mifal.runtime.ports import GhCheck
from mifal.schemas import MergeRules


def seed_ci(live, number: int):
    """A clean PR in a repo that has CI: main's head has a passing `test` check. Returns (pr, head sha)."""
    pr = seed(live, number, "low")
    fake(live).set_checks(fake(live).get_ref_sha("main"), [GhCheck(name="test", state="success")])
    return pr, sha_of(live, pr)


def last_detail(live, number: int) -> str:
    steps = stage_of(live, number).get("steps") or [{}]
    return steps[-1].get("detail", "")


def test_a_clean_pr_with_no_checks_yet_waits_for_ci_and_merges_after_they_pass(live, waits):
    pr, sha = seed_ci(live, 300)
    merge_started(live, 300)
    assert eventually(lambda: "Waiting for CI to start" in last_detail(live, 300), seen=lambda: stage_of(live, 300))
    assert state_of(live, pr) == "open"
    fake(live).set_checks(sha, [GhCheck(name="test", state="success")])
    assert eventually(lambda: state_of(live, pr) == "merged", seen=lambda: stage_of(live, 300))
    wait_for_stages(live)
    checks_step = next(s for s in stage_of(live, 300)["steps"] if s["name"] == "Checks")
    assert checks_step["detail"] == f"Checks passed: test on {sha[:7]}."


def test_a_clean_pr_waits_for_the_required_check_when_only_another_one_has_finished(live, waits):
    pr, sha = seed_ci(live, 301)
    fake(live).set_checks(sha, [GhCheck(name="lint", state="success")])
    merge_started(live, 301)
    assert eventually(lambda: "required checks" in last_detail(live, 301), seen=lambda: stage_of(live, 301))
    assert state_of(live, pr) == "open"
    fake(live).set_checks(sha, [GhCheck(name="lint", state="success"), GhCheck(name="test", state="success")])
    assert eventually(lambda: state_of(live, pr) == "merged", seen=lambda: stage_of(live, 301))


def test_a_clean_pr_with_a_running_check_waits(live, waits):
    pr, sha = seed_ci(live, 302)
    fake(live).set_checks(sha, [GhCheck(name="test", state="pending")])
    merge_started(live, 302)
    assert eventually(lambda: "test" in last_detail(live, 302) and "Waiting" in last_detail(live, 302),
                      seen=lambda: stage_of(live, 302))
    assert state_of(live, pr) == "open"
    fake(live).set_check_state(sha, "test", "success")
    assert eventually(lambda: state_of(live, pr) == "merged", seen=lambda: stage_of(live, 302))


def test_a_head_without_checks_is_not_started_when_an_earlier_head_had_them(live):
    host = fake(live)
    pr = seed(live, 303, "low")  # main has no checks: the earlier head is the only evidence of CI
    old, new = "a" * 40, sha_of(live, pr)
    host.set_checks(old, [GhCheck(name="test", state="failure")])  # the cancelled run of the old head
    engine = ctx_of(live).engine
    kind, detail, _ = merge_manager._ci_gate(host, engine, MergeRules(), new, [old])
    assert kind == "pending" and "Waiting for CI to start" in detail
    host.set_checks(new, [GhCheck(name="test", state="success")])
    assert merge_manager._ci_gate(host, engine, MergeRules(), new, [old]) == ("merged", "", f"test on {new[:7]}")


def test_a_check_that_fails_is_a_checks_outcome(live):
    host = fake(live)
    _, sha = seed_ci(live, 304)
    host.set_checks(sha, [GhCheck(name="test", state="failure")])
    kind, detail, _ = merge_manager._ci_gate(host, ctx_of(live).engine, MergeRules(), sha)
    assert kind == "checks" and "CI failed: test" in detail


def test_a_repo_that_never_had_a_check_merges_without_waiting(live):
    pr = seed(live, 305, "low")
    assert merge_manager._ci_gate(fake(live), ctx_of(live).engine, MergeRules(), sha_of(live, pr), []) is None
    assert merge(live, 305) == {305: "merged"}
    wait_for_stages(live)
    detail = next(s["detail"] for s in stage_of(live, 305)["steps"] if s["name"] == "Checks")
    assert "passed" not in detail.lower() and "No CI" in detail


def test_a_required_check_the_base_never_ran_is_not_demanded(live):
    host = fake(live)
    pr = seed(live, 306, "low")
    host.set_checks(host.get_ref_sha("main"), [GhCheck(name="build", state="success")])
    sha = sha_of(live, pr)
    host.set_checks(sha, [GhCheck(name="build", state="success")])
    assert merge_manager._ci_gate(host, ctx_of(live).engine, MergeRules(), sha)[0] == "merged"


def test_the_stage_ends_at_the_idle_limit_when_no_check_ever_starts(live, waits, monkeypatch):
    monkeypatch.setattr(merge_manager, "_CHECKS_IDLE_S", 0.3)
    pr, _ = seed_ci(live, 307)
    merge_started(live, 307)
    wait_for_stages(live)
    assert state_of(live, pr) == "open"
    assert "No CI check started on" in stage_of(live, 307)["detail"]


def test_the_idle_limit_names_the_required_check_that_never_started(live, waits, monkeypatch):
    monkeypatch.setattr(merge_manager, "_CHECKS_IDLE_S", 0.3)
    pr, sha = seed_ci(live, 308)
    fake(live).set_checks(sha, [GhCheck(name="build", state="success")])  # another check ran; the required `test` did not
    merge_started(live, 308)
    wait_for_stages(live)
    assert state_of(live, pr) == "open"
    assert f"No check named test started on {sha[:7]}" in stage_of(live, 308)["detail"]


def test_required_checks_default_and_round_trip(live):
    assert MergeRules().required_checks == ["test"]
    assert MergeRules(required_checks=[" test ", "test", "lint", ""]).required_checks == ["test", "lint"]
    merge_manager.set_rules(ctx_of(live).engine, "default", MergeRules(required_checks=["lint"]))
    assert merge_manager.get_rules(ctx_of(live).engine, "default").required_checks == ["lint"]


def test_an_excused_red_check_passes_the_gate_but_a_pending_or_other_red_one_does_not(live):
    """#1527: a check red only on other tickets' contract tests is waived by name; anything else still counts."""
    host = fake(live)
    _, sha = seed_ci(live, 307)
    engine = ctx_of(live).engine
    excused = frozenset({"server (1)", "test"})
    host.set_checks(sha, [GhCheck(name="server (1)", state="failure"), GhCheck(name="test", state="failure")])
    kind, _, accepted = merge_manager._ci_gate(host, engine, MergeRules(), sha, (), excused)
    assert kind == "merged" and "other tickets" in accepted
    host.set_checks(sha, [GhCheck(name="server (1)", state="failure"), GhCheck(name="web (1)", state="pending")])
    assert merge_manager._ci_gate(host, engine, MergeRules(), sha, (), excused)[0] == "pending"
    host.set_checks(sha, [GhCheck(name="server (1)", state="failure"), GhCheck(name="lint", state="failure")])
    kind, detail, _ = merge_manager._ci_gate(host, engine, MergeRules(), sha, (), excused)
    assert kind == "checks" and "lint" in detail and "server" not in detail


def test_an_unstable_sub_pr_red_only_on_excused_checks_gets_past_the_state_check(live):
    """#1527: GitHub reads a red check as `unstable`: the excuse must work there too, and only for the excused names."""
    host = fake(live)
    host.set_checks(host.get_ref_sha("main"), [GhCheck(name="test", state="success")])
    pr = host.create_pr("mifal/issue-901", "mifal/umbrella-5", "T901", "")
    sha = host.get_pr(pr.number).head_sha
    with host._mutate() as s:
        s.pr_checks[str(pr.number)] = "unstable"
    host.set_checks(sha, [GhCheck(name="server (1)", state="failure"), GhCheck(name="web (1)", state="success")])
    engine = ctx_of(live).engine

    def decide():
        return merge_manager._decide(host, engine, MergeRules(), 901, pr.number, 1, "low")[0]

    assert decide().outcome == "checks"  # not excused: red stays red
    merge_manager.CONTRACT_EXCUSED[(901, sha)] = frozenset({"server (1)"})
    try:
        assert decide().outcome != "checks"
        host.set_checks(sha, [GhCheck(name="server (1)", state="failure"), GhCheck(name="web (1)", state="failure")])
        assert decide().outcome == "checks"  # another job is red too: the excuse does not cover it
    finally:
        merge_manager.CONTRACT_EXCUSED.pop((901, sha), None)


def test_a_red_shard_waits_for_the_report_while_other_jobs_run_and_is_then_judged(monkeypatch):
    """#1527: the JUnit report comes from the last job. A red shard with other jobs still running is a wait, not checks_unmapped."""
    import asyncio
    from types import SimpleNamespace

    import pytest

    from mifal import merge_ci
    from mifal.merge_ci import CiRecovery, CiScan

    state = {"checks": [GhCheck(name="server (1)", state="failure"), GhCheck(name="web (1)", state="pending")]}
    hub = SimpleNamespace(list_checks=lambda head: state["checks"])
    stage = SimpleNamespace(engine=None, hub=hub, req=SimpleNamespace(number=5, base="mifal/umbrella-5"), ci=None, worktree=None)
    rec = CiRecovery(stage)  # type: ignore[arg-type]
    scan = CiScan(run_id=1, failed=["tests/test_other.py::test_x"], source="log")

    async def scan_of(head):
        return scan

    monkeypatch.setattr(rec, "scan", scan_of)
    monkeypatch.setattr(merge_ci, "_state", lambda *a: {"rerun": 0, "feedback": 0, "failed": {}})
    monkeypatch.setattr(merge_ci, "_left_out_promises",
                        lambda *a: [SimpleNamespace(check="tests/test_other.py::test_x", id="C2")])
    monkeypatch.setattr("mifal.runtime.umbrella_contract.drop_left_out", lambda failed, left: [])
    monkeypatch.setattr("mifal.runtime.umbrella_contract.collection_error_of", lambda *a: False)
    monkeypatch.setattr("mifal.runtime.integration.is_branch", lambda b: True)
    assert asyncio.run(rec.on_failed(None, "h" * 40, "x", True)) == "wait"  # type: ignore[arg-type]
    assert rec.pending_names == ["web (1)"]
    state["checks"] = [GhCheck(name="server (1)", state="failure"), GhCheck(name="web (1)", state="success")]
    with pytest.raises(merge_ci.CiFailure) as err:  # nothing runs any more and still no report: judged now
        asyncio.run(rec.on_failed(None, "h" * 40, "x", True))  # type: ignore[arg-type]
    assert err.value.category == "checks_unmapped"
