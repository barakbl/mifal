"""Phase 6 runtime: classification, check failures, repair, environment review, setup, explore pipeline, agent
environment (docs/repo-knowledge.md §2, §4-§7). Fakes only; MIFAL_HOME and MIFAL_CLAUDE_DIR are tmp (conftest)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from engine_stubs import Harness

from mifal import profile as repo_profile
from mifal.runtime import agent_sdk, retro
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.brief import COMPLETE_TESTS_RULE, RepairBriefContext, build_repair_brief, memory_rules
from mifal.runtime.envcheck import classify_failure
from mifal.runtime.executor import redactor_for
from mifal.runtime.ports import AgentRequest
from mifal.runtime.recovery import plan_resume
from mifal.schemas import (
    SETUP_TARGET,
    AnswerReviewRequest,
    RepairRecord,
    CheckRunResult,
    RepoProfile,
    RunError,
    RunRecord,
    StepRecord,
    StepReview,
    VerifiedCommand,
)

EIFO = (
    "ImportError while loading conftest '/x/conftest.py'.\nconftest.py:17: in <module>\n"
    "    from eifo_core.settings import get_settings\nE   ModuleNotFoundError: No module named 'eifo_core'"
)



PAD = "\n\n" + "Detail of the plan. " * 20  # plans under 300 chars are stubs

def run(coro):
    return asyncio.run(coro)


# --------------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------------


def make_result(kind: str) -> CheckRunResult:
    if kind == "pass":
        return CheckRunResult(status="pass", summary="ok", exit_code=0, duration_ms=1)
    if kind == "fail":  # a real test failure: code
        return CheckRunResult(
            status="fail", summary="Tests failed (exit code 1)", exit_code=1, duration_ms=1,
            details={"command": "pytest -q", "output_tail": "FAILED test_a.py::test_x\n2 failed, 10 passed"},
        )
    if kind == "env":  # the eifo#174 failure
        return CheckRunResult(
            status="fail", summary="Tests failed (exit code 4)", exit_code=4, duration_ms=1,
            details={"command": "python3 -m pytest", "output_tail": EIFO},
        )
    raise AssertionError(kind)


class Checks:
    """CheckRunner: `plan["<script>"] = ["env", "pass"]` consumed per call, the last repeats; `"*"` is the default."""

    def __init__(self, plan: dict[str, list[str]] | None = None) -> None:
        self.plan = plan or {}
        self.calls: list[Any] = []

    async def run(self, req):
        self.calls.append(req)
        name = req.script.name
        seen = sum(1 for c in self.calls if c.script.name == name)
        seq = self.plan.get(name) or self.plan.get("*") or ["pass"]
        item = seq[min(seen, len(seq)) - 1]
        return item if isinstance(item, CheckRunResult) else make_result(item)


class StubBaseline:
    def __init__(self, result: CheckRunResult | None = None) -> None:
        self.result, self.calls, self.prefetched = result, [], []

    async def get(self, base_sha, check_path, script_hash, *, env, timeout_s, use_slot=True):
        self.calls.append((base_sha, check_path, script_hash))
        return self.result

    def prefetch(self, base_sha, check_paths, *, env, timeout_s, use_slot=True):
        self.prefetched.append((base_sha, list(check_paths)))

    def seed(self, base_sha, check_path, script_hash, result):
        pass

    def red_ids(self, base_sha):
        return []


def harness(tmp_path: Path, plan: dict[str, list[str]] | None = None, baseline: Any = "none", **kw: Any) -> Harness:
    h = Harness(tmp_path, checks=Checks(plan), **kw)  # type: ignore[arg-type]
    h.ports.checks = h.checks  # type: ignore[assignment]
    h.rt._baseline = StubBaseline() if baseline == "none" else baseline
    return h


def steps(rec: RunRecord, name: str) -> list[StepRecord]:
    return [s for s in rec.steps if s.node_name == name]


def set_profile(h: Harness, **kw: Any) -> None:
    """Save a profile whose setup fingerprint is current (a stale one would start an automatic re-verify)."""
    if "setup_fingerprint" not in kw:
        kw["setup_fingerprint"] = repo_profile.setup_fingerprint(h.git, "origin/main", repo_profile.setup_globs(None))
    repo_profile.save_profile(h.project, RepoProfile(status=kw.pop("status", "unverified"), **kw))


async def settle(h: Harness) -> None:
    await h.run_to_idle()


# --------------------------------------------------------------------------------------------
# classification (pure)
# --------------------------------------------------------------------------------------------


def test_classify_eifo_conftest_import_error_is_environment():
    assert classify_failure(make_result("env")) == "environment"
    bare = CheckRunResult(status="fail", summary="failed", exit_code=4, details={"output_tail": EIFO})
    assert classify_failure(bare) == "environment"


@pytest.mark.parametrize("output", [
    "bash: uv: command not found", "error: Failed to spawn: `pytest`", "Error: Cannot find module 'vite'",
    "Error: spawn tsc ENOENT", "ruff is not installed", "No virtual environment found; run `uv venv`",
    "ERROR collecting tests/test_a.py\nModuleNotFoundError: No module named 'foo'",
])
def test_classify_environment_markers(output):
    r = CheckRunResult(status="fail", summary="failed (exit code 1)", exit_code=1, details={"output_tail": output})
    assert classify_failure(r) == "environment"


def test_classify_exit_127_and_script_category():
    assert classify_failure(CheckRunResult(status="fail", summary="x", exit_code=127)) == "environment"
    assert classify_failure(CheckRunResult(status="fail", summary="Command not found (exit code 127)", exit_code=0)) == "environment"
    assert classify_failure(CheckRunResult(status="fail", summary="x", exit_code=1, category="code")) == "code"
    assert classify_failure(CheckRunResult(status="fail", summary="x", exit_code=1, category="environment")) == "environment"


def test_classify_no_such_file_names_the_command():
    r = CheckRunResult(
        status="fail", summary="failed", exit_code=1,
        details={"command": "./gradlew test", "output_tail": "bash: ./gradlew: No such file or directory"},
    )
    assert classify_failure(r) == "environment"
    other = CheckRunResult(
        status="fail", summary="failed", exit_code=1,
        details={"command": "pytest", "output_tail": "FileNotFoundError: No such file or directory: 'data.csv'\n1 failed"},
    )
    assert classify_failure(other) is None


def test_classify_pytest_usage_error_without_result_line():
    broken = CheckRunResult(
        status="fail", summary="failed", exit_code=2, details={"output_tail": "pytest: error: unrecognized arguments: --foo"},
    )
    assert classify_failure(broken) == "environment"
    real = CheckRunResult(status="fail", summary="failed", exit_code=2, details={"output_tail": "pytest\n== 1 failed, 3 passed =="})
    assert classify_failure(real) is None


def test_classify_real_failures_and_passes_are_unknown():
    assert classify_failure(make_result("fail")) is None
    assert classify_failure(make_result("pass")) is None
    assert classify_failure(CheckRunResult(status="fail", summary="timeout", error="timeout after 5s")) is None


# --------------------------------------------------------------------------------------------
# agent environment (§5)
# --------------------------------------------------------------------------------------------


def test_path_denial_read_dirs_are_read_only(tmp_path):
    cwd = tmp_path / "proj" / ".mifal" / "runtime" / "1" / "worktree"
    cwd.mkdir(parents=True)
    mem = tmp_path / "claude" / "projects" / "x" / "memory"
    mem.mkdir(parents=True)
    note = mem / "MEMORY.md"
    assert agent_sdk.path_denial("Read", {"file_path": str(note)}, cwd) is not None
    assert agent_sdk.path_denial("Read", {"file_path": str(note)}, cwd, [mem]) is None
    assert agent_sdk.path_denial("Grep", {"path": str(mem), "pattern": "x"}, cwd, [mem]) is None
    assert agent_sdk.path_denial("Glob", {"pattern": str(mem / "*.md")}, cwd, [mem]) is None
    assert agent_sdk.path_denial("Write", {"file_path": str(note)}, cwd, [mem]) is not None
    assert agent_sdk.path_denial("Edit", {"file_path": str(note)}, cwd, [mem]) is not None
    assert agent_sdk.path_denial("Read", {"file_path": str(mem / ".." / ".." / "secret")}, cwd, [mem]) is not None
    assert agent_sdk.path_denial("Read", {"file_path": "a.py"}, cwd) is None
    # the hook enforces it too
    hook = agent_sdk.make_pre_tool_use_hook(cwd, [mem])
    out = run(hook({"tool_name": "Read", "tool_input": {"file_path": str(note)}}, None, None))
    assert out == {}
    out = run(hook({"tool_name": "Write", "tool_input": {"file_path": str(note)}}, None, None))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_claude_temp_dirs(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_CODE_TMPDIR", str(tmp_path / "cc"))
    dirs = agent_sdk.claude_temp_dirs()
    assert tmp_path.joinpath("cc").resolve() in dirs
    assert all(d.is_absolute() for d in dirs) and len(dirs) == len(set(dirs))
    assert any(d.name.startswith("claude-") for d in dirs)


def test_bash_denial_allows_cd_into_own_worktree(tmp_path):
    cwd = tmp_path / "proj" / ".mifal" / "runtime" / "174" / "worktree"
    cwd.mkdir(parents=True)
    assert agent_sdk.bash_denial(f"cd {cwd}") is not None
    assert agent_sdk.bash_denial(f"cd {cwd} && uv run pytest", cwd) is None
    assert agent_sdk.bash_denial(f"cd {cwd.resolve()}/sub && ls", cwd) is None
    assert agent_sdk.bash_denial(f"cd {cwd.parent.parent} && ls", cwd) is not None  # another place under .mifal
    assert agent_sdk.bash_denial("echo x > .mifal/context/repo.md", cwd) is not None
    assert agent_sdk.bash_denial("git push origin main", cwd) is not None
    assert agent_sdk.bash_denial("gh pr list", cwd) is not None


def test_build_options_pass_env(tmp_path):
    req = AgentRequest(
        step_dir=tmp_path, cwd=tmp_path, role="coder", agent_file=None, node_name="Coder", system_prompt="s", prompt="p",
        model="m", tools=["Read"], max_turns=3, timeout_s=10, max_budget_usd=1.0, env={"FOO": "1", "BASH_DEFAULT_TIMEOUT_MS": "5"},
        read_dirs=[tmp_path],
    )
    assert agent_sdk.build_options(req).env["BASH_DEFAULT_TIMEOUT_MS"] == "5"


def test_new_tools_in_tool_lists():
    from mifal.runtime.roles import EXPLORER_TOOLS, REPAIRER_TOOLS, WRITE_TOOLS, tools_for

    for tool in ("Monitor", "ToolSearch", "TaskOutput", "TaskStop"):
        assert tool in WRITE_TOOLS and tool in EXPLORER_TOOLS
    assert "Edit" not in REPAIRER_TOOLS and "Write" not in REPAIRER_TOOLS and "TaskStop" not in REPAIRER_TOOLS
    assert tools_for("repairer", None) == REPAIRER_TOOLS and tools_for("explorer", None) == EXPLORER_TOOLS


def test_redactor_includes_allowed_env_values():
    red = redactor_for({"MY_SETTING": "plain-value-123"})
    assert "plain-value-123" not in red.text("host=plain-value-123 ok")


def test_every_brief_carries_memory_and_learnings_rules(project):
    rules = memory_rules(project)
    assert any("memory folder" in r and "never write" in r for r in rules)
    assert any("## Learnings" in r for r in rules)
    brief = build_repair_brief(RepairBriefContext(project=project, run=_rec(), target="n1", name="Run tests", reason="boom"))
    assert "## Learnings" in brief.system_prompt and "memory folder" in brief.system_prompt
    assert "Never edit repository files" in brief.system_prompt and "boom" in brief.prompt
    assert "full check command at most once" in brief.system_prompt


def test_coders_and_reviewers_are_told_not_to_rerun_the_whole_suite(project):
    from types import SimpleNamespace

    from mifal.runtime.brief import _system_prompt

    def system(role: str) -> str:
        return _system_prompt(SimpleNamespace(role=role, project=project, agent_body="", node=None))  # type: ignore[arg-type]

    assert "Run only the tests that cover what you changed" in system("coder")
    assert "You cannot run tests or the code" in system("reviewer")  # the guard refuses it: no promise it breaks
    assert "Your shell only reads" in system("reviewer") and "Your shell only reads" in system("planner")
    assert "whole suite" not in system("planner") and "You cannot run tests" not in system("planner")


def _rec() -> RunRecord:
    return RunRecord(ticket="1", seq=1, kind="issue", created_at="2026-01-01T00:00:00+00:00")


def test_fake_runner_repairer_retro_and_explorer_defaults(tmp_path):
    fake = FakeAgentRunner()

    def req(role: str, prompt: str, schema: dict | None = None) -> AgentRequest:
        return AgentRequest(
            step_dir=tmp_path, cwd=tmp_path, role=role, agent_file=None, node_name=role, system_prompt="", prompt=prompt,  # type: ignore[arg-type]
            model="m", tools=[], max_turns=1, timeout_s=5, max_budget_usd=None, output_schema=schema or {"type": "object"},
        )

    plain = run(fake.run(req("repairer", "nothing"), lambda e: None))
    assert plain.structured["fix"] == "none" and plain.structured["cause"] == "unknown"
    fixed = run(fake.run(req("repairer", "x [fake:repair:uv run pytest -q] y"), lambda e: None))
    assert fixed.structured["fix"] == "check_command" and fixed.structured["command"] == "uv run pytest -q"
    none = run(fake.run(req("retro", "Issue: Fix it"), lambda e: None))
    assert none.structured == {"learnings": []}
    one = run(fake.run(req("retro", "Issue: Fix it [fake:learn]"), lambda e: None))
    assert [x["title"] for x in one.structured["learnings"]] == ["Learning from Fix it"]
    (tmp_path / "package.json").write_text('{"scripts": {"test": "jest"}}')
    (tmp_path / ".env.example").write_text("API_URL=x\n# c\nBAD KEY=1\n")
    ex = run(fake.run(req("explorer", "x"), lambda e: None)).structured
    assert ex["install"]["command"] and ex["setup_files"] == ["package.json"] and [e["name"] for e in ex["env"]] == ["API_URL"]


# --------------------------------------------------------------------------------------------
# check steps (§3, §6, §7)
# --------------------------------------------------------------------------------------------


def test_check_steps_record_kind_source_and_skip_without_script(tmp_path):
    async def main():
        h = harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        tests, lint, tc = steps(rec, "Run tests")[0], steps(rec, "Lint")[0], steps(rec, "Typecheck")[0]
        assert (tests.check_kind, tests.check_source, tests.check_path) == ("test", "generic", "run-tests.sh")
        assert (lint.check_kind, lint.check_source, lint.check_path) == ("lint", "generic", "lint.sh")
        assert tc.status == "skipped" and tc.outcome == "pass" and tc.check_kind == "typecheck"
        assert tc.summary == "No typecheck command for this repo"
        assert [s.node_name for s in rec.steps[6:10]]  # the run walked on through the pass edge to the reviewers
        slot_use = {c.script.name: c.use_slot for c in h.checks.calls}
        assert slot_use["run-tests.sh"] is True and slot_use["lint.sh"] is False  # lint never waits behind a test suite
        env_seen = h.checks.calls[0].env
        assert env_seen["MIFAL_TICKET"] == str(n) and env_seen["MIFAL_WORKTREE"]
        await h.rt.stop()

    run(main())


def test_profile_check_wins_and_is_recorded(tmp_path):
    async def main():
        h = harness(tmp_path)
        (h.project.checks_dir / "demo-test.sh").write_text("#!/usr/bin/env bash\necho '{}'\n")
        set_profile(h, commands={"test": VerifiedCommand(kind="test", command="pytest", check_path="demo-test.sh")})
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        t = steps(rec, "Run tests")[0]
        assert (t.check_source, t.check_path, t.check_kind) == ("profile", "demo-test.sh", "test")
        assert "demo-test.sh" in [c.script.name for c in h.checks.calls]
        await h.rt.stop()

    run(main())


def test_code_failure_with_passing_baseline_goes_back_to_the_coder(tmp_path):
    async def main():
        base = StubBaseline(make_result("pass"))
        h = harness(tmp_path, {"run-tests.sh": ["fail", "pass"]}, baseline=base)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        first = steps(rec, "Run tests")[0]
        assert first.outcome == "fail" and first.failure_category == "code"
        assert first.baseline and first.baseline.status == "pass" and first.baseline.base_sha == rec.base_sha
        assert len(steps(rec, "Coder")) == 2 and rec.repairs == {}
        assert base.calls and base.calls[0][1] == "run-tests.sh"
        assert not any("run-tests.sh" in paths for _, paths in base.prefetched)  # the test baseline is lazy (#218)
        await h.rt.stop()

    run(main())


def test_no_test_baseline_at_run_start_but_lint_is_prefetched(tmp_path):
    async def main():
        base = StubBaseline(make_result("pass"))
        h = harness(tmp_path, {"run-tests.sh": ["pass"]}, baseline=base)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        assert base.calls == [] and not any("run-tests.sh" in paths for _, paths in base.prefetched)
        assert any("lint.sh" in paths for _, paths in base.prefetched)  # cheap kinds are still prefetched
        await h.rt.stop()

    run(main())


def test_preexisting_failure_tells_the_coder(tmp_path):
    async def main():
        base = StubBaseline(make_result("fail"))
        h = harness(tmp_path, {"run-tests.sh": ["fail", "pass"]}, baseline=base)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        first = steps(rec, "Run tests")[0]
        assert first.failure_category == "preexisting" and first.baseline.status == "fail"
        assert (h.paths.step_dir(str(n), 1, first.id) / "baseline.json").is_file()
        coder2 = steps(rec, "Coder")[1]
        prompt = (h.paths.step_dir(str(n), 1, coder2.id) / "prompt.md").read_text()
        assert "also fails on `main`" in prompt and rec.base_sha[:7] in prompt and "2 failed" in prompt
        await h.rt.stop()

    run(main())


# --------------------------------------------------------------------------------------------
# test-by-test comparison with the base (#242)
# --------------------------------------------------------------------------------------------


def failing(*ids: str | None, **kw: Any) -> CheckRunResult:
    """A failed test check that names its failing tests (None = it does not)."""
    listed = [i for i in ids if i]
    return CheckRunResult(
        status="fail", summary="Tests failed (exit code 1)", exit_code=1, duration_ms=1,
        details={"command": "pytest -q", "output_tail": "\n".join(f"FAILED {i}" for i in listed)},
        failed_tests=kw.pop("failed_tests", listed), **kw,
    )


async def drive(tmp_path, run_result, base_result, *, later="pass"):
    base = StubBaseline(base_result)
    h = harness(tmp_path, {"run-tests.sh": [run_result, later]}, baseline=base)
    await h.rt.start()
    n = h.issue()
    await h.run_to_idle()
    return h, n, h.record(n)


def test_all_failures_on_the_base_pass_the_step(tmp_path):
    async def main():
        h, n, rec = await drive(tmp_path, failing("t.py::a", "t.py::b"), failing("t.py::a", "t.py::b", "t.py::c"))
        assert rec.status == "succeeded", rec.error
        only = steps(rec, "Run tests")
        assert len(only) == 1, "no second round"
        s = only[0]
        assert s.outcome == "pass" and s.failure_category == "preexisting"
        assert s.summary == f"2 tests fail; all of them also fail on main ({rec.base_sha[:7]})"
        assert s.base_failed_tests == ["t.py::a", "t.py::b"] and s.new_failed_tests == []
        assert len(steps(rec, "Coder")) == 1 and rec.repairs == {}
        assert not any(x.node_type == "repair" for x in rec.steps)
        assert not any(x.node_type == "review" and x.status == "waiting" for x in rec.steps)
        await h.rt.stop()

    run(main())


def test_one_new_failure_fails_and_the_brief_separates_the_two(tmp_path):
    async def main():
        h, n, rec = await drive(tmp_path, failing("t.py::a", "t.py::new"), failing("t.py::a"))
        assert rec.status == "succeeded", rec.error
        first = steps(rec, "Run tests")[0]
        assert first.outcome == "fail"
        assert first.new_failed_tests == ["t.py::new"] and first.base_failed_tests == ["t.py::a"]
        coder2 = steps(rec, "Coder")[1]
        prompt = (h.paths.step_dir(str(n), 1, coder2.id) / "prompt.md").read_text()
        assert "New failures (yours to fix)" in prompt and "`t.py::new`" in prompt
        assert f"Already failing on `main` (`{rec.base_sha[:7]}`), not yours" in prompt and "`t.py::a`" in prompt
        await h.rt.stop()

    run(main())


@pytest.mark.parametrize("base", ["pass", "other"])
def test_no_run_failure_on_the_base_fails_as_today(tmp_path, base):
    async def main():
        base_result = make_result("pass") if base == "pass" else failing("t.py::other")
        h, n, rec = await drive(tmp_path, failing("t.py::a"), base_result)
        first = steps(rec, "Run tests")[0]
        assert first.outcome == "fail" and first.base_failed_tests == []
        assert len(steps(rec, "Coder")) == 2
        await h.rt.stop()

    run(main())


@pytest.mark.parametrize("which", ["run", "base"])
def test_missing_ids_behave_as_today(tmp_path, which):
    async def main():
        run_r = failing("t.py::a", failed_tests=None) if which == "run" else failing("t.py::a")
        run_r.details["output_tail"] = "no names here"
        base_r = failing("t.py::a", failed_tests=None)
        base_r.details["output_tail"] = "no names here"
        if which == "run":
            base_r = failing("t.py::a")
        h, n, rec = await drive(tmp_path, run_r, base_r)
        first = steps(rec, "Run tests")[0]
        assert first.outcome == "fail" and first.failure_category == "preexisting"
        assert first.base_failed_tests == [] and len(steps(rec, "Coder")) == 2
        await h.rt.stop()

    run(main())


def test_a_base_run_that_crashed_gives_no_base_ids(tmp_path):
    async def main():
        crashed = failing("t.py::a", error="crashed: killed by signal 9")
        h, n, rec = await drive(tmp_path, failing("t.py::a"), crashed)
        first = steps(rec, "Run tests")[0]
        assert first.outcome == "fail" and first.base_failed_tests == []
        await h.rt.stop()

    run(main())


def test_a_base_run_that_timed_out_is_not_a_base_failure(tmp_path):
    async def main():
        h, n, rec = await drive(tmp_path, failing("t.py::a"), None)  # BaselineService returns None on a timeout
        first = steps(rec, "Run tests")[0]
        assert first.outcome == "fail" and first.baseline.status == "unavailable" and first.base_failed_tests == []
        assert len(steps(rec, "Coder")) == 2
        await h.rt.stop()

    run(main())


def test_coder_prompt_has_the_complete_tests_rule_only_with_a_test_check_after_it(tmp_path):
    async def main():
        h = harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        for role, expected in (("coder", True), ("planner", False), ("reviewer", False)):
            sid = next(s.id for s in rec.steps if s.role == role)
            prompt = (h.paths.step_dir(str(n), 1, sid) / "prompt.md").read_text()
            assert (COMPLETE_TESTS_RULE in prompt) is expected, role
        await h.rt.stop()

    run(main())


def test_unavailable_baseline_leaves_category_unknown(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["fail", "pass"]})
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        first = steps(h.record(n), "Run tests")[0]
        assert first.failure_category is None and first.baseline.status == "unavailable"
        await h.rt.stop()

    run(main())


# --------------------------------------------------------------------------------------------
# environment problems: repair once, then ask (§6)
# --------------------------------------------------------------------------------------------


def test_environment_failure_is_repaired_and_the_check_runs_again(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["env", "pass"]})
        await h.rt.start()
        n = h.issue("Fix the thing [fake:repair:uv run pytest -q]")
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        tests = steps(rec, "Run tests")
        assert tests[0].failure_category == "environment" and tests[0].outcome == "fail"
        repair = steps(rec, "Repair Run tests")[0]
        assert repair.node_type == "repair" and repair.role == "repairer" and repair.status == "succeeded"
        assert repair.repair.applied and repair.repair.output.fix == "check_command" and repair.repair.check_path
        d = h.paths.step_dir(str(n), 1, repair.id)
        assert "uv run pytest -q" in (d / "diff.patch").read_text() and repair.files.diff == "diff.patch"
        assert (d / "repair.json").is_file() and (d / "prompt.md").is_file()
        script = (h.project.checks_dir / repair.repair.check_path).read_text()
        assert "uv run pytest -q" in script
        # the check ran again with the repaired script: no coder round, no retry counted
        assert tests[1].status == "succeeded" and tests[1].check_path == repair.repair.check_path
        assert len(steps(rec, "Coder")) == 1 and rec.retries == {}
        assert rec.repairs == {tests[0].node_id: 1}
        assert repo_profile.load_profile(h.project).commands["test"].check_path == repair.repair.check_path
        assert "mifal:needs-input" not in h.gh.labels_of(n)
        await h.rt.stop()

    run(main())


def test_repair_without_a_fix_asks_the_person_who_retries(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["env", "env", "pass"]})
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "waiting" and rec.repairs == {"n_tests": 1}
        assert len(steps(rec, "Repair Run tests")) == 1
        review = steps(rec, "Environment problem")[0]
        assert review.node_type == "review" and review.status == "waiting" and review.node_id == "n_tests"
        assert review.review.kind == "environment" and review.review.target == "n_tests"
        assert "Could not find a fix" in review.review.diagnosis_md
        assert "mifal:needs-input" in h.gh.labels_of(n)
        comments = [c for c in h.gh.state.calls if c.startswith("create_comment")]
        assert len(comments) >= 2
        body = " ".join(c.body for i in h.gh.state.issues if i.number == n for c in i.comments)
        assert "environment problem" in body and f"mifal:review {n}/1/{review.id}" in body
        # an empty answer means "Retry"
        await h.rt.answer_review(n, AnswerReviewRequest())
        await h.rt.run_until_idle(30)
        rec = h.record(n)
        assert rec.status == "waiting"  # the check failed as an environment problem again: no second repair, a review
        assert len(steps(rec, "Repair Run tests")) == 1 and len(steps(rec, "Environment problem")) == 2
        assert steps(rec, "Environment problem")[0].outcome == "answered"
        await h.rt.answer_review(n, AnswerReviewRequest(note="installed the dependency"))
        await h.rt.run_until_idle(30)
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        # the note starts a Coder round (#370); its edge runs the check again
        assert len(steps(rec, "Run tests")) == 3 and len(steps(rec, "Coder")) == 2
        assert "mifal:needs-input" not in h.gh.labels_of(n)
        await h.rt.stop()

    run(main())


def test_empty_answers_are_only_allowed_for_environment_reviews(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["env"]}, responses=[
            {"match": {"role": "planner"}, "structured": {
                "plan_md": "p" + PAD, "risk": {"level": "low", "note": ""}, "next": "ask", "questions": ["Which one?"]}},
        ], autonomy=2)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "waiting"
        with pytest.raises(ValueError):
            await h.rt.answer_review(n, AnswerReviewRequest())
        await h.rt.stop()

    run(main())


def test_environment_review_can_be_closed(tmp_path):
    async def main():
        from mifal.schemas import CloseReviewRequest

        h = harness(tmp_path, {"run-tests.sh": ["env"]})
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "waiting"
        await h.rt.close_review(n, CloseReviewRequest())
        rec = h.record(n)
        assert rec.status == "succeeded" and steps(rec, "Environment problem")[0].review.closed
        await h.rt.stop()

    run(main())


def test_baseline_environment_failure_is_an_environment_problem(tmp_path):
    async def main():
        base = StubBaseline(make_result("env"))
        h = harness(tmp_path, {"run-tests.sh": ["fail"]}, baseline=base)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        first = steps(rec, "Run tests")[0]
        assert first.failure_category == "environment" and first.baseline.category == "environment"
        assert rec.status == "waiting" and len(steps(rec, "Coder")) == 1
        await h.rt.stop()

    run(main())


def test_coder_that_changes_nothing_after_a_failed_check_is_an_environment_problem(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["fail"]}, responses=[
            {"match": {"role": "coder", "attempt": 2}, "edits": [], "text": "The test step is broken; nothing to change."},
        ])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        coders = steps(rec, "Coder")
        assert len(coders) == 2 and coders[0].commit and coders[1].commit is None
        assert steps(rec, "Run tests")[0].failure_category == "environment"
        assert len(steps(rec, "Repair Run tests")) == 1 and rec.status == "waiting"
        review = steps(rec, "Environment problem")[0]
        assert review.review.target == "n_tests" and "The Coder changed nothing after Run tests failed" in (
            (h.paths.step_dir(str(n), 1, steps(rec, "Repair Run tests")[0].id) / "prompt.md").read_text()
        )
        assert len(steps(rec, "Run tests")) == 1  # no more retries
        await h.rt.stop()

    run(main())


def test_a_coder_that_changes_nothing_in_the_flaky_fix_proof_round_does_not_start_a_repair(tmp_path, monkeypatch):
    """#1519: the one proof round may end with no change: the run goes on (Fix not proven), no Repair, no review."""
    from mifal import flaky
    from mifal.runtime import fix_proof
    from mifal.schemas import FixProof

    real = fix_proof._run

    async def fake_run(ex, step, issue):
        if ex.record.fix_proof_rounds:
            return "pass"
        await fix_proof._store(ex, step, FixProof(state="not_proven", tests=["tests/t.py::test_x"], tried=["nothing"]))
        coder, _edge = ex._fail_coder(step.node_id)
        ex.record.fix_proof_rounds = 1
        ex.record.fix_proof.round_step = step.id
        ex._uncounted_fail = step.id
        ex._skipped.discard(step.id)
        ex._node_change[coder.id] = "prove it"
        return "fail"

    monkeypatch.setattr(fix_proof, "_run", fake_run)
    assert real is not fake_run

    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["pass", "pass"]}, responses=[
            {"match": {"role": "coder", "attempt": 2}, "edits": [], "text": "I could not make a test for it."},
        ])
        await h.rt.start()
        n = h.gh.add_issue("Fix flaky test `tests/t.py::test_x`", body=flaky.marker_of("tests/t.py::test_x") + "\nfix it",
                           labels=("mifal:ready",)).number
        await h.run_to_idle()
        rec = h.record(n)
        coders = steps(rec, "Coder")
        assert len(coders) == 2 and coders[1].commit is None
        assert not steps(rec, "Repair Run tests") and not steps(rec, "Environment problem")
        assert steps(rec, "Run tests")[0].failure_category != "environment"
        assert rec.fix_proof.state == "not_proven" and rec.status != "waiting"
        await h.rt.stop()

    run(main())


def test_repair_leaves_no_changes_behind(tmp_path):
    async def main():
        h = harness(tmp_path, {"run-tests.sh": ["env"]})
        discarded: list[Path] = []
        real = h.git.discard_changes

        def spy(worktree):
            (worktree / "junk.txt").write_text("left by the repairer")
            discarded.append(worktree)
            return real(worktree)

        h.git.discard_changes = spy  # type: ignore[method-assign]
        await h.rt.start()
        h.issue()
        await h.run_to_idle()
        assert discarded and not (discarded[0] / "junk.txt").exists()
        await h.rt.stop()

    run(main())


def _repair_harness(tmp_path, learning):
    return harness(tmp_path, {"run-tests.sh": ["env", "pass"]}, responses=[
        {"match": {"role": "repairer"}, "structured": {
            "diagnosis_md": "pytest outside uv: the check script calls pytest directly but the project needs uv run pytest", "cause": "check_script", "fix": "check_command",
            "command": "uv run pytest", "verified": True, "learnings": [learning]}},
    ])


def test_repair_learnings_become_raw_brain_entries_and_wake_the_librarian(tmp_path, monkeypatch):
    from mifal import brain
    from mifal.runtime import executor as executor_mod

    woken = []
    monkeypatch.setattr(executor_mod.librarian, "schedule", lambda env, repo=None, mode="ingest": woken.append(repo))

    async def main():
        learning = {"title": "Run tests with uv", "body_md": "Use `uv run pytest`.", "destination": "claude_md"}
        h = _repair_harness(tmp_path, learning)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        env = h.rt._exec_env()
        vault = brain.Vault(brain.brain_dir(env.settings.brain_dir))
        entries = [e for e in vault.list_raw() if e.kind == "inbox"]
        assert [e.title for e in entries] == ["Run tests with uv"]
        body = entries[0].body_md
        assert "Use `uv run pytest`." in body and "destination: claude_md" in body
        assert f"ticket #{n}" in body and "run 1" in body and "repair-run-tests" in body and "check " in body
        # the retro (now awaited by run_to_idle) wakes the librarian too, for its digest
        assert entries[0].repo and woken and set(woken) == {entries[0].repo}
        assert not (h.project.mifal_dir / "knowledge").exists()  # the old inbox is gone
        await h.rt.stop()

    run(main())


def test_repair_learnings_are_dropped_without_a_repo_and_never_fail_the_run(tmp_path, monkeypatch):
    from mifal import brain
    from mifal.runtime import executor as executor_mod

    monkeypatch.setattr(executor_mod.librarian, "repo_name", lambda env: None)

    async def main():
        learning = {"title": "Run tests with uv", "body_md": "Use `uv run pytest`.", "destination": "claude_md"}
        h = _repair_harness(tmp_path, learning)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        vault = brain.Vault(brain.brain_dir(h.rt._exec_env().settings.brain_dir))
        assert [e for e in vault.list_raw() if e.kind == "inbox"] == []
        await h.rt.stop()

    run(main())


# --------------------------------------------------------------------------------------------
# worktree setup (§4)
# --------------------------------------------------------------------------------------------


def install_profile(h: Harness, command: str) -> None:
    set_profile(h, install=VerifiedCommand(kind="install", command=command, status="pass"))


def test_setup_runs_once_and_logs(tmp_path):
    async def main():
        h = harness(tmp_path)
        install_profile(h, "echo installing; echo done > .installed")
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert rec.setup.status == "pass" and rec.setup.exit_code == 0 and rec.setup.log == "setup.log"
        assert rec.setup.command.startswith("echo installing") and rec.setup.duration_ms is not None
        assert "installing" in (h.paths.run_dir(str(n), 1) / "setup.log").read_text()
        assert (h.paths.worktree(str(n)) / ".installed").is_file()
        marker = json.loads((h.paths.ticket_dir(str(n)) / "setup.json").read_text())
        assert marker["command"] == rec.setup.command and "fingerprint" in marker
        assert any(e["type"] == "setup.finished" for e in h.events(n))
        # same worktree, same fingerprint and command: a new run does not install again
        (h.paths.worktree(str(n)) / ".installed").unlink()
        h.rt.create_run("issue", str(n), await h.rt._fresh_issue(n), workflow_id="default")
        await h.rt.run_until_idle(30)
        again = h.record(n)
        assert again.seq == 2 and again.setup is None and not (h.paths.worktree(str(n)) / ".installed").exists()
        await h.rt.stop()

    run(main())


def test_setup_output_is_redacted(tmp_path):
    async def main():
        h = harness(tmp_path, runtime_settings={"env_allow": ["MY_HOST"]})
        (h.root / ".env").write_text("MY_HOST=internal.example.corp\n")
        install_profile(h, 'echo "host=$MY_HOST"')
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        log = (h.paths.run_dir(str(n), 1) / "setup.log").read_text()
        assert "internal.example.corp" not in log and "host=" in log
        await h.rt.stop()

    run(main())


def test_setup_failure_is_an_environment_problem_with_the_setup_target(tmp_path):
    async def main():
        h = harness(tmp_path)
        install_profile(h, "echo broken >&2; exit 3")
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "waiting" and rec.setup.status == "fail" and rec.setup.exit_code == 3
        assert rec.repairs == {SETUP_TARGET: 1}
        assert steps(rec, "Repair setup")[0].node_type == "repair"
        review = steps(rec, "Environment problem")[0]
        assert review.node_id == SETUP_TARGET and review.review.target == SETUP_TARGET
        assert rec.frontier  # the run has not started walking: it still waits at Start
        # the person fixes the install command and retries: setup re-runs (forced) and the run walks on
        install_profile(h, "echo fixed")
        await h.rt.answer_review(n, AnswerReviewRequest())
        await h.rt.run_until_idle(30)
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert rec.setup.status == "pass" and rec.setup.command == "echo fixed"
        await h.rt.stop()

    run(main())


def test_install_fix_by_the_repairer_reruns_setup_and_continues(tmp_path):
    async def main():
        h = harness(tmp_path, responses=[
            {"match": {"role": "repairer"}, "structured": {
                "diagnosis_md": "wrong installer: the project uses uv and the setup command called pip, which is not installed here", "cause": "setup", "fix": "install_command", "command": "echo fixed-install"}},
        ])
        install_profile(h, "exit 1")
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        assert rec.setup.status == "pass" and rec.setup.command == "echo fixed-install"
        assert repo_profile.load_profile(h.project).install.command == "echo fixed-install"
        repair = steps(rec, "Repair setup")[0]
        assert repair.repair.applied and not steps(rec, "Environment problem")
        await h.rt.stop()

    run(main())


# --------------------------------------------------------------------------------------------
# agent environment reaches the runner (§5, §8)
# --------------------------------------------------------------------------------------------


def test_agents_get_env_timeouts_and_read_dirs(tmp_path):
    async def main():
        h = harness(tmp_path, runtime_settings={"env_allow": ["MY_API_URL"]}, responses=[
            {"match": {"role": "coder"}, "text": "talked to https://api.internal.example/v1 ok"},
        ])
        (h.root / ".env").write_text("MY_API_URL=https://api.internal.example/v1\nOTHER=1\n")
        seen: list[AgentRequest] = []
        inner = h.agents

        class Spy:
            async def run(self, req, on_trace):
                seen.append(req)
                return await inner.run(req, on_trace)

        h.ports.agents = Spy()  # type: ignore[assignment]
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        req = seen[0]
        assert req.env["MY_API_URL"] == "https://api.internal.example/v1" and "OTHER" not in req.env
        assert int(req.env["BASH_DEFAULT_TIMEOUT_MS"]) >= 120_000
        assert int(req.env["BASH_MAX_TIMEOUT_MS"]) >= 600_000
        mem = [d for d in req.read_dirs if d.name == "memory"]
        assert mem and "projects" in mem[0].parts and any(d.name.startswith("claude-") for d in req.read_dirs)
        coder = next(r for r in seen if r.role == "coder")
        assert "Monitor" in coder.tools and "TaskOutput" in coder.tools
        assert "memory folder" in coder.system_prompt and "## Learnings" in coder.system_prompt
        # checks get the same allowed env plus MIFAL_*
        assert h.checks.calls[0].env["MY_API_URL"] == "https://api.internal.example/v1"
        # and every file the run writes has the value redacted
        coder_step = steps(rec, "Coder")[0]
        out = (h.paths.step_dir(str(n), 1, coder_step.id) / "output.md").read_text()
        assert "api.internal.example" not in out and "«redacted»" in out
        await h.rt.stop()

    run(main())


# --------------------------------------------------------------------------------------------
# explore pipeline (§2) and re-verify
# --------------------------------------------------------------------------------------------


def explore_repo(h: Harness) -> None:
    from engine_stubs import sh

    (h.root / "package.json").write_text('{"scripts": {"test": "echo tests-ok", "lint": "echo lint-ok"}}')
    sh("git", "add", "-A", cwd=h.root)
    sh("git", "commit", "-m", "package.json", cwd=h.root)
    sh("git", "push", "origin", "main", cwd=h.root)


def test_explore_pipeline_full_and_verify_modes(tmp_path):
    async def main():
        h = harness(tmp_path)
        explore_repo(h)
        await h.rt.start()
        summary = await h.rt.start_explore()
        await h.rt.run_until_idle(60)
        rec = h.rt.index.load("explore", summary.seq)
        assert rec.status == "succeeded", rec.error
        assert rec.explore_mode == "full" and [s.id for s in rec.steps] == ["01-explore", "02-verify", "03-materialize"]
        assert rec.steps[0].role == "explorer" and rec.steps[1].node_name == "Verify"
        assert rec.base_branch == "main" and rec.base_sha
        assert rec.explore.workflow_id and rec.explore.profile_status
        verify_json = json.loads((h.paths.step_dir("explore", rec.seq, "02-verify") / "verify.json").read_text())
        assert {v["kind"] for v in verify_json} >= {"install", "test", "lint"}
        prof = repo_profile.load_profile(h.project)
        assert prof is not None and prof.install is not None and prof.commands["test"].check_path
        assert not h.paths.worktree("explore").exists()  # the throwaway worktree is gone
        # the explorer's cwd was the throwaway worktree, never the main checkout
        prompt = (h.paths.step_dir("explore", rec.seq, "01-explore") / "prompt.md").read_text()
        assert prompt

        second = await h.rt.start_explore(mode="verify")
        await h.rt.run_until_idle(60)
        v = h.rt.index.load("explore", second.seq)
        assert v.status == "succeeded", v.error
        assert v.explore_mode == "verify" and v.explore.workflow_id is None and v.explore.profile_status
        await h.rt.stop()

    run(main())


def test_explorer_runs_in_the_detached_worktree_with_the_new_tools(tmp_path):
    async def main():
        h = harness(tmp_path)
        explore_repo(h)
        seen: list[AgentRequest] = []
        inner = h.agents

        class Spy:
            async def run(self, req, on_trace):
                seen.append(req)
                return await inner.run(req, on_trace)

        h.ports.agents = Spy()  # type: ignore[assignment]
        await h.rt.start()
        await h.rt.start_explore()
        await h.rt.run_until_idle(60)
        req = seen[0]
        assert req.role == "explorer" and req.cwd == h.paths.worktree("explore")
        assert "Bash" in req.tools and "Monitor" in req.tools and "Edit" not in req.tools
        assert "BASH_DEFAULT_TIMEOUT_MS" in req.env and "## Learnings" in req.system_prompt
        await h.rt.stop()

    run(main())


def test_observer_forwards_the_explore_mode(tmp_path):
    async def main():
        from mifal.runtime.requests import take_requests

        h = harness(tmp_path)
        await h.rt.start()
        other = h.make_runtime()
        other._baseline = StubBaseline()
        await other.start()  # an observer: the first runtime owns the lock
        assert other._external is not None
        await other.start_explore(mode="verify")
        reqs = take_requests(h.paths)
        assert [r.action for r in reqs] == ["explore"] and (reqs[0].payload or {}).get("mode") == "verify"
        await other.stop()
        await h.rt.stop()

    run(main())


def test_maybe_reverify_follows_the_fingerprint(tmp_path):
    async def main():
        h = harness(tmp_path)
        await h.rt.start()
        assert await h.rt.maybe_reverify(False) is None  # no profile: never automatic
        globs = repo_profile.setup_globs(None)
        current = repo_profile.setup_fingerprint(h.git, "origin/main", globs)
        set_profile(h, setup_fingerprint=current)
        assert await h.rt.maybe_reverify(True) is None  # unchanged
        set_profile(h, setup_fingerprint="stale")
        started = await h.rt.maybe_reverify(False)
        assert started is not None and started.kind == "explore"
        rec = h.rt.index.load("explore", started.seq)
        assert rec.explore_mode == "verify"
        again = await h.rt.maybe_reverify(True)  # one is already active
        assert again is None
        await h.rt.stop()

    run(main())


def test_issue_run_start_calls_reverify_after_the_fetch(tmp_path):
    async def main():
        h = harness(tmp_path)
        calls: list[bool] = []
        original = h.rt.maybe_reverify

        async def spy(git_fetched: bool = False):
            calls.append(git_fetched)
            return await original(git_fetched)

        h.rt.maybe_reverify = spy  # type: ignore[method-assign]
        await h.rt.start()
        h.issue()
        await h.run_to_idle()
        assert calls == [True]
        await h.rt.stop()

    run(main())


# --------------------------------------------------------------------------------------------
# retro, recovery
# --------------------------------------------------------------------------------------------


def test_retro_is_scheduled_after_finish_and_never_breaks_a_run(tmp_path, monkeypatch):
    async def main():
        scheduled: list[tuple[str, str]] = []

        def schedule(executor):
            scheduled.append((executor.record.ticket, executor.record.status))
            if executor.record.status == "failed":
                raise RuntimeError("retro exploded")

        monkeypatch.setattr(retro, "schedule", schedule)
        h = harness(tmp_path, {"run-tests.sh": ["pass"]})
        await h.rt.start()
        ok = h.issue()
        await h.run_to_idle()
        assert scheduled == [(str(ok), "succeeded")]
        bad = harness(tmp_path / "b", responses=[{"match": {"role": "coder"}, "error": "boom"}])
        await bad.rt.start()
        n = bad.issue()
        await bad.run_to_idle()
        assert bad.record(n).status == "failed" and scheduled[-1] == (str(n), "failed")  # raised, run still ended cleanly
        # cancelled runs and explore runs are never retro'd
        scheduled.clear()
        await bad.rt.start_explore()
        await bad.rt.run_until_idle(60)
        assert scheduled == []
        await h.rt.stop()
        await bad.rt.stop()

    run(main())


def _step(index: int, node_id: str, node_type: str, **kw: Any) -> StepRecord:
    return StepRecord(
        id=f"{index:02d}-x", index=index, node_id=node_id, node_type=node_type, node_name=node_id, status="succeeded", **kw,  # type: ignore[arg-type]
    )


def test_resume_tolerates_repair_steps_and_synthetic_node_ids(tmp_path):
    h = harness(tmp_path)
    graph = h.rt.store.latest("default").graph
    check = _step(4, "n_tests", "check", outcome="fail", failure_category="environment", parents=["03-x"])
    repair = _step(5, "n_tests", "repair", outcome="done", parents=["04-x"])
    setup_review = _step(6, SETUP_TARGET, "review", outcome="answered")
    failed = _step(7, "n_tests", "check")
    failed.status, failed.error = "failed", RunError(reason="step_error", message="x", step="07-x")
    old = RunRecord(
        ticket="1", seq=1, kind="issue", created_at="2026-01-01T00:00:00+00:00",
        steps=[_step(1, "n_start", "start", outcome="done"), _step(2, "n_plan", "agent", outcome="done", parents=["01-x"]),
               _step(3, "n_code", "agent", outcome="done", parents=["02-x"]), check, repair, setup_review, failed],
    )
    old.error = None
    plan = plan_resume(old, graph)
    assert plan.failed.index == 7
    # the environment-failed check never traversed its fail edge, so no Coder activation comes from it
    assert all(a.node_id != "n_code" or a.via_edge != "e_tests_code" for a in plan.frontier)
    assert [a.node_id for a in plan.frontier].count("n_tests") >= 1


def test_resume_after_timed_out_checks_runs_the_check_once(tmp_path):
    """Run #26: two checks timed out (not copied), Coders changed nothing, a repair fixed nothing. Resuming from the
    environment review re-ran the test check once per edge that ever led into it (5 at once). It must run once."""
    h = harness(tmp_path)
    graph = h.rt.store.latest("default").graph
    timeout = RunError(reason="limit:check_timeout", message="timeout after 600s", step="x")
    netfirst = _step(2, "n_net_first", "check", outcome="pass", parents=["02-x"])  # #693: the step between the Planner and the Coder
    netfirst.id = "02n-x"
    coder = _step(3, "n_code", "agent", outcome="done", parents=["02n-x"], role="coder", commit="abc")
    lint = _step(4, "n_lint", "check", outcome="pass", parents=["03-x"])
    typecheck = _step(5, "n_typecheck", "check", outcome="pass", parents=["04-x"])
    check1 = _step(6, "n_tests", "check", outcome="fail", failure_category="environment", parents=["05-x"], error=timeout)
    check1.status = "failed"
    idle1 = _step(7, "n_code", "agent", outcome="done", parents=["06-x"], role="coder", via_edge="e_tests_code")
    repair = _step(8, "n_tests", "repair", outcome="done", parents=["06-x"])
    answered = _step(9, "n_tests", "review", outcome="answered", parents=["06-x"],
                     review=StepReview(kind="environment", target="n_tests"))
    check2 = _step(10, "n_tests", "check", outcome="fail", failure_category="environment", parents=["09-x"], error=timeout)
    check2.status = "failed"
    idle2 = _step(11, "n_code", "agent", outcome="done", parents=["10-x"], role="coder", via_edge="e_tests_code")
    waiting = _step(12, "n_tests", "review", parents=["10-x"], review=StepReview(kind="environment", target="n_tests"))
    waiting.status = "cancelled"
    old = RunRecord(
        ticket="1", seq=1, kind="issue", created_at="2026-01-01T00:00:00+00:00",
        steps=[_step(1, "n_start", "start", outcome="done"), _step(2, "n_plan", "agent", outcome="done", parents=["01-x"]), netfirst,
               coder, lint, typecheck, check1, idle1, repair, answered, check2, idle2, waiting],
        error=RunError(reason="cancelled", message="Cancelled", step="12-x"),
    )
    plan = plan_resume(old, graph)
    assert plan.failed.id == "12-x"
    assert [(a.node_id, a.parents) for a in plan.frontier] == [("n_tests", ["10-x"])]


def test_resume_after_an_applied_repair_reruns_the_check_once(tmp_path):
    h = harness(tmp_path)
    graph = h.rt.store.latest("default").graph
    netfirst = _step(2, "n_net_first", "check", outcome="pass", parents=["02-x"])  # #693: the step between the Planner and the Coder
    netfirst.id = "02n-x"
    lint = _step(4, "n_lint", "check", outcome="pass", parents=["03-x"])
    typecheck = _step(5, "n_typecheck", "check", outcome="pass", parents=["04-x"])
    check = _step(6, "n_tests", "check", outcome="fail", failure_category="environment", parents=["05-x"])
    repair = _step(7, "n_tests", "repair", outcome="done", parents=["06-x"],
                   repair=RepairRecord(target="n_tests", applied=True))
    rerun = _step(8, "n_tests", "check", parents=["07-x"])
    rerun.status = "interrupted"
    old = RunRecord(
        ticket="1", seq=1, kind="issue", created_at="2026-01-01T00:00:00+00:00",
        steps=[_step(1, "n_start", "start", outcome="done"), _step(2, "n_plan", "agent", outcome="done", parents=["01-x"]), netfirst,
               _step(3, "n_code", "agent", outcome="done", parents=["02n-x"], role="coder", commit="abc"),
               lint, typecheck, check, repair, rerun],
    )
    plan = plan_resume(old, graph)
    assert plan.failed.id == "08-x"
    assert [(a.node_id, a.parents) for a in plan.frontier] == [("n_tests", ["07-x"])]
