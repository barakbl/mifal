"""A repair that changes nothing and says `verdict: flake` reruns the check once, automatically (docs/repo-knowledge.md §6)."""

from __future__ import annotations

import asyncio

from test_phase6_runtime import harness, steps

from mifal.schemas import AnswerReviewRequest, RepairOutput

FLAKE = {"match": {"role": "repairer"}, "structured": {
    "diagnosis_md": "A timing test failed once under load; the check script and the setup are fine, run it again. " * 2,
    "cause": "environment", "fix": "none", "verdict": "flake"}}


def run(coro):
    return asyncio.run(coro)


def test_the_verdict_defaults_to_unknown_so_older_outputs_stay_valid():
    out = RepairOutput.model_validate({"diagnosis_md": "x" * 100})
    assert out.verdict == "unknown"


def test_a_flake_verdict_reruns_the_check_and_the_run_continues(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["env", "pass"]}, responses=[FLAKE])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        first = steps(rec, "Run tests")[0]
        rerun = steps(rec, "Run tests (rerun after flake)")
        assert len(rerun) == 1 and rerun[0].status == "succeeded"
        assert rerun[0].parents == [steps(rec, "Repair Run tests")[0].id]
        assert rec.flake_reruns == {first.node_id: first.id} and rec.repairs == {first.node_id: 1}
        assert steps(rec, "Environment problem") == [] and len(steps(rec, "Coder")) == 1
        assert any("Rerunning Run tests once" in e.get("message", "") for e in h.events(n))
        assert "mifal:needs-input" not in h.gh.labels_of(n)
        await h.rt.stop()

    run(main())


def test_a_rerun_that_fails_again_opens_the_review_with_both_failures(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["env", "env"]}, responses=[FLAKE])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "waiting"
        assert len(steps(rec, "Repair Run tests")) == 1 and len(steps(rec, "Run tests (rerun after flake)")) == 1
        review = steps(rec, "Environment problem")[0]
        text = review.review.diagnosis_md
        first, rerun = steps(rec, "Run tests")[0], steps(rec, "Run tests (rerun after flake)")[0]
        assert review.review.source_step == rerun.id
        assert "First failure" in text and first.id in text and "Failure of the rerun" in text and rerun.id in text
        assert "mifal:needs-input" in h.gh.labels_of(n)
        await h.rt.stop()

    run(main())


def test_the_rerun_happens_at_most_once_per_check_in_a_run(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["env", "env", "env", "pass"]}, responses=[FLAKE])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "waiting"
        await h.rt.answer_review(n, AnswerReviewRequest())  # retry: it fails again, straight to a second review
        await h.rt.run_until_idle(30)
        rec = h.record(n)
        assert rec.status == "waiting"
        assert len(steps(rec, "Repair Run tests")) == 1 and len(steps(rec, "Run tests (rerun after flake)")) == 1
        assert len(steps(rec, "Environment problem")) == 2
        await h.rt.stop()

    run(main())
