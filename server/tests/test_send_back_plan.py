"""Send back keeps the plan (issue #1161): a feedback run starts at the Coder and has no Planner step, so its Spec review,
the stub and Layout checks and the Coder read the plan of the run it continues. A Spec table that leaves requirements out
is asked for once more before `enforce` makes findings."""

from __future__ import annotations

import json

from engine_stubs import Harness
from test_phase6_runtime import PAD, run, steps
from test_send_back_failed import fail_run, first_run
from test_spec_review import body_of, design_1014_body, met, verdict

from mifal.runtime import spec_review
from mifal.runtime.executor import RunExecutor
from mifal.runtime.paths import VERDICT_JSON
from mifal.schemas import SpecRow, VerdictOutput

MARK_A = "Unique marker of the first plan."
MARK_B = "Unique marker of the second plan."


def plan_rule(mark: str) -> dict:
    return {"match": {"role": "planner"}, "structured": {
        "plan_md": f"## Goal\n\nBuild it. {mark}{PAD}\n## Layout\n\nDesktop: one column. {mark} 360: one column.\n\n"
                   "## Tests\n\n- e2e R1 in web/e2e/a.spec.ts\n\nStub: R2 (waits on #1144)\n",
        "risk": {"level": "low", "note": ""}, "next": "code"}}


def spec_rule() -> dict:
    """The Spec review approves; R2 is `missing` in its table, which only the plan's stub line excuses."""
    v = VerdictOutput(verdict="approve", summary="Checked.", spec=[met("R1"), SpecRow(requirement="R2", verdict="missing", why="later")])
    return {"match": {"node": "Spec review"}, "structured": v.model_dump(mode="json", exclude_none=True)}


def design_body() -> str:
    from mifal.design_spec import apply_requirements
    from test_spec_review import reqs

    return apply_requirements(design_1014_body(), reqs(("R1", "e2e"), ("R2", "unit")))


def prompt_of(h: Harness, n: int, seq: int, step) -> str:
    return (h.paths.step_dir(str(n), seq, step.id) / "prompt.md").read_text()


def verdict_of(h: Harness, n: int, seq: int, step) -> dict:
    return json.loads((h.paths.step_dir(str(n), seq, step.id) / VERDICT_JSON).read_text())


async def started(h: Harness, body: str) -> int:
    await h.rt.start()
    n = h.gh.add_issue("Build", body=body, labels=("mifal:ready",)).number
    await h.run_to_idle()
    assert h.record(n).status == "succeeded", h.record(n).error
    return n


def test_a_send_back_run_reviews_with_the_plan_of_the_run_it_continues(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path, responses=[plan_rule(MARK_A), spec_rule()])
        n = await started(h, design_body())
        await h.rt.send_back(n, "One more small fix")
        await h.run_to_idle()
        rec = h.record(n, 2)
        assert rec.status == "succeeded", rec.error
        assert not steps(rec, "Planner")
        (spec,) = steps(rec, "Spec review")
        text = prompt_of(h, n, 2, spec)
        assert "## Plan (from run 1)" in text and MARK_A in text and "Stub: R2" in text
        v = verdict_of(h, n, 2, spec)
        assert not any(f["summary"].startswith("[Layout]") for f in v["findings"])
        r2 = next(r for r in v["spec"] if r["requirement"] == "R2")
        assert r2["verdict"] == "cant_verify" and r2["why"].startswith("Declared stub")
        coder = steps(rec, "Coder")[0]
        assert "## Plan (from run 1)" in prompt_of(h, n, 2, coder) and MARK_A in prompt_of(h, n, 2, coder)
        await h.rt.stop()

    run(main())


def test_a_run_with_its_own_planner_step_uses_its_own_plan(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path, responses=[plan_rule(MARK_A), spec_rule()])
        n = await started(h, design_body())
        fail_run(h, n, reason="step_error", with_findings=False)
        h.agents._rules[0] = plan_rule(MARK_B)
        await h.rt.retry_issue(n, "scratch", ask_replace=False)
        await h.run_to_idle()
        rec = h.record(n, 2)
        assert steps(rec, "Planner"), "the retry plans again"
        ex = RunExecutor(h.rt._exec_env(), rec, None)
        src = ex._plan_source()
        assert src is not None and src[0] == 2
        assert MARK_B in ex._latest_plan_md() and MARK_A not in ex._latest_plan_md()
        (spec, *_) = steps(rec, "Spec review")
        assert "## Plan (from run" not in prompt_of(h, n, 2, spec)
        r2 = next(r for r in verdict_of(h, n, 2, spec)["spec"] if r["requirement"] == "R2")
        assert r2["why"].startswith("Declared stub")
        assert "## Plan (from run" not in prompt_of(h, n, 2, steps(rec, "Coder")[0])
        await h.rt.stop()

    run(main())


def test_the_plan_source_is_the_newest_earlier_run_of_the_same_branch_with_a_plan(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path)
        n = await first_run(h)
        first = h.record(n)
        for branch, want in ((first.branch, 1), ("another-branch", None)):
            later = first.model_copy(update={"seq": 2, "branch": branch, "steps": []})
            src = RunExecutor(h.rt._exec_env(), later, None)._plan_source()
            assert (src[0] if src else None) == want
        own = RunExecutor(h.rt._exec_env(), first, None)._plan_source()
        assert own is not None and own[0] == 1
        await h.rt.stop()

    run(main())


# ---- the second ask for missing rows ---------------------------------------------------------------------------------


def spec_prompts(h: Harness) -> list[str]:
    return [p for name, p, _ in h.agents.prompts_seen if name == "Spec review"]


def test_missing_ids_and_merge_rows() -> None:
    body = body_of(("R1", "e2e"), ("R2", "unit"), ("R3", "unit"))
    first = verdict(met("R1"))
    assert spec_review.missing_ids(first, body) == ["R2", "R3"]
    extra = verdict(met("r2"), met("R1"), SpecRow(requirement="Other", verdict="met"))
    merged = spec_review.merge_rows(first, extra, ["R2", "R3"], body)
    assert [r.requirement for r in merged.spec] == ["R1", "r2"]
    assert spec_review.missing_ids(merged, body) == ["R3"]
    assert spec_review.merge_rows(first, verdict(), ["R2"], body) is first


def test_a_table_that_omits_a_requirement_is_asked_again_once_and_raises_no_finding(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path, responses=[plan_rule(MARK_A)])
        n = await started(h, body_of(("R1", "e2e"), ("R2", "unit"), ("R3", "unit")) + "\n[fake:spec-omit:R3]\n")
        rec = h.record(n)
        assert len(spec_prompts(h)) == 2 and "## Missing rows" in spec_prompts(h)[1] and "R3" in spec_prompts(h)[1]
        v = verdict_of(h, n, 1, steps(rec, "Spec review")[0])
        assert [r["verdict"] for r in v["spec"]].count("met") == 3 and not [f for f in v["findings"] if f["severity"] != "nice_to_have"]
        step_dir = h.paths.step_dir(str(n), 1, steps(rec, "Spec review")[0].id)
        seqs = [json.loads(line)["seq"] for line in (step_dir / "trace.jsonl").read_text().splitlines()]
        assert seqs == list(range(len(seqs))), "the second ask continues the trace's seq"
        assert "## Missing rows" not in (step_dir / "prompt.md").read_text()
        assert "## Missing rows" in (step_dir / "prompt-missing-rows.md").read_text()
        await h.rt.stop()

    run(main())


def test_a_row_still_missing_after_the_second_ask_is_one_no_verdict_finding(tmp_path) -> None:
    async def main():
        h = Harness(tmp_path, responses=[plan_rule(MARK_A)])
        await h.rt.start()
        n = h.gh.add_issue(
            "Build", body=body_of(("R1", "e2e"), ("R2", "unit"), ("R3", "unit")) + "\n[fake:spec-omit-always:R3]\n",
            labels=("mifal:ready",),
        ).number
        await h.run_to_idle()
        rec = h.record(n)
        first = steps(rec, "Spec review")[0]
        v = verdict_of(h, n, 1, first)
        gone = [f for f in v["findings"] if "no verdict" in f["summary"]]
        assert len(gone) == 1 and gone[0]["summary"].startswith("[R3]")
        # asked twice in the round (the loop may run more rounds; each asks twice)
        prompts = spec_prompts(h)
        assert len(prompts) % 2 == 0 and "## Missing rows" in prompts[1] and "## Missing rows" not in prompts[0]
        await h.rt.stop()

    run(main())


def test_a_failed_second_ask_keeps_the_first_verdict_and_leaves_the_rows_missing(tmp_path) -> None:
    async def main():
        fail = {"match": {"node": "Spec review", "prompt_has": "## Missing rows"}, "error": "The second ask broke."}
        h = Harness(tmp_path, responses=[plan_rule(MARK_A), fail])
        await h.rt.start()
        n = h.gh.add_issue(
            "Build", body=body_of(("R1", "e2e"), ("R2", "unit"), ("R3", "unit")) + "\n[fake:spec-omit:R3]\n",
            labels=("mifal:ready",),
        ).number
        await h.run_to_idle()
        rec = h.record(n)
        first = steps(rec, "Spec review")[0]
        assert first.status != "failed", "the step is not failed by the optional second ask"
        v = verdict_of(h, n, 1, first)
        assert len([f for f in v["findings"] if "no verdict" in f["summary"]]) == 1
        await h.rt.stop()

    run(main())
