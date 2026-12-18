"""#1059: a design ticket always takes its screenshots (also with `tests_in: ci`), and a screenshot requirement without a
shot blocks the merge by the reason it has none. Fake agents, a fake checks runner, no browser."""

from __future__ import annotations

import pytest
from engine_stubs import Harness
from test_phase6_runtime import run, steps
from test_spec_review import ShotChecks, body_of, met, plan_with, shot_calls, spec_verdicts, verdict, with_spec

from mifal.runtime import spec_review, spec_shots
from mifal.schemas import AnswerReviewRequest, Finding, SpecRow

SHOT = {"requirements": ["R1"], "screen": "a", "state": "", "viewport": "360", "theme": "light", "path": "/x.png"}


def state(reason: str, output: str = "") -> dict:
    return {"state": "not_run", "reason": reason, "specs": [], **({"output": output} if output else {})}


# ---- the rules, by reason ---------------------------------------------------------------------------------------------


def test_no_specs_is_a_blocking_finding_for_the_planner() -> None:
    out = spec_review.enforce(verdict(met("R1")), body_of(("R1", "screenshot")), [], "", state("no_specs"))
    assert out.spec[0].verdict == "missing" and "plan a screenshot spec for R1" in out.spec[0].why
    assert [f.severity for f in out.findings] == ["blocking"] and spec_review.planner_findings(out.findings)
    assert not spec_review.exempt_finding(out.findings[0])


def test_the_reviewers_own_finding_about_it_goes_to_the_planner_too() -> None:
    own = Finding(severity="should_fix", summary="[R1] no shot")
    v = verdict(SpecRow(requirement="R1", verdict="missing", why="none"), findings=[own])
    out = spec_review.enforce(v, body_of(("R1", "screenshot")), [], "", state("no_specs"))
    assert [f.severity for f in out.findings] == ["blocking"] and spec_review.planner_findings(out.findings)


def test_a_blocking_finding_without_the_mark_keeps_the_fail_edge() -> None:
    assert not spec_review.planner_findings([])
    assert not spec_review.planner_findings([Finding(severity="blocking", summary="other")])
    mixed = [Finding(severity="blocking", summary=f"x {spec_review.PLANNER_MARK}"), Finding(severity="blocking", summary="y")]
    assert not spec_review.planner_findings(mixed)


@pytest.mark.parametrize("reason", ["failed", "error", f"{spec_shots.REASONS['error']}: boom"])
def test_failed_is_a_blocking_finding_for_the_coder_with_the_output(reason: str) -> None:
    out = spec_review.enforce(verdict(met("R1")), body_of(("R1", "screenshot")), [], "", state(reason, "Error: spec broke"))
    assert out.spec[0].verdict == "missing" and "Error: spec broke" in out.spec[0].why
    assert [f.severity for f in out.findings] == ["blocking"]
    assert not spec_review.exempt_finding(out.findings[0]) and not spec_review.planner_findings(out.findings)


def test_a_failed_spec_that_ran_quotes_its_output() -> None:
    ran = {"state": "ran", "reason": "", "specs": ["a"], "output": "1 failed: inbox.spec.ts"}
    out = spec_review.enforce(verdict(met("R1")), body_of(("R1", "screenshot")), [], "", ran)
    assert out.spec[0].verdict == "missing" and "1 failed: inbox.spec.ts" in out.spec[0].why


@pytest.mark.parametrize("reason", ["no_runner", "no_chromium"])
def test_a_missing_tool_needs_the_person_and_a_waiver_says_so(reason: str) -> None:
    body = body_of(("R1", "screenshot"))
    out = spec_review.enforce(verdict(met("R1")), body, [], "", state(reason))
    assert out.spec[0].verdict == "cant_verify" and "evidence needed" in out.spec[0].why
    assert all(spec_review.exempt_finding(f) for f in out.findings)
    waived = spec_review.enforce(verdict(met("R1")), body, [], "", state(reason), waived=True)
    assert waived.spec[0].verdict == "cant_verify" and "accepted this ticket without screenshots" in waived.spec[0].why


def test_a_built_shot_never_needs_any_of_it() -> None:
    out = spec_review.enforce(verdict(met("R1")), body_of(("R1", "screenshot")), [SHOT], "", state("no_specs"))
    assert out.spec[0].verdict == "met" and out.findings == []


def test_the_choice_is_accept_only_for_the_exact_word() -> None:
    assert [spec_shots.screenshots_choice(x) for x in ("accept", " Accept. ", "retry", "please accept it", "")] == [
        "accept", "accept", "retry", "retry", "retry"]


# ---- through the engine ---------------------------------------------------------------------------------------------------


async def parked(tmp_path, monkeypatch, reason: str = "no_runner", tests_in: str | None = "ci"):
    with_spec(monkeypatch)
    h = Harness(
        tmp_path, responses=[plan_with("- e2e R1 in web/e2e/inbox.spec.ts")], checks=ShotChecks(shoot=False, reason=reason),
        runtime_settings={"tests_in": tests_in} if tests_in else {},
    )
    await h.rt.start()
    n = h.gh.add_issue("Build", body=body_of(("R1", "screenshot"), design=True), labels=("mifal:ready",)).number
    await h.run_to_idle()
    return h, n


def test_with_tests_in_ci_a_design_ticket_takes_the_planned_shots(tmp_path, monkeypatch) -> None:
    with_spec(monkeypatch)

    async def main():
        h = Harness(
            tmp_path, responses=[plan_with("- e2e R1 in web/e2e/inbox.spec.ts")], checks=ShotChecks(),
            runtime_settings={"tests_in": "ci"},
        )
        await h.rt.start()
        n = h.gh.add_issue("Build", body=body_of(("R1", "screenshot"), design=True), labels=("mifal:ready",)).number
        await h.run_to_idle()
        rec = h.record(n)
        (call,) = shot_calls(h)
        assert call.env[spec_shots.SPECS_ENV] == "web/e2e/inbox.spec.ts"
        assert spec_shots.read_status(h.paths.run_dir(str(n), 1), "spec-shots")["state"] == "ran"
        assert spec_verdicts(h, rec, n)[0]["spec"][0]["verdict"] == "met" and rec.status == "succeeded", rec.error
        await h.rt.stop()

    run(main())


def test_with_tests_in_ci_a_ticket_that_is_not_a_design_takes_no_shots(tmp_path, monkeypatch) -> None:
    with_spec(monkeypatch)

    async def main():
        h = Harness(tmp_path, responses=[plan_with("- unit")], checks=ShotChecks(), runtime_settings={"tests_in": "ci"})
        await h.rt.start()
        n = h.gh.add_issue("Build", body=body_of(("R1", "unit")), labels=("mifal:ready",)).number
        await h.run_to_idle()
        assert shot_calls(h) == [] and h.record(n).status == "succeeded"
        await h.rt.stop()

    run(main())


@pytest.mark.parametrize("reason", ["no_runner", "no_chromium"])
def test_a_missing_tool_holds_the_end_and_asks(tmp_path, monkeypatch, reason) -> None:
    async def main():
        h, n = await parked(tmp_path, monkeypatch, reason)
        rec = h.record(n)
        waiting = next(s for s in rec.steps if s.status == "waiting")
        assert rec.status == "waiting" and waiting.review.kind == "screenshots" and waiting.node_name == "Screenshots?"
        assert spec_shots.REASONS[reason] in waiting.review.reasons[0] and "R1" in waiting.review.reasons[0]
        assert not any(s.node_type == "end" and s.status != "waiting" for s in rec.steps)
        assert not any(c.startswith("merge_pr") for c in h.gh.state.calls)
        await h.rt.stop()

    run(main())


def test_accept_without_screenshots_lets_the_merge_go_on_and_is_logged(tmp_path, monkeypatch) -> None:
    async def main():
        h, n = await parked(tmp_path, monkeypatch)
        with pytest.raises(ValueError, match="why"):  # the waiver is logged with its reason: a note is required
            await h.rt.answer_review(n, AnswerReviewRequest(answers=["accept"]))
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["accept"], note="No Chromium on this laptop"))
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert rec.shots_waived is not None and rec.shots_waived.by == "ui" and rec.shots_waived.why == "No Chromium on this laptop"
        assert any("Accepted without screenshots by ui: No Chromium on this laptop" in str(e) for e in h.events(n))
        await h.rt.stop()

    run(main())


def test_a_github_reply_cannot_accept_without_screenshots(tmp_path, monkeypatch) -> None:
    async def main():
        h, n = await parked(tmp_path, monkeypatch)
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["accept"], note="trust me"), source="github", author="someone")
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.shots_waived is None
        assert len(shot_calls(h)) == 2 and rec.status == "waiting"  # it was a retry: the tests ran again, the gate asks again
        await h.rt.stop()

    run(main())


def test_retry_runs_the_tests_again(tmp_path, monkeypatch) -> None:
    async def main():
        h, n = await parked(tmp_path, monkeypatch, "no_chromium")
        h.checks.reason, h.checks.shoot = "", True  # the person installed it
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["retry"]))
        await h.run_to_idle()
        rec = h.record(n)
        assert len(shot_calls(h)) == 2 and len(steps(rec, "Run tests")) == 2
        assert rec.status == "succeeded" and rec.shots_waived is None, rec.error
        await h.rt.stop()

    run(main())


def test_failed_specs_go_back_to_the_coder(tmp_path, monkeypatch) -> None:
    with_spec(monkeypatch)

    async def main():
        h = Harness(
            tmp_path, responses=[plan_with("- e2e R1 in web/e2e/inbox.spec.ts")], checks=ShotChecks(shoot=False),
            runtime_settings={"tests_in": "ci"},
        )
        await h.rt.start()
        n = h.gh.add_issue("Build", body=body_of(("R1", "screenshot"), design=True), labels=("mifal:ready",)).number
        await h.run_to_idle()
        rec = h.record(n)
        v = spec_verdicts(h, rec, n)[0]
        assert v["spec"][0]["verdict"] == "missing" and v["verdict"] == "request_changes"
        assert len(steps(rec, "Coder")) >= 2 and len(steps(rec, "Planner")) == 1
        await h.rt.stop()

    run(main())
