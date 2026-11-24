"""Issue #21: never ship a stub as agent output (plan.md, is_stub, one retry, then invalid_output)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from engine_stubs import Harness
from test_phase6_runtime import harness as repair_harness

from mifal.runtime import brief as brief_mod
from mifal.runtime import retro, roles
from mifal.runtime.agent_sdk import make_pre_tool_use_hook, path_denial, tool_denial
from mifal.runtime.executor import _parse_planner, _parse_repair, _parse_verdict
from mifal.schemas import PlannerOutput, RepairOutput, VerdictOutput

LONG = "## Plan\n\n" + "Step by step details of the change. " * 12  # >= 300 chars


def run(coro):
    return asyncio.run(coro)


def steps(rec, name):
    return [s for s in rec.steps if s.node_name == name]


# ---- is_stub -----------------------------------------------------------------------------------


@pytest.mark.parametrize("text", [
    "placeholder", "TODO", "tbd", "N/A", "...", "…", "See above", "same as before", "  Placeholder.  ", "",
])
def test_is_stub_patterns(text):
    assert roles.is_stub(text, 1)


def test_is_stub_short_real_and_embedded():
    assert roles.is_stub("A real but short plan.", roles.PLAN_MIN)
    assert not roles.is_stub("A real but short plan.", 10)
    assert not roles.is_stub(LONG, roles.PLAN_MIN)
    embedded = LONG + "\n\nNo placeholder text is left in this plan, and no todo either."
    assert not roles.is_stub(embedded, roles.PLAN_MIN)
    assert roles.is_stub(None, 1)
    assert (roles.PLAN_MIN, roles.SUMMARY_MIN, roles.DIAGNOSIS_MIN) == (300, 1, 80)


def test_fallback_planner_refuses_stubs():
    assert roles.fallback_planner("placeholder") is None
    assert roles.fallback_planner("short") is None
    assert roles.fallback_planner(LONG) is not None


def test_planner_schema_does_not_require_plan_md():
    schema = roles.planner_schema(["research"], 3)
    assert "plan_md" not in schema.get("required", [])
    assert PlannerOutput.model_validate({"risk": {"level": "low"}}).plan_md == ""


# ---- parsers -----------------------------------------------------------------------------------


def test_parsers_reject_stubs(tmp_path: Path):
    small = {"risk": {"level": "low"}, "next": "code"}
    plan = tmp_path / "plan.md"
    assert _parse_planner(small, plan) is None  # no file, no plan_md
    plan.write_text("placeholder")
    assert _parse_planner({**small, "plan_md": "placeholder"}, plan) is None
    plan.write_text(LONG)
    assert _parse_planner(small, plan).plan_md == LONG.strip()
    plan.unlink()
    assert _parse_planner({**small, "plan_md": LONG}, plan).plan_md == LONG.strip()  # old style
    assert _parse_verdict({"verdict": "approve", "summary": "placeholder"}) is None
    assert _parse_verdict({"verdict": "approve", "summary": "  "}) is None
    # a terse real verdict is not a stub: failing the run on it would punish reviewers outside their area
    assert _parse_verdict({"verdict": "approve", "summary": "No UI changes."}) is not None
    assert _parse_verdict({"verdict": "approve", "summary": "Fine: " + "x" * 40}) is not None
    assert _parse_repair({"diagnosis_md": "wrong"}) is None
    assert _parse_repair({"diagnosis_md": "d" * 80}) is not None
    assert isinstance(VerdictOutput, type) and isinstance(RepairOutput, type)


# ---- system prompts ----------------------------------------------------------------------------


def test_every_structured_role_prompt_has_the_rule(tmp_path: Path):
    for role in ("planner", "reviewer", "researcher", "explorer"):
        assert role in brief_mod._STRUCTURED_ROLES
    assert roles.STRUCTURED_RULE in retro.SYSTEM_PROMPT
    assert "Never replace it with a placeholder" in roles.STRUCTURED_RULE


def test_run_prompts_carry_the_rule(tmp_path: Path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        for name in ("Planner",):
            s = steps(rec, name)[0]
            text = (h.paths.step_dir(str(n), 1, s.id) / "prompt.md").read_text()
            assert roles.STRUCTURED_RULE in text
        rv = next(s for s in rec.steps if s.verdict is not None)
        assert roles.STRUCTURED_RULE in (h.paths.step_dir(str(n), 1, rv.id) / "prompt.md").read_text()
        await h.rt.stop()

    run(main())


# ---- path guard --------------------------------------------------------------------------------


def test_path_guard_allows_only_the_plan_file(tmp_path: Path):
    cwd = tmp_path / "worktree"
    step = tmp_path / ".mifal" / "runtime" / "1" / "runs" / "1" / "steps" / "02-planner"
    other_step = step.parent / "03-coder"
    cwd.mkdir()
    step.mkdir(parents=True)
    other_step.mkdir()
    plan = step / "plan.md"
    for tool in ("Write", "Edit"):
        assert path_denial(tool, {"file_path": str(plan)}, cwd, allow_write=plan) is None
        assert path_denial(tool, {"file_path": str(step / "other.md")}, cwd, allow_write=plan) is not None
        assert path_denial(tool, {"file_path": str(other_step / "plan.md")}, cwd, allow_write=plan) is not None
        assert path_denial(tool, {"file_path": str(plan)}, cwd) is not None  # any other role
    assert path_denial("Write", {"file_path": str(step / ".." / "03-coder" / "plan.md")}, cwd, allow_write=plan)
    assert path_denial("Read", {"file_path": str(plan)}, cwd, allow_write=plan) is None  # so a retry can overwrite it
    assert path_denial("Read", {"file_path": str(step / "other.md")}, cwd, allow_write=plan) is not None
    assert tool_denial("Write", {"file_path": str(plan)}, cwd, allow_write=plan) is None
    assert tool_denial("Write", {"file_path": str(step / "x.md")}, cwd, allow_write=plan) is not None

    hook = make_pre_tool_use_hook(cwd, allow_write=plan)
    ok = run(hook({"tool_name": "Write", "tool_input": {"file_path": str(plan)}}, None, None))
    bad = run(hook({"tool_name": "Write", "tool_input": {"file_path": str(step / "o.md")}}, None, None))
    assert ok == {} and bad["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_build_options_gives_only_the_planner_the_plan_file(tmp_path: Path):
    from mifal.runtime.agent_sdk import build_options
    from runner_helpers import agent_request

    for role, allowed in (("planner", True), ("coder", False), ("reviewer", False)):
        req = agent_request(tmp_path, role=role, node_name="N", prompt="p")
        hooks = build_options(req).hooks["PreToolUse"][0].hooks
        reply = run(hooks[0]({"tool_name": "Write", "tool_input": {"file_path": str(req.step_dir / "plan.md")}}, None, None))
        assert (reply == {}) is allowed, role


# ---- planner runs ------------------------------------------------------------------------------


def planner_small(**extra: Any) -> dict[str, Any]:
    return {"risk": {"level": "low", "note": ""}, "next": "code", **extra}


def test_plan_file_reaches_the_coder_brief_and_the_pr(tmp_path: Path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue("Add the export")
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        planner = steps(rec, "Planner")[0]
        d = h.paths.step_dir(str(n), 1, planner.id)
        plan = (d / "plan.md").read_text()
        assert plan.startswith("## Goal") and (d / "output.md").read_text().strip() == plan.strip()
        assert json.loads((d / "planner.json").read_text())["plan_md"].strip() == plan.strip()
        assert str(d / "plan.md") in (d / "prompt.md").read_text()
        coder = steps(rec, "Coder")[0]
        assert "Deliver: Add the export." in (h.paths.step_dir(str(n), 1, coder.id) / "prompt.md").read_text()
        assert "Deliver: Add the export." in h.gh.state.prs[0].body
        await h.rt.stop()

    run(main())


def test_old_style_plan_md_still_works(tmp_path: Path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue("Old style [fake:plan-md]")
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        d = h.paths.step_dir(str(n), 1, steps(rec, "Planner")[0].id)
        assert not (d / "plan.md").exists() and "Deliver: Old style" in (d / "output.md").read_text()
        assert "Deliver: Old style" in h.gh.state.prs[0].body
        await h.rt.stop()

    run(main())


def test_stub_plan_is_retried_once_and_the_run_continues(tmp_path: Path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue("Retry me [fake:stub-once]")
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        planner = steps(rec, "Planner")[0]
        d = h.paths.step_dir(str(n), 1, planner.id)
        prompt = (d / "prompt.md").read_text()
        assert "Your previous structured output was invalid or a placeholder." in prompt
        assert "Never submit placeholder text." in prompt and f"`{d / 'plan.md'}`" in prompt
        assert "placeholder" not in (d / "output.md").read_text().lower().replace("never submit placeholder", "")
        assert "Deliver: Retry me" in h.gh.state.prs[0].body
        await h.rt.stop()

    run(main())


def test_stub_plan_twice_fails_with_invalid_output(tmp_path: Path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue("Always stub [fake:stub]")
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "failed" and rec.error.reason == "invalid_output"
        assert rec.error.message == "The planner returned no usable plan (its output was invalid or a placeholder)."
        planner = steps(rec, "Planner")[0]
        assert planner.status == "failed" and planner.error.reason == "invalid_output"
        d = h.paths.step_dir(str(n), 1, planner.id)
        assert not (d / "planner.json").exists() or "placeholder" not in (d / "output.md").read_text()
        assert all("placeholder" not in pr.body.lower().replace("a placeholder", "") for pr in h.gh.state.prs)
        await h.rt.stop()

    run(main())


# ---- reviewer / repairer -----------------------------------------------------------------------


def test_stub_reviewer_summary_is_retried_then_fails(tmp_path: Path):
    async def main():
        stub = {"match": {"role": "reviewer"}, "structured": {"verdict": "approve", "summary": "TBD", "findings": []}}
        h = Harness(tmp_path, responses=[stub])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        # the first reviewer to fail cancels the others, and which one fails first is a race
        rv = next(s for s in rec.steps if s.role == "reviewer" and s.status == "failed")
        assert rv.error.reason == "invalid_output"
        assert "no usable verdict" in rv.error.message
        assert rec.status == "failed" and rec.error.reason == "invalid_output"
        await h.rt.stop()

    run(main())


def test_stub_repair_diagnosis_fails_the_repair_step(tmp_path: Path):
    async def main():
        h = repair_harness(tmp_path, {"run-tests.sh": ["env", "pass"]}, responses=[
            {"match": {"role": "repairer"}, "structured": {"diagnosis_md": "placeholder", "cause": "unknown", "fix": "none"}},
        ])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        repair = next(s for s in rec.steps if s.role == "repairer")
        assert repair.status == "failed" and repair.error.reason == "invalid_output"
        assert "no usable diagnosis" in repair.error.message
        out = h.paths.step_dir(str(n), 1, repair.id) / "output.md"
        assert not out.exists() or "placeholder" not in out.read_text()
        await h.rt.stop()

    run(main())


# ---- delivery ----------------------------------------------------------------------------------


def test_pr_never_prints_a_stub_plan(tmp_path: Path):
    from mifal.runtime.deliver import pr_body

    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue("Deliver [fake:plan-md]")
        await h.run_to_idle()
        rec = h.record(n)
        planner = steps(rec, "Planner")[0]
        # a run recorded before this rule: the stub sits in output.md and in the step summary
        (h.paths.step_dir(str(n), 1, planner.id) / "output.md").write_text("placeholder")
        planner.summary = "placeholder"
        await h.rt.stop()
        return h, rec, planner

    h, rec, planner = run(main())
    body = pr_body(type("Env", (), {"paths": h.paths})(), rec)  # type: ignore[arg-type]
    assert body.count(f"No plan: the planner's output was invalid (step {planner.index:02d}).") == 2  # Plan + Steps
    assert "placeholder" not in body


# ---- review of PR #24 -------------------------------------------------------------------------------------


def test_planner_never_edits_repository_files(tmp_path: Path):
    cwd = tmp_path / "worktree"
    (cwd / "src").mkdir(parents=True)
    plan = tmp_path / "steps" / "02-planner" / "plan.md"
    for tool in ("Write", "Edit", "MultiEdit"):
        assert path_denial(tool, {"file_path": "src/app.py"}, cwd, allow_write=plan) is not None
        assert path_denial(tool, {"file_path": str(cwd / "src" / "app.py")}, cwd, allow_write=plan) is not None
        assert path_denial(tool, {"file_path": "src/app.py"}, cwd) is None  # the coder still edits the repo
    assert path_denial("NotebookEdit", {"notebook_path": "a.ipynb"}, cwd, allow_write=plan) is not None
    assert path_denial("Read", {"file_path": "src/app.py"}, cwd, allow_write=plan) is None  # it still reads code
    assert path_denial("Grep", {"path": "src"}, cwd, allow_write=plan) is None


def test_fallback_prefers_a_real_plan_file(tmp_path: Path):
    from mifal.runtime.executor import fallback_plan

    plan = tmp_path / "plan.md"
    plan.write_text(LONG)
    out, source = fallback_plan(plan, "I wrote the plan to plan.md. " * 20)  # a long final message, not the plan
    assert source == "plan.md" and out is not None and out.plan_md == LONG.strip()
    plan.write_text("placeholder")
    out, source = fallback_plan(plan, LONG)
    assert source == "its text" and out is not None and out.plan_md == LONG
    assert fallback_plan(plan, "placeholder")[0] is None
    assert fallback_plan(tmp_path / "missing.md", "")[0] is None
