"""The merge stage (real git, fake GitHub): rebase on conflict, targeted tests, force-push, wait for checks, merge."""

from __future__ import annotations

import asyncio
import json
import subprocess
import time
from pathlib import Path

import pytest
from api_helpers import R, ctx_of
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_verified_sha import write_verified
from test_merge_manager import (  # noqa: F401  (fixtures)
    board_card, coder_step, fake, merge, merge_all, merge_manager, merge_on, merge_started, seed, seed_with_steps, state_of,
    wait_for_stages,
)

from mifal import merge_stage, merge_tests_default
from mifal.profile import save_profile
from mifal.runtime.checks_runner import ShellResult
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.ports import AgentResult
from mifal.schemas import MergeOutcome, RepoProfile, RunRecord, VerifiedCommand

PYTEST = "python -m pytest -q"
NOT_PERF = ' -m "not perf"'  # targeted commands deselect the perf tests (docs/ci.md)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def conflicting_pr(live, number: int, level: str = "low", readme: str = "# demo\nthe old line\n") -> int:
    """A PR whose branch changes README.md, `feature.py` and its test, while main changed the same line of README.md: it
    conflicts, and only the Coder can say what the line should be. With `readme="# demo\\n"` both sides only add a line."""
    pr = seed(live, number, level)
    root = ctx_of(live).project.root
    branch = f"mifal/issue-{number}"
    (root / "tests").mkdir(exist_ok=True)
    (root / "tests" / "test_unrelated.py").write_text("def test_unrelated():\n    pass\n")
    (root / "README.md").write_text(readme)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "an unrelated test")
    git(root, "push", "-q", "origin", "main")
    git(root, "checkout", "-q", "-b", branch)
    (root / "README.md").write_text("# demo\nfrom the branch\n")
    (root / "feature.py").write_text("VALUE = 1\n")
    (root / "tests").mkdir(exist_ok=True)
    (root / "tests" / "test_feature.py").write_text("import feature\n\n\ndef test_it():\n    assert feature.VALUE\n")
    (root / "tests" / "test_other.py").write_text("def test_other():\n    pass\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "branch work")
    git(root, "push", "-q", "origin", branch)
    git(root, "checkout", "-q", "main")
    (root / "README.md").write_text("# demo\nfrom main\n")
    git(root, "commit", "-q", "-am", "main moved")
    git(root, "push", "-q", "origin", "main")
    with fake(live)._mutate() as s:
        s.conflicts.append(pr)
    return pr


class Resolver:
    """A Coder stand-in: writes `content` into README.md and stages it (or does nothing)."""

    def __init__(self, content: str | None) -> None:
        self.content = content
        self.requests: list = []

    async def run(self, req, on_trace) -> AgentResult:
        if req.role != "coder":  # the background triage of an issue added by the test also asks the agent port
            return AgentResult(status="error", text="", error="not a merge request", cost_usd=0.0)
        self.requests.append(req)
        if self.content is not None:
            (req.cwd / "README.md").write_text(self.content)
            git(req.cwd, "add", "README.md")
        return AgentResult(status="ok", text="resolved", cost_usd=0.01)


@pytest.fixture
def stage_env(live, monkeypatch):
    """Fast polls, the repo's test command in the profile, and a recorder in place of the real shell."""
    monkeypatch.setattr(merge_manager, "_WAIT_INTERVAL_S", 0.02)
    ctx = ctx_of(live)
    save_profile(ctx.project, RepoProfile(status="verified", commands={
        "test": VerifiedCommand(kind="test", command=PYTEST, status="pass")}))
    ran: list[tuple[str, Path]] = []
    result = {"exit": 0, "output": "1 passed"}

    async def shell(command, *, cwd, env, timeout_s, cap=0):
        ran.append((command, cwd))
        return ShellResult(result["exit"], result["output"])

    monkeypatch.setattr(merge_stage, "run_shell", shell)
    rt = ctx.runtime

    original_push = rt.ports.git.push

    def push(worktree, branch, force_with_lease=True):  # GitHub would now see the rebased branch as mergeable
        pushes.append((branch, force_with_lease))
        original_push(worktree, branch, force_with_lease)
        pr = next(p for p in fake(live).list_prs(state="open") if p.head == branch)
        with fake(live)._mutate() as s:
            if pr.number in s.conflicts:
                s.conflicts.remove(pr.number)
        fake(live).set_head_sha(pr.number, git(worktree, "rev-parse", "HEAD"))

    pushes: list[tuple[str, bool]] = []
    monkeypatch.setattr(rt.ports.git, "push", push)
    return ran, result, pushes


class _StageAgentsOnly:
    """Routes the stage's Coder requests to the stand-in; the sync's background triage (a Haiku suggestion for each new
    issue) gets an error, so it neither lands in the stand-in's `requests` nor lets it write into the repo."""

    def __init__(self, resolver) -> None:
        self.resolver = resolver

    async def run(self, req, on_trace) -> AgentResult:
        if req.role == "triager":
            return AgentResult(status="error", error="no triage in this test")
        return await self.resolver.run(req, on_trace)


def set_resolver(live, resolver: Resolver) -> None:
    ctx_of(live).runtime.ports.agents = _StageAgentsOnly(resolver)


def stage(live, number: int) -> dict:
    return merge_manager.stage_records(ctx_of(live).engine)[number]


def test_a_conflict_is_rebased_tested_force_pushed_and_merged(live, stage_env):
    ran, _, pushes = stage_env
    pr = conflicting_pr(live, 301)
    root = ctx_of(live).project.root
    resolver = Resolver("# demo\nfrom main\nfrom the branch\n")
    set_resolver(live, resolver)
    old_tip = git(root, "rev-parse", "origin/mifal/issue-301")

    assert merge(live, 301) == {301: "merged"}

    assert state_of(live, pr) == "merged"
    assert [s["name"] for s in stage(live, 301)["steps"]] == [
        "Rebase", "Resolve conflict (Coder)", "Local checks", "Tests", "Push", "Checks", "Merge"]
    assert len(resolver.requests) == 1 and resolver.requests[0].role == "coder"
    assert "README.md" in resolver.requests[0].prompt
    assert f"## Time limit\n\nThis step has {resolver.requests[0].timeout_s // 60} minutes." in resolver.requests[0].prompt  # #1392
    # only the tests of the PR's files (test_feature.py imports feature.py; test_other.py is itself changed), not the
    # whole suite: test_unrelated.py stays out
    assert [c for c, _ in ran] == [f"{PYTEST} tests/test_feature.py tests/test_other.py{NOT_PERF}"]
    # pushed with a lease; the branch on origin is main plus the branch's commit
    assert pushes == [("mifal/issue-301", True)]
    git(root, "fetch", "-q", "origin")
    new_tip = git(root, "rev-parse", "origin/mifal/issue-301")
    assert new_tip != old_tip
    assert git(root, "merge-base", "origin/main", new_tip) == git(root, "rev-parse", "origin/main")
    assert board_card(live, 301)["merge_state"] == "merged"


def test_merge_tests_ci_skips_the_tests_step_after_a_rebase_and_merges_the_pushed_head(live, stage_env):
    from mifal.schemas import RepoSettings
    from mifal.settings import save_repo_settings

    ran, _, pushes = stage_env
    save_repo_settings(ctx_of(live).project, RepoSettings(merge_tests="ci"))
    pr = conflicting_pr(live, 360)
    root = ctx_of(live).project.root
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))

    assert merge(live, 360) == {360: "merged"}

    assert ran == []  # no test command runs
    rec = stage(live, 360)
    assert [s["name"] for s in rec["steps"]] == ["Rebase", "Resolve conflict (Coder)", "Local checks", "Tests", "Push", "Checks", "Merge"]
    tests_step = next(s for s in rec["steps"] if s["name"] == "Tests")
    assert tests_step["status"] == "skipped" and tests_step["detail"] == merge_stage.TESTS_IN_CI
    assert pushes == [("mifal/issue-360", True)]
    git(root, "fetch", "-q", "origin")
    assert state_of(live, pr) == "merged"
    assert fake(live).get_pr(pr).head_sha == git(root, "rev-parse", "origin/mifal/issue-360")


def test_a_work_pr_of_an_autonomous_umbrella_runs_its_tests_after_a_rebase_even_with_merge_tests_ci(
        live, stage_env, monkeypatch):
    """#1526: nothing else tests a work ticket before the gate, so `merge_tests: ci` does not apply, and the Checks step
    says GitHub's checks were not waited for."""
    from mifal.schemas import RepoSettings
    from mifal.settings import save_repo_settings

    ran, _, _ = stage_env
    save_repo_settings(ctx_of(live).project, RepoSettings(merge_tests="ci"))
    monkeypatch.setattr(merge_stage.MergeStage, "_no_wait", lambda self: True)
    pr = conflicting_pr(live, 361)
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))

    assert merge(live, 361) == {361: "merged"}

    assert [c for c, _ in ran] == [f"{PYTEST} tests/test_feature.py tests/test_other.py{NOT_PERF}"]
    steps = {s["name"]: s for s in stage(live, 361)["steps"]}
    assert steps["Tests"]["status"] == "succeeded"
    assert steps["Checks"]["status"] == "succeeded" and steps["Checks"]["detail"] == merge_stage.NOT_WAITED
    assert state_of(live, pr) == "merged"


def _make_test_profile(live) -> None:
    save_profile(ctx_of(live).project, RepoProfile(status="verified", commands={
        "test": VerifiedCommand(kind="test", command="make test", status="pass")}))


def test_a_work_pr_runs_the_whole_command_after_a_rebase_when_it_cannot_be_narrowed(live, stage_env, monkeypatch):
    """#1526: `make test` cannot be narrowed. For another PR GitHub runs the rest; a work PR merges without GitHub's
    checks, so the whole command runs here, and the step does not say GitHub decides."""
    ran, _, _ = stage_env
    _make_test_profile(live)
    monkeypatch.setattr(merge_stage.MergeStage, "_no_wait", lambda self: True)
    pr = conflicting_pr(live, 362)
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))

    assert merge(live, 362) == {362: "merged"}

    assert [c for c, _ in ran] == ["make test"]
    tests_step = next(s for s in stage(live, 362)["steps"] if s["name"] == "Tests")
    assert tests_step["status"] == "succeeded"
    assert "GitHub" not in tests_step["detail"] and "CI decides" not in tests_step["detail"]
    assert state_of(live, pr) == "merged"


def test_a_pr_that_is_not_a_work_pr_still_skips_a_command_that_cannot_be_narrowed(live, stage_env):
    ran, _, _ = stage_env
    _make_test_profile(live)
    conflicting_pr(live, 363)
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))

    assert merge(live, 363) == {363: "merged"}

    assert ran == []
    tests_step = next(s for s in stage(live, 363)["steps"] if s["name"] == "Tests")
    assert tests_step["status"] == "skipped" and "GitHub" in tests_step["detail"]


def test_a_work_pr_runs_the_listed_command_of_a_file_it_changed_after_a_rebase(live, stage_env, monkeypatch):
    """#1526: the umbrella's `tests` list: a changed file that matches runs its command, then the picked tests run."""
    from mifal.runtime import integration

    ran, _, _ = stage_env
    monkeypatch.setattr(merge_stage.MergeStage, "_no_wait", lambda self: True)
    monkeypatch.setattr(integration, "autonomous_umbrella", lambda engine, ticket: 1)
    monkeypatch.setattr(integration, "test_list", lambda engine, umbrella: [(["feature.py"], "make feature-check")])
    conflicting_pr(live, 364)
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))

    assert merge(live, 364) == {364: "merged"}

    assert [c for c, _ in ran] == ["(make feature-check)", f"{PYTEST} tests/test_feature.py tests/test_other.py{NOT_PERF}"]
    tests_step = next(s for s in stage(live, 364)["steps"] if s["name"] == "Tests")
    assert tests_step["status"] == "succeeded" and "1 listed command(s)" in tests_step["detail"]


def test_the_stage_does_not_wait_only_for_a_work_pr_into_an_autonomous_umbrella(tmp_path):
    from types import SimpleNamespace

    from test_autonomous_steps import work_ticket
    from test_stacked_runs import make as stacked_make

    async def main() -> None:
        h = stacked_make(tmp_path, stack=False)
        sub = await work_ticket(h)
        branch = f"mifal/umbrella-{1}"

        def no_wait(number: int, base: str) -> bool:
            stage = SimpleNamespace(req=SimpleNamespace(number=number, base=base), engine=h.engine)
            return merge_stage.MergeStage._no_wait(stage)  # type: ignore[arg-type]

        assert no_wait(sub, branch)
        assert not no_wait(sub, "main")  # the final PR goes to the base branch
        assert not no_wait(1, branch)  # the umbrella's own ticket
        await h.rt.stop()

    asyncio.run(main())


def test_an_invalid_merge_tests_value_is_rejected_and_a_valid_one_saves(live):
    resp = live.put(f"{R}/settings", json={"merge_tests": "bogus"})
    assert resp.status_code == 422
    ok = live.put(f"{R}/settings", json={"merge_tests": "ci"})
    assert ok.status_code == 200
    assert live.get(f"{R}/settings").json()["overrides"]["merge_tests"] == "ci"


def test_lines_that_both_sides_added_are_kept_without_a_coder_and_the_checks_run(live, stage_env):
    ran = stage_env[0]
    resolver = Resolver("# demo\nnobody asked me\n")
    set_resolver(live, resolver)
    conflicting_pr(live, 313, readme="# demo\n")
    assert merge(live, 313) == {313: "merged"}
    root = ctx_of(live).project.root
    git(root, "fetch", "-q", "origin")
    assert git(root, "show", "origin/mifal/issue-313:README.md") == "# demo\nfrom main\nfrom the branch"
    assert resolver.requests == [] and len(ran) == 1  # no Coder; the tests ran on the result
    assert [s["name"] for s in stage(live, 313)["steps"]] == ["Rebase", "Local checks", "Tests", "Push", "Checks", "Merge"]


def test_an_unresolved_conflict_fails_the_stage_and_aborts_the_rebase(live, stage_env, monkeypatch):
    ran, _, pushes = stage_env
    monkeypatch.setattr(merge_stage, "MAX_RESOLVE_ROUNDS", 2)
    pr = conflicting_pr(live, 302)
    root = ctx_of(live).project.root
    resolver = Resolver(None)  # the Coder leaves the markers in place
    set_resolver(live, resolver)
    tip = git(root, "rev-parse", "origin/mifal/issue-302")

    assert merge(live, 302) == {302: "merge_failed"}

    assert state_of(live, pr) == "open" and not any(c.startswith("merge_pr") for c in fake(live).state.calls)
    assert len(resolver.requests) == 2 and ran == [] and pushes == []
    rec = stage(live, 302)
    assert rec["status"] == "failed" and rec["category"] == "conflict" and "README.md" in rec["detail"]
    card = board_card(live, 302)
    assert card["merge_state"] == "merge_failed" and "README.md" in card["merge_detail"]
    assert rec["summary"].startswith("Conflict in") and card["merge_summary"] == rec["summary"]
    assert card["merge_run_seq"] == rec["run_seq"]
    assert any("could not merge" in b and "Resolve it by hand" in b for b in fake(live).comment_bodies(302))
    wt = ctx_of(live).runtime.paths.worktree("302")
    assert not (Path(git(wt, "rev-parse", "--git-path", "rebase-merge"))).exists()  # no rebase left in progress
    assert git(root, "rev-parse", "origin/mifal/issue-302") == tip


def test_failing_targeted_tests_block_the_merge_and_the_push(live, stage_env):
    ran, result, pushes = stage_env
    result.update(exit=1, output="FAILED tests/test_feature.py::test_it - assert 0")
    pr = conflicting_pr(live, 303)
    set_resolver(live, Resolver("# demo\nresolved\n"))

    assert merge(live, 303) == {303: "merge_failed"}

    assert state_of(live, pr) == "open" and pushes == []
    rec = stage(live, 303)
    assert rec["category"] == "tests" and "test_feature.py::test_it" in rec["detail"]
    assert [s["status"] for s in rec["steps"] if s["name"] == "Tests"] == ["failed"]
    assert "test_feature.py::test_it" in board_card(live, 303)["merge_detail"]
    assert any("tests for the changed files failed" in b for b in fake(live).comment_bodies(303))
    # the worktree is back on the PR head, not left on the rebased, unpushed commits
    wt = ctx_of(live).runtime.paths.worktree("303")
    assert git(wt, "rev-parse", "HEAD") == git(wt, "rev-parse", "origin/mifal/issue-303")

    # pressing merge again retries: it gets past the rebase step and merges once the tests pass
    result.update(exit=0, output="1 passed")
    set_resolver(live, Resolver("# demo\nresolved\n"))
    assert merge(live, 303) == {303: "merged"}
    assert state_of(live, pr) == "merged" and len(pushes) == 1


def test_a_pr_with_no_mapped_tests_skips_them(live, stage_env):
    ran, _, pushes = stage_env
    pr = conflicting_pr(live, 304)
    root = ctx_of(live).project.root
    # a branch that only touches README.md: nothing imports it
    git(root, "checkout", "-q", "mifal/issue-304")
    git(root, "rm", "-q", "feature.py", "tests/test_feature.py", "tests/test_other.py")
    git(root, "commit", "-q", "-m", "only the readme")
    git(root, "push", "-q", "origin", "mifal/issue-304")
    git(root, "checkout", "-q", "main")
    fake(live).set_head_sha(pr, git(root, "rev-parse", "mifal/issue-304"))
    set_resolver(live, Resolver("# demo\nmerged readme\n"))

    assert merge(live, 304) == {304: "merged"}

    assert ran == [] and len(pushes) == 1
    tests_step = next(s for s in stage(live, 304)["steps"] if s["name"] == "Tests")
    assert tests_step["status"] == "skipped" and tests_step["detail"] == "No test files changed or mapped; CI decides"


def test_a_marked_task_merges_through_the_stage(live, stage_env):
    pr = seed(live, 305, "medium")  # needs a person's mark
    engine = ctx_of(live).engine
    head = fake(live).get_pr(pr).head_sha
    merge_manager._write_mark(engine, 305, {"pr": pr, "sha": head, "run": 1})
    assert merge_started(live, 305) == {305: "merging"}
    wait_for_stages(live)
    assert state_of(live, pr) == "merged"


def test_conflicts_resolved_by_the_coder_withdraw_the_review_mark(live, stage_env):
    pr = conflicting_pr(live, 306, "medium")
    engine = ctx_of(live).engine
    head = fake(live).get_pr(pr).head_sha
    merge_manager._write_mark(engine, 306, {"pr": pr, "sha": head, "run": 1})
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))
    assert merge_started(live, 306) == {306: "merging"}
    wait_for_stages(live)
    assert board_card(live, 306)["merge_state"] == "merge_failed"
    assert stage(live, 306)["category"] == "review"
    assert merge_manager.review_marks(engine).get(306) is None  # a person has not seen the Coder's edits


def test_the_stage_cannot_start_without_the_runtime(live):
    request = merge_stage.StageRequest(number=1, pr=1, workflow_id="default", run_seq=1, level="low", author=None,
                                       head="x")
    rt = ctx_of(live).runtime
    rt._started = False
    try:
        assert rt.queue_merge_stage(request) is False
    finally:
        rt._started = True


def test_stages_left_running_by_a_stopped_server_are_marked_failed(live):
    engine = ctx_of(live).engine
    merge_manager.write_stage(engine, 77, {"status": "running", "pr": 5, "head": "x", "detail": "", "steps": []})
    assert merge_manager.interrupt_stages(engine) == [77]
    assert merge_manager.stage_records(engine)[77]["status"] == "failed"
    assert merge_manager.merge_states(engine)[77] == "merge_failed"
    assert merge_manager.stage_records(engine)[77]["summary"] == "Interrupted by a restart"


def test_clear_merge_state_drops_the_card_state_but_not_the_stage_files(live):
    engine, paths = ctx_of(live).engine, RuntimePaths(ctx_of(live).project)
    record = {"status": "failed", "pr": 5, "head": "x", "detail": "d", "steps": [], "n": 1, "run_seq": 1}
    merge_manager.write_stage(engine, 78, record)
    merge_manager.write_stage_file(paths, "78", 1, record)
    merge_manager.remember_outcomes(engine, [MergeOutcome(number=78, pr=5, outcome="merge_failed", detail="d")])
    merge_manager.clear_merge_state(engine, 78)
    assert 78 not in merge_manager.merge_states(engine) and 78 not in merge_manager.stage_records(engine)
    assert [s.n for s in merge_manager.list_stages(paths, "78")] == [1]  # the old run's page keeps it


def test_clear_merge_state_keeps_a_merged_pr(live):
    engine = ctx_of(live).engine
    merge_manager.remember_outcomes(engine, [MergeOutcome(number=79, pr=5, outcome="merged", detail="")])
    merge_manager.clear_merge_state(engine, 79)
    assert merge_manager.merge_states(engine)[79] == "merged"


def stage_files(live, number: int) -> list[merge_stage.mm.MergeStageRecord]:
    return merge_manager.list_stages(RuntimePaths(ctx_of(live).project), str(number))


def test_every_stage_is_kept_in_a_file_with_timed_steps_cost_and_the_conflict_rounds(live, stage_env):
    conflicting_pr(live, 311)
    resolver = Resolver("# demo\nfrom main\nfrom the branch\n")
    set_resolver(live, resolver)
    assert merge(live, 311) == {311: "merged"}

    [rec] = stage_files(live, 311)
    assert rec.n == 1 and rec.status == "succeeded" and rec.pr and rec.head and rec.run_seq == 1
    assert rec.started_at and rec.finished_at and rec.finished_at >= rec.started_at
    assert rec.cost_usd == pytest.approx(0.01) and rec.resolve_dirs == ["merge/resolve-1"]
    assert [s.name for s in rec.steps] == ["Rebase", "Resolve conflict (Coder)", "Local checks", "Tests", "Push", "Checks", "Merge"]
    assert all(s.started_at and s.finished_at and s.status == "succeeded" for s in rec.steps)
    assert stage(live, 311)["n"] == 1  # the board's latest-stage view points at the file
    assert (RuntimePaths(ctx_of(live).project).merge_dir("311") / "resolve-1").is_dir()


def test_a_retry_keeps_the_failed_stage_next_to_the_new_one(live, stage_env):
    conflicting_pr(live, 312)
    set_resolver(live, Resolver(None))  # the Coder resolves nothing: the stage fails
    assert merge(live, 312) == {312: "merge_failed"}
    [first] = stage_files(live, 312)
    assert first.status == "failed" and first.category == "conflict" and first.finished_at
    assert all(s.status != "running" and s.finished_at for s in first.steps)

    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))
    assert merge(live, 312) == {312: "merged"}
    one, two = stage_files(live, 312)
    assert (one.n, one.status, two.n, two.status) == (1, "failed", 2, "succeeded")
    assert stage(live, 312)["n"] == 2 and stage(live, 312)["status"] == "succeeded"


def test_an_interrupted_stage_is_closed_in_its_file_too(live):
    ctx = ctx_of(live)
    paths = RuntimePaths(ctx.project)
    record = {"status": "running", "pr": 5, "head": "x", "detail": "", "n": 1, "started_at": "2026-06-01T10:00:00+00:00",
              "steps": [{"name": "Rebase", "status": "succeeded", "detail": "", "started_at": "2026-06-01T10:00:00+00:00",
                         "finished_at": "2026-06-01T10:00:01+00:00"},
                        {"name": "Checks", "status": "running", "detail": "", "started_at": "2026-06-01T10:00:01+00:00",
                         "finished_at": None}]}
    merge_manager.write_stage(ctx.engine, 78, record)
    merge_manager.write_stage_file(paths, "78", 1, record)
    assert merge_manager.interrupt_stages(ctx.engine, paths) == [78]
    [rec] = merge_manager.list_stages(paths, "78")
    assert rec.status == "failed" and rec.category == "error" and rec.cause == "restart" and rec.finished_at
    assert [(s.status, bool(s.finished_at)) for s in rec.steps] == [("succeeded", True), ("failed", True)]


def test_start_up_recovery_aborts_a_rebase_the_interrupted_stage_left(live, tmp_path):
    rt = ctx_of(live).runtime
    wt = RuntimePaths(ctx_of(live).project).worktree("92")
    wt.mkdir(parents=True)
    git(wt, "init", "-q", "-b", "main")
    git(wt, "config", "user.email", "t@example.com")
    git(wt, "config", "user.name", "t")
    (wt / "f.txt").write_text("base\n")
    git(wt, "add", "-A")
    git(wt, "commit", "-q", "-m", "base")
    git(wt, "checkout", "-q", "-b", "feature")
    (wt / "f.txt").write_text("feature\n")
    git(wt, "commit", "-q", "-am", "feature")
    git(wt, "checkout", "-q", "main")
    (wt / "f.txt").write_text("main\n")
    git(wt, "commit", "-q", "-am", "main")
    git(wt, "checkout", "-q", "feature")
    assert subprocess.run(["git", "rebase", "main"], cwd=wt, capture_output=True).returncode != 0
    assert (wt / ".git" / "rebase-merge").exists()

    rt._abort_interrupted_rebases([92, 93])  # 93 has no worktree: skipped

    assert not (wt / ".git" / "rebase-merge").exists() and not (wt / ".git" / "rebase-apply").exists()
    assert git(wt, "status", "--porcelain") == "" and git(wt, "branch", "--show-current") == "feature"


def test_an_unreadable_stage_file_is_skipped(live):
    paths = RuntimePaths(ctx_of(live).project)
    merge_manager.write_stage_file(paths, "79", 1, {"status": "failed", "pr": 5})
    (paths.merge_stages_dir("79") / "2.json").write_text("{not json")
    assert [s.n for s in merge_manager.list_stages(paths, "79")] == [1]
    assert merge_manager.next_stage_number(paths, "79") == 3


def verified_of(live, number: int) -> str | None:
    path = RuntimePaths(ctx_of(live).project).run_json(str(number), 1)
    return RunRecord.model_validate_json(path.read_text(encoding="utf-8")).verified_sha


def test_a_rebase_recalculates_the_verified_commit_and_the_merge_goes_through(live, stage_env):
    pr = conflicting_pr(live, 311)
    old_head = fake(live).get_pr(pr).head_sha
    write_verified(live, 311, old_head)  # the run verified the pre-rebase head
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))

    assert merge(live, 311) == {311: "merged"}

    new_head = fake(live).get_pr(pr).head_sha
    assert new_head != old_head and verified_of(live, 311) == new_head
    assert state_of(live, pr) == "merged"


def test_a_foreign_commit_after_the_rebase_is_not_merged(live, stage_env, monkeypatch):
    pr = conflicting_pr(live, 312)
    write_verified(live, 312, fake(live).get_pr(pr).head_sha)
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))
    git_port = ctx_of(live).runtime.ports.git
    original = git_port.push

    def push_then_foreign(worktree, branch, force_with_lease=True):
        original(worktree, branch, force_with_lease)
        fake(live).set_head_sha(pr, "f" * 40)  # someone else lands a commit right after the rebase

    monkeypatch.setattr(git_port, "push", push_then_foreign)
    assert merge(live, 312) == {312: "merge_failed"}
    assert state_of(live, pr) == "open"
    assert verified_of(live, 312) != "f" * 40


def test_quarantined_tests_are_skipped_by_the_targeted_tests_and_reported(live, stage_env):
    from mifal import flaky

    ran, _, pushes = stage_env
    conflicting_pr(live, 340)
    engine = ctx_of(live).engine
    flaky.record_flake(engine, "tests/test_feature.py::test_it", pr=1, head="x", run_url="", source="rerun")
    flaky.quarantine(engine, "tests/test_feature.py::test_it")
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))

    assert merge(live, 340) == {340: "merged"}

    assert [c for c, _ in ran] == [
        f"{PYTEST} tests/test_feature.py tests/test_other.py --deselect tests/test_feature.py::test_it{NOT_PERF}"]
    tests_step = next(s for s in stage(live, 340)["steps"] if s["name"] == "Tests")
    assert "Quarantined, not blocking: tests/test_feature.py::test_it" in tests_step["detail"]


# ---- main moves while the stage waits (docs/merge-stage.md, "When main moves during the wait") -------------------

def clean_pr(live, number: int, level: str = "low") -> int:
    """A PR that does not conflict (yet): its branch adds `feat<number>.py` and its test, and changes README.md."""
    pr = seed(live, number, level)
    root = ctx_of(live).project.root
    branch = f"mifal/issue-{number}"
    git(root, "checkout", "-q", "main")
    if "the old line" not in (root / "README.md").read_text():
        (root / "README.md").write_text("# demo\nthe old line\n")
        git(root, "commit", "-q", "-am", "a line that both sides change")
        git(root, "push", "-q", "origin", "main")
    git(root, "checkout", "-q", "-b", branch)
    (root / "README.md").write_text(f"# demo\nfrom the branch {number}\n")
    (root / f"feat{number}.py").write_text("VALUE = 1\n")
    (root / "tests").mkdir(exist_ok=True)
    (root / "tests" / f"test_feat{number}.py").write_text(
        f"import feat{number}\n\n\ndef test_it():\n    assert feat{number}.VALUE\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "branch work")
    git(root, "push", "-q", "origin", branch)
    git(root, "checkout", "-q", "main")
    return pr


def move_main(live, pr: int, how: str, merged: int | None = None) -> None:
    """Another PR lands on main: a commit on origin/main plus the state GitHub would then show for `pr`.
    how: "dirty" (README.md conflicts for real), "flag" (GitHub says dirty, git rebases cleanly), "behind"."""
    root = ctx_of(live).project.root
    git(root, "checkout", "-q", "main")
    if how == "dirty":
        (root / "README.md").write_text("# demo\nfrom main\n")
    else:
        (root / f"landed{len(list(root.glob('landed*.txt')))}.txt").write_text("landed\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "another PR merged")
    git(root, "push", "-q", "origin", "main")
    if merged is not None:
        fake(live).merge_pr(merged)
    with fake(live)._mutate() as s:
        if how == "behind":
            s.pr_checks[str(pr)] = "behind"
        else:
            s.conflicts.append(pr)


@pytest.fixture
def moving(live, stage_env, monkeypatch):
    """The stage's own polls (not the gate's) call `hooks["hold"](number)` first; a True answer is a "still pending"
    poll. A push of the stage also makes GitHub show a clean PR again, whatever moved it."""
    monkeypatch.setattr(merge_stage, "PUSH_GRACE_S", 0.0)
    original = merge_manager._decide
    hooks: dict = {"hold": lambda number: False}

    def decide(*args, **kwargs):
        if not kwargs.get("stage") and hooks["hold"](args[3]):
            return merge_stage.MergeOutcome(number=args[3], pr=args[4], outcome="pending", detail="Waiting for CI."), False
        return original(*args, **kwargs)

    monkeypatch.setattr(merge_manager, "_decide", decide)
    rt = ctx_of(live).runtime
    pushed = rt.ports.git.push  # stage_env's: takes a conflict off the PR

    def push(worktree, branch, force_with_lease=True):
        pushed(worktree, branch, force_with_lease)
        pr = next(p for p in fake(live).list_prs(state="open") if p.head == branch)
        with fake(live)._mutate() as s:
            s.pr_checks[str(pr.number)] = "clean"

    monkeypatch.setattr(rt.ports.git, "push", push)
    return hooks


def once(fn):
    """A hold hook that runs `fn` on its first call and holds that poll."""
    calls: list[int] = []

    def hold(number: int) -> bool:
        if calls:
            return False
        calls.append(number)
        fn()
        return True

    return hold


def step_names(live, number: int) -> list[str]:
    return [s["name"] for s in stage(live, number)["steps"]]


def test_a_pr_that_turns_dirty_while_waiting_is_rebased_again_and_merged(live, stage_env, moving):
    _, _, pushes = stage_env
    pr = clean_pr(live, 401)
    other = seed(live, 499, "low")
    moving["hold"] = once(lambda: move_main(live, pr, "flag", merged=other))

    assert merge(live, 401) == {401: "merged"}

    assert state_of(live, pr) == "merged"
    names = step_names(live, 401)
    assert names[:2] == ["Rebase", "Checks"] and f"Rebase (2): main moved, #{other} merged" in names
    assert "Tests (2)" in names and "Push (2)" in names and names[-2:] == ["Push (2)", "Merge"]
    assert not [n for n in names if n.startswith("Resolve")]  # a clean rebase: no Coder
    assert len(pushes) == 1  # only the re-rebase pushed; the stage's own push was not "a new commit arrived"
    assert stage(live, 401)["status"] == "succeeded"
    assert not any("new commit arrived" in s["detail"] for s in stage(live, 401)["steps"])


def test_a_conflict_that_appears_while_waiting_goes_to_the_coder_and_withdraws_the_mark(live, moving):
    pr = clean_pr(live, 402, "medium")
    engine = ctx_of(live).engine
    head = fake(live).get_pr(pr).head_sha
    merge_manager._write_mark(engine, 402, {"pr": pr, "sha": head, "run": 1})
    resolver = Resolver("# demo\nfrom main\nfrom the branch\n")
    set_resolver(live, resolver)
    moving["hold"] = once(lambda: move_main(live, pr, "dirty"))

    assert merge_started(live, 402) == {402: "merging"}
    wait_for_stages(live)

    names = step_names(live, 402)
    assert any(n.startswith("Rebase (2): main moved") for n in names) and "Resolve conflict (Coder) (2)" in names
    assert len(resolver.requests) == 1 and "README.md" in resolver.requests[0].prompt
    assert (ctx_of(live).runtime.paths.merge_dir("402") / "resolve-2-1").is_dir()
    assert merge_manager.review_marks(engine).get(402) is None  # a person has not seen the Coder's edits
    assert stage(live, 402)["category"] == "review"
    assert state_of(live, pr) == "open"


def test_a_branch_that_is_behind_is_rebased_again_and_names_the_new_base_commit(live, moving):
    pr = clean_pr(live, 403)
    root = ctx_of(live).project.root
    moving["hold"] = once(lambda: move_main(live, pr, "behind"))

    assert merge(live, 403) == {403: "merged"}

    tip = git(root, "rev-parse", "origin/main")[:7]
    assert f"Rebase (2): main moved to {tip}" in step_names(live, 403)  # no merged PR to name: the sha
    assert state_of(live, pr) == "merged"


def test_a_stage_that_keeps_losing_the_race_fails_after_three_re_rebases(live, moving):
    pr = clean_pr(live, 404)
    other = seed(live, 498, "low")
    moves = {"n": 0}

    def hold(number: int) -> bool:
        moves["n"] += 1
        move_main(live, pr, "flag", merged=other if moves["n"] == 1 else None)
        return True

    moving["hold"] = hold

    assert merge(live, 404) == {404: "merge_failed"}

    rec = stage(live, 404)
    assert rec["category"] == "conflict" and merge_stage.MAX_REREBASES == 3
    assert "main kept moving while the merge waited" in rec["detail"]
    assert "re-rebased 3 times; retry the merge" in rec["detail"]
    names = step_names(live, 404)
    assert [n.split(":")[0] for n in names if n.startswith("Rebase (")] == ["Rebase (2)", "Rebase (3)", "Rebase (4)"]
    assert f"Rebase (2): main moved, #{other} merged" in names
    assert state_of(live, pr) == "open"
    bodies = fake(live).comment_bodies(404)
    assert any("main kept moving while the merge waited" in b and f"#{other}" in b for b in bodies)
    assert not any("rebase could not resolve" in b for b in bodies)
    assert "main kept moving while the merge waited" in board_card(live, 404)["merge_detail"]


def test_a_real_rebase_conflict_keeps_its_own_wording(live, stage_env):
    conflicting_pr(live, 405)
    set_resolver(live, Resolver(None))
    assert merge(live, 405) == {405: "merge_failed"}
    assert any("the rebase could not resolve the merge conflict" in b for b in fake(live).comment_bodies(405))


def test_two_ready_prs_take_turns_and_the_second_rebases_once(live, moving, monkeypatch):
    prs = {406: clean_pr(live, 406), 407: clean_pr(live, 407)}
    landed: list[int] = []
    original = merge_manager._decide

    def decide(*args, **kwargs):  # the first PR to merge moves main under the other one
        out = original(*args, **kwargs)
        if not kwargs.get("stage") and out[1] and not landed:
            landed.append(args[3])
            (other,) = [n for n in prs if n != args[3]]
            move_main(live, prs[other], "flag")
        return out

    monkeypatch.setattr(merge_manager, "_decide", decide)
    active = {"now": 0, "max": 0}
    original_rebase = merge_stage.MergeStage._rebase_and_verify

    async def rebase(self, pr, n=1, moved_by=None, reason=None):
        active["now"] += 1
        active["max"] = max(active["max"], active["now"])
        try:
            await asyncio.sleep(0.05)  # long enough for the other stage to want its turn
            return await original_rebase(self, pr, n, moved_by, reason)
        finally:
            active["now"] -= 1

    monkeypatch.setattr(merge_stage.MergeStage, "_rebase_and_verify", rebase)

    assert merge_all(live) == {406: "merged", 407: "merged"}

    assert active["max"] == 1  # one PR at a time: the second starts only after the first merged
    second = 407 if landed[0] == 406 else 406
    assert len([n for n in step_names(live, second) if n.startswith("Rebase")]) == 1  # it starts on the moved main
    assert not [n for n in step_names(live, landed[0]) if n.startswith("Rebase (")]


def test_a_board_read_of_the_turn_holder_releases_nothing(live):
    rt = ctx_of(live).runtime
    rt.line_holders["main"] = 5
    rt.verify_turns[5] = (9, 0.0)  # merged, its Prod verify run is over (none is open)
    assert rt.peek_line_holder("main") is None  # reads as free ...
    assert rt.line_holders == {"main": 5} and 5 in rt.verify_turns  # ... and changed nothing
    assert rt.line_holder("main") is None  # the merge manager's call releases it
    assert rt.line_holders == {} and 5 not in rt.verify_turns


def test_the_turn_is_per_base_branch_and_per_runtime(live):
    rt = ctx_of(live).runtime
    assert rt.line_holder("main") is None
    rt.line_holders["main"] = 5
    assert rt.line_holder("main") == 5 and rt.line_holder("release") is None
    rt.release_turn("main", 6)  # not the holder: nothing changes
    assert rt.line_holder("main") == 5
    rt.release_turn("main", 5)
    rt.release_turn("main", 5)  # idempotent
    assert rt.line_holder("main") is None


def test_a_pr_that_turns_behind_between_the_poll_and_the_decision_is_rebased_again(live, moving):
    pr = clean_pr(live, 405)
    calls: list[int] = []

    def hold(number: int) -> bool:
        if not calls:  # runs inside the decision, after the poll read the PR as clean
            calls.append(number)
            move_main(live, pr, "behind")
        return False

    moving["hold"] = hold

    assert merge(live, 405) == {405: "merged"}
    assert any(n.startswith("Rebase (2)") for n in step_names(live, 405))
    assert state_of(live, pr) == "merged"


# ---- the head must contain the current base (#209): decided by local git, not by GitHub's `behind` ------------------

def land_on_main(live, subject: str) -> None:
    """Another PR lands on origin/main. GitHub keeps saying `clean` (an unprotected branch never says `behind`)."""
    root = ctx_of(live).project.root
    git(root, "checkout", "-q", "main")
    (root / f"landed{len(list(root.glob('landed*.txt')))}.txt").write_text("landed\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", subject)
    git(root, "push", "-q", "origin", "main")


def set_rule(live, **rules) -> None:
    assert live.put(f"{R}/workflows/default/merge-rules", json=rules).status_code == 200


def test_the_rule_is_on_by_default_also_for_rules_saved_before_it_existed():
    from mifal.schemas import MergeRules

    assert MergeRules().require_up_to_date is True
    assert MergeRules.model_validate({"method": "squash", "wait_for_checks": True}).require_up_to_date is True


def test_a_clean_but_behind_pr_is_rebased_tested_pushed_and_merged(live, stage_env):
    ran, _, pushes = stage_env
    pr = clean_pr(live, 501)
    land_on_main(live, "another change (#498)")
    land_on_main(live, "and another (#499)")

    assert merge(live, 501) == {501: "merged"}

    assert state_of(live, pr) == "merged"
    names = step_names(live, 501)
    assert names[:4] == ["Rebase: 2 commits behind main (#498, #499)", "Tests", "Push", "Checks"] and names[-1] == "Merge"
    assert "Rebase" not in names  # never "up to date" for a branch that is behind
    assert not any("up to date" in s["detail"] for s in stage(live, 501)["steps"])
    assert [c for c, _ in ran] == [f"{PYTEST} tests/test_feat501.py{NOT_PERF}"] and pushes == [("mifal/issue-501", True)]
    root = ctx_of(live).project.root
    git(root, "fetch", "-q", "origin")
    assert git(root, "merge-base", "--is-ancestor", "origin/main", "origin/mifal/issue-501") == ""


def test_a_branch_that_already_holds_main_is_merged_without_a_rebase_a_push_or_a_new_head(live, stage_env):
    """#1314: the run brought main in before CI (a merge commit), so the stage finds the branch up to date."""
    _, _, pushes = stage_env
    pr = clean_pr(live, 504)
    land_on_main(live, "another change (#498)")
    root = ctx_of(live).project.root
    branch = "mifal/issue-504"
    git(root, "checkout", "-q", branch)
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "merge", "-q", "--no-edit", "origin/main")
    git(root, "push", "-q", "origin", branch)
    git(root, "checkout", "-q", "main")
    head = git(root, "rev-parse", f"origin/{branch}")
    fake(live).set_head_sha(pr, head)

    assert merge(live, 504) == {504: "merged"}

    assert state_of(live, pr) == "merged" and pushes == []  # no push: no new head, so no new CI
    steps = stage(live, 504)["steps"]
    assert step_names(live, 504) == ["Rebase", "Checks", "Merge"]
    assert steps[0]["status"] == "skipped" and steps[0]["detail"] == "The branch is up to date with the base."
    assert git(root, "rev-parse", f"origin/{branch}") == head


def test_with_the_rule_off_a_behind_pr_merges_as_it_is(live, stage_env):
    _, _, pushes = stage_env
    set_rule(live, require_up_to_date=False)
    pr = clean_pr(live, 502)
    land_on_main(live, "another change (#498)")

    assert merge(live, 502) == {502: "merged"}

    assert state_of(live, pr) == "merged" and pushes == []
    assert step_names(live, 502) == ["Rebase", "Checks", "Merge"]
    assert stage(live, 502)["steps"][0]["status"] == "skipped"


def test_a_repo_without_checks_takes_the_same_path(live, stage_env):
    ran, _, pushes = stage_env
    pr = clean_pr(live, 503)
    assert fake(live).list_checks(fake(live).get_pr(pr).head_sha) == []  # no CI at all
    land_on_main(live, "another change (#497)")

    assert merge(live, 503) == {503: "merged"}

    assert step_names(live, 503) == ["Rebase: 1 commit behind main (#497)", "Tests", "Push", "Checks", "Merge"]
    assert len(ran) == 1 and len(pushes) == 1


def test_a_base_that_moves_during_the_wait_sends_the_stage_back_to_rebase_without_counting(live, moving, monkeypatch):
    monkeypatch.setattr(merge_stage, "MAX_REREBASES", 0)  # a behind-only update never counts against it
    pr = clean_pr(live, 504)
    moving["hold"] = once(lambda: land_on_main(live, "another change (#496)"))  # GitHub stays `clean`

    assert merge(live, 504) == {504: "merged"}

    names = step_names(live, 504)
    assert names[:2] == ["Rebase", "Checks"] and "Rebase (2): main moved, #496 merged" in names
    assert "Tests (2)" in names and "Push (2)" in names and names[-1] == "Merge"
    assert state_of(live, pr) == "merged"


def test_the_base_is_checked_again_right_before_the_merge_call(live, stage_env, monkeypatch):
    pr = clean_pr(live, 505)
    original, landed, calls = merge_stage.MergeStage._turned_off, [], []

    def turned_off(self):
        calls.append(1)
        if len(calls) == 2 and not landed:  # the base moves after the stage's poll, before its merge call
            landed.append(1)
            land_on_main(live, "another change (#495)")
        return original(self)

    monkeypatch.setattr(merge_stage.MergeStage, "_turned_off", turned_off)

    assert merge(live, 505) == {505: "merged"}

    assert "Rebase (2): main moved, #495 merged" in step_names(live, 505) and state_of(live, pr) == "merged"


def test_two_ready_prs_merge_in_line_the_second_starts_on_the_moved_base(
        live, stage_env, monkeypatch):
    monkeypatch.setattr(merge_stage, "MAX_REREBASES", 0)
    clean_pr(live, 506)
    clean_pr(live, 507)
    landed: list[int] = []
    original = merge_manager._decide

    def decide(*args, **kwargs):
        if not kwargs.get("stage") and not landed:
            time.sleep(0.5)  # the first stage holds the turn long enough for the other one to want it
        out = original(*args, **kwargs)
        if not kwargs.get("stage") and out[1] and not landed:
            landed.append(args[3])  # the issue; its PR is args[4]
            land_on_main(live, f"change of the first task (#{args[4]})")  # GitHub keeps saying `clean`
        return out

    monkeypatch.setattr(merge_manager, "_decide", decide)
    details: list[str] = []
    original_step = merge_stage.MergeStage._step

    def step(self, name, status, detail=""):
        details.append(detail)
        return original_step(self, name, status, detail)

    monkeypatch.setattr(merge_stage.MergeStage, "_step", step)

    assert merge_all(live) == {506: "merged", 507: "merged"}

    first = landed[0]
    second = 507 if first == 506 else 506
    assert [n for n in step_names(live, first) if n.startswith("Rebase")] == ["Rebase"]
    # nothing else of the line merged during the second turn: one rebase, no re-rebase and no waiting for the first
    assert len([n for n in step_names(live, second) if n.startswith("Rebase")]) == 1
    assert not any(n.startswith("Rebase (") for n in step_names(live, second))
    assert not any(d.startswith("Waiting for #") for d in details)
    assert ctx_of(live).runtime.line_holders == {}


# ---- fix rounds after a rebase that brought in new base commits (#204) ------------------------------------------

MERGED_CRITERIA = "- A Ready move during a run is refused with a 409 code"


def landed_pr(live, number: int, level: str = "low", issue_no: int = 900) -> tuple[int, int]:
    """A clean PR changing the top of `shared.py`, while a PR of issue `issue_no` (an issue with acceptance criteria) merged a change
    to the bottom of it on main: the rebase is clean, the PR is `behind`, and both sides touch `shared.py`."""
    root = ctx_of(live).project.root
    git(root, "checkout", "-q", "main")
    (root / "shared.py").write_text("TOP = 1\n" + "\n" * 10 + "BOTTOM = 1\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "shared module")
    git(root, "push", "-q", "origin", "main")
    pr = clean_pr(live, number, level)
    git(root, "checkout", "-q", f"mifal/issue-{number}")
    (root / "shared.py").write_text("TOP = 2\n" + "\n" * 10 + "BOTTOM = 1\n")
    git(root, "commit", "-q", "-am", "own guard")
    git(root, "push", "-q", "origin", f"mifal/issue-{number}")
    git(root, "checkout", "-q", "main")
    fake(live).add_issue("Refuse a Ready move during a run", number=issue_no,
                         body=f"## Summary\nx\n\n## Acceptance criteria\n{MERGED_CRITERIA}\n\n## Notes\nnothing more")
    merged = fake(live).create_pr(f"mifal/issue-{issue_no}", "main", "Refuse a Ready move during a run", "").number
    (root / "shared.py").write_text("TOP = 1\n" + "\n" * 10 + "BOTTOM = 2\n")
    (root / "test_guard.txt").write_text("merged\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", f"Refuse a Ready move during a run (#{merged})")
    git(root, "push", "-q", "origin", "main")
    fake(live).merge_pr(merged)
    with fake(live)._mutate() as s:
        s.pr_checks[str(pr)] = "behind"
    return pr, merged


class Fixer:
    """A Coder stand-in for the fix rounds: writes a new file per round (so there is something to commit)."""

    def __init__(self) -> None:
        self.requests: list = []

    async def run(self, req, on_trace) -> AgentResult:
        # the background triage of the seeded issue (#790) and of the issue the test adds (#900) also ask the agent port
        if req.role != "coder":
            return AgentResult(status="error", text="", error="not a fix round", cost_usd=0.0)
        self.requests.append(req)
        (req.cwd / f"fix{len(self.requests)}.txt").write_text("adapted\n")
        return AgentResult(status="ok", text="fixed", cost_usd=0.02)


def shell_exits(monkeypatch, exits: list[int]) -> list[str]:
    """The targeted tests exit with `exits` in turn (then 0); returns the commands run."""
    ran: list[str] = []

    async def shell(command, *, cwd, env, timeout_s, cap=0):
        ran.append(command)
        code = exits.pop(0) if exits else 0
        return ShellResult(code, f"FAILED tests/test_move_rules.py::test_x (run {len(ran)})" if code else "1 passed")

    monkeypatch.setattr(merge_stage, "run_shell", shell)
    return ran


def test_a_test_failing_after_a_rebase_gets_a_fix_round_and_withdraws_the_mark(live, moving, stage_env, monkeypatch):
    _, _, pushes = stage_env
    ran = shell_exits(monkeypatch, [1, 1, 0])
    pr, merged = landed_pr(live, 410, "medium")
    engine = ctx_of(live).engine
    merge_manager._write_mark(engine, 410, {"pr": pr, "sha": fake(live).get_pr(pr).head_sha, "run": 1})
    fixer = Fixer()
    set_resolver(live, fixer)

    merge(live, 410)

    names = step_names(live, 410)
    assert names[:5] == ["Rebase", "Tests", "Fix after rebase (Coder)", "Push", "Review"]
    assert len(ran) == 3 and len(fixer.requests) == 1
    assert pushes == [("mifal/issue-410", True)]
    assert merge_manager.review_marks(engine).get(410) is None
    steps = {s["name"]: s for s in stage(live, 410)["steps"]}
    assert "Review" in steps  # the step is later reused by the wait for the person's mark
    assert steps["Fix after rebase (Coder)"]["status"] == "succeeded"
    comment = next(b for b in fake(live).comment_bodies(410) if "review it again" in b)
    assert f"#{merged} Refuse a Ready move during a run" in comment and "fix1.txt" in comment
    rec = stage_files(live, 410)[-1]
    assert rec.resolve_dirs == ["merge/fix-1"] and stage(live, 410)["cost_usd"] > 0
    assert (ctx_of(live).runtime.paths.merge_dir("410") / "fix-1" / "prompt.md").exists()


def test_the_fix_brief_has_the_merged_pr_its_criteria_the_shared_diff_and_the_rule(live, moving, stage_env, monkeypatch):
    shell_exits(monkeypatch, [1, 1, 0])
    _, merged = landed_pr(live, 411)
    fixer = Fixer()
    set_resolver(live, fixer)

    merge(live, 411)

    prompt = fixer.requests[0].prompt
    assert f"#{merged}: Refuse a Ready move during a run" in prompt
    assert MERGED_CRITERIA in prompt and "nothing more" not in prompt  # only the criteria section of the issue
    assert "`shared.py` (+1 -1)" in prompt and "test_guard.txt" in prompt
    assert "-BOTTOM = 1" in prompt and "+BOTTOM = 2" in prompt  # the diff of the file both sides touch
    assert "FAILED tests/test_move_rules.py::test_x" in prompt
    assert "merged code wins" in prompt and "Do not push" in prompt
    assert f"This step has {fixer.requests[0].timeout_s // 60} minutes. Commands count." in prompt  # #1392


def test_a_failed_fix_round_keeps_the_agents_error_in_the_step(live, moving, stage_env, monkeypatch):
    shell_exits(monkeypatch, [1, 1])
    _, merged = landed_pr(live, 415)

    class Broken:
        async def run(self, req, on_trace) -> AgentResult:
            return AgentResult(status="error", text="", error="the model refused", cost_usd=0.0)

    set_resolver(live, Broken())
    assert merge(live, 415) == {415: "merge_failed"}
    step = next(s for s in stage(live, 415)["steps"] if s["name"] == "Fix after rebase (Coder)")
    assert step["status"] == "failed" and "Round 1:" in step["detail"] and "the model refused" in step["detail"]
    assert f"Tests from #{merged}: The Coder could not fix the tests: the model refused" in stage(live, 415)["detail"]


def test_a_test_timeout_after_a_rebase_starts_no_fix_round(live, moving, stage_env, monkeypatch):
    ran: list[str] = []

    async def shell(command, *, cwd, env, timeout_s, cap=0):
        ran.append(command)
        return ShellResult(None, "", timed_out=True)

    monkeypatch.setattr(merge_stage, "run_shell", shell)
    landed_pr(live, 417)
    fixer = Fixer()
    set_resolver(live, fixer)

    assert merge(live, 417) == {417: "merge_failed"}

    rec = stage(live, 417)
    assert rec["category"] == "tests_timeout" and "timed out" in rec["detail"]
    assert fixer.requests == [] and len(ran) == 1
    assert "Fix after rebase (Coder)" not in step_names(live, 417)


def test_a_file_the_base_renamed_is_listed_as_changed_on_both_sides(live, moving, stage_env, monkeypatch):
    shell_exits(monkeypatch, [1, 1, 0])
    landed_pr(live, 418)
    root = ctx_of(live).project.root
    git(root, "checkout", "-q", "main")
    git(root, "mv", "shared.py", "shared_moved.py")
    git(root, "commit", "-q", "-m", "move the shared module")
    git(root, "push", "-q", "origin", "main")
    fixer = Fixer()
    set_resolver(live, fixer)

    merge(live, 418)

    prompt = fixer.requests[0].prompt
    both = prompt.split("## Files both sides changed", 1)[1].split("\n\n", 2)[1]
    assert "`shared_moved.py`" in both and "=>" not in both


def test_two_failed_fix_rounds_fail_the_stage_and_name_the_merged_pr(live, moving, stage_env, monkeypatch):
    _, _, pushes = stage_env
    ran = shell_exits(monkeypatch, [1, 1, 1, 1])
    pr, merged = landed_pr(live, 412)
    fixer = Fixer()
    set_resolver(live, fixer)

    assert merge(live, 412) == {412: "merge_failed"}

    rec = stage(live, 412)
    assert rec["category"] == "tests" and f"Tests from #{merged} fail after the rebase" in rec["detail"]
    assert len(fixer.requests) == 2 and len(ran) == 4 and pushes == []
    assert any(f"Tests from #{merged} fail after the rebase" in b for b in fake(live).comment_bodies(412))
    assert [s["status"] for s in rec["steps"] if s["name"] == "Fix after rebase (Coder)"] == ["failed"]
    wt = ctx_of(live).runtime.paths.worktree("412")
    assert git(wt, "rev-parse", "HEAD") == git(wt, "rev-parse", "origin/mifal/issue-412")
    assert state_of(live, pr) == "open"


def test_a_test_failure_without_new_base_commits_gets_no_fix_round(live, stage_env):
    ran, result, pushes = stage_env
    result.update(exit=1, output="FAILED tests/test_feat413.py::test_it")
    pr = clean_pr(live, 413)
    with fake(live)._mutate() as s:
        s.pr_checks[str(pr)] = "behind"  # GitHub says behind, but origin/main has nothing new for the branch
    fixer = Fixer()
    set_resolver(live, fixer)

    assert merge(live, 413) == {413: "merge_failed"}

    assert fixer.requests == [] and pushes == []
    assert stage(live, 413)["category"] == "tests" and "Fix after rebase (Coder)" not in step_names(live, 413)


def commit_on_main(live, rel: str, text: str, message: str) -> None:
    root = ctx_of(live).project.root
    git(root, "checkout", "-q", "main")
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)
    git(root, "push", "-q", "origin", "main")


def test_a_test_that_arrived_with_the_base_commits_is_run_and_its_failure_starts_a_fix_round(
        live, moving, stage_env, monkeypatch):
    """The #198 shape: the PR and a merged ticket changed the same function; the merged ticket's test fails on the PR."""
    ran = shell_exits(monkeypatch, [1, 1, 0])
    pr, merged = landed_pr(live, 414)
    commit_on_main(live, "tests/test_shared_guard.py",
                   "import shared\n\n\ndef test_bottom():\n    assert shared.BOTTOM\n", f"the merged tests (#{merged})")
    fixer = Fixer()
    set_resolver(live, fixer)

    merge(live, 414)

    assert len(ran) == 3 and "tests/test_shared_guard.py" in ran[0] and "tests/test_feat414.py" in ran[0]
    assert len(fixer.requests) == 1
    tests_step = next(s for s in stage(live, 414)["steps"] if s["name"] == "Tests")
    assert "1 from this PR's own tests, 1 from the base commits" in tests_step["detail"]
    assert "Fix after rebase (Coder)" in step_names(live, 414)


def test_the_selection_is_limited_and_says_so(live, moving, stage_env, monkeypatch):
    from mifal.runtime import targeted_tests

    for name in "abc":
        commit_on_main(live, f"tests/test_uses_{name}.py", "import shared\n\n\ndef test_it():\n    pass\n", "a test")
    ran = shell_exits(monkeypatch, [])
    monkeypatch.setattr(targeted_tests, "MAX_AFTER_REBASE", 3)
    landed_pr(live, 415)

    merge(live, 415)

    tests_step = next(s for s in stage(live, 415)["steps"] if s["name"] == "Tests")
    assert "passed. Ran 3 of 4 mapped test files; CI runs the rest." in tests_step["detail"]
    assert "the rest passed" not in tests_step["detail"]
    assert "test_uses_a.py" in ran[0] and "test_uses_b.py" in ran[0] and "test_uses_c.py" not in ran[0]


def _failed_record(**extra) -> dict:
    return {"status": "failed", "pr": 5, "head": "x", "detail": "Merge failed: the merge stage failed. Git failed: nope",
            "category": "error", "steps": [], "n": 1, "run_seq": 1, **extra}


def test_an_old_stage_without_a_summary_falls_back_to_its_first_line(live):
    seed(live, 81, "low")
    engine = ctx_of(live).engine
    merge_manager.write_stage(engine, 81, _failed_record())
    merge_manager.remember_outcomes(engine, [MergeOutcome(number=81, pr=5, outcome="merge_failed", detail="d")])
    card = board_card(live, 81)
    assert card["merge_summary"] == "Git failed: nope" and card["merge_run_seq"] == 1


def test_a_newer_run_hides_the_merge_state_of_the_earlier_pr(live):
    from sqlmodel import Session
    from mifal.db import RunRow

    seed(live, 82, "low")
    engine = ctx_of(live).engine
    merge_manager.write_stage(engine, 82, _failed_record(summary="Conflict in 3 files"))
    merge_manager.remember_outcomes(engine, [MergeOutcome(number=82, pr=5, outcome="merge_failed", detail="d")])
    assert board_card(live, 82)["merge_summary"] == "Conflict in 3 files"
    with Session(engine) as s:
        s.add(RunRow(ticket="82", seq=2, kind="issue", status="running", issue_number=82, workflow_id="default"))
        s.commit()
    card = board_card(live, 82)
    assert card["merge_state"] is None and card["merge_detail"] is None and card["merge_summary"] is None
    assert card["merge_run_seq"] is None


# ---- GitHub lags behind the stage's own pushes (docs/merge-stage.md, "Right after a push") ------------------------

def lagging_host(live, monkeypatch, *, pushes: int, show=None, polls: int = 2) -> list[str]:
    """After the stage's `pushes`-th push GitHub's `get_pr` shows `show(heads)` (default: the previous head) for `polls`
    answers. Returns `heads`: every distinct head the host really had, the one the stage started with first."""
    host = fake(live)
    real = host.get_pr
    heads: list[str] = []
    left = {"n": 0}

    def get_pr(number: int):
        pr = real(number)
        if not heads or heads[-1] != pr.head_sha:
            heads.append(pr.head_sha)
            if len(heads) == pushes + 1:
                left["n"] = polls
        if left["n"] > 0 and len(heads) == pushes + 1 and pr.state == "open":
            left["n"] -= 1
            return pr.model_copy(update={"head_sha": (show or (lambda h: h[-2]))(heads)})
        return pr

    monkeypatch.setattr(host, "get_pr", get_pr)
    monkeypatch.setattr(merge_manager, "_WAIT_INTERVAL_S", 0.01)
    monkeypatch.setattr(merge_stage, "PUSH_GRACE_S", 60.0)  # after `moving`, which sets it to 0
    return heads


def moves_main(live, pr: int, times: int, other: int) -> "callable":
    n = {"n": 0}

    def hold(number: int) -> bool:
        if n["n"] >= times:
            return False
        n["n"] += 1
        move_main(live, pr, "flag", merged=other if n["n"] == 1 else None)
        return True

    return hold


@pytest.mark.parametrize("pushes", [2, 3])
def test_a_stage_that_pushed_several_times_waits_out_a_lagging_earlier_own_head(live, moving, monkeypatch, pushes):
    pr = clean_pr(live, 410 + pushes)
    number = 410 + pushes
    other = seed(live, 480 + pushes, "low")
    heads = lagging_host(live, monkeypatch, pushes=pushes)
    moving["hold"] = moves_main(live, pr, pushes, other)

    assert merge(live, number) == {number: "merged"}

    assert len(heads) == pushes + 1  # the head it started with and one per push
    names = step_names(live, number)
    assert names[-1] == "Merge" and f"Push ({pushes})" in names
    assert not any("new commit arrived" in s["detail"] for s in stage(live, number)["steps"])
    assert state_of(live, pr) == "merged"


def test_a_push_after_a_coder_round_waits_out_a_lagging_earlier_own_head(live, moving, monkeypatch):
    pr = clean_pr(live, 415)
    other = seed(live, 485, "low")
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))
    heads = lagging_host(live, monkeypatch, pushes=2)
    state = {"n": 0}

    def hold(number: int) -> bool:
        state["n"] += 1
        if state["n"] == 1:
            move_main(live, pr, "flag", merged=other)
        elif state["n"] == 2:
            move_main(live, pr, "dirty")  # a real conflict: the second re-rebase goes to the Coder
        else:
            return False
        return True

    moving["hold"] = hold

    assert merge(live, 415) == {415: "merged"}

    names = step_names(live, 415)
    assert "Resolve conflict (Coder) (3)" in names and len(heads) == 3
    assert not any("new commit arrived" in s["detail"] for s in stage(live, 415)["steps"])


def test_a_foreign_head_fails_at_once_even_inside_the_grace(live, moving, monkeypatch):
    pr = clean_pr(live, 416)
    other = seed(live, 486, "low")
    foreign = "f" * 40
    heads = lagging_host(live, monkeypatch, pushes=1, show=lambda h: foreign, polls=100)
    moving["hold"] = moves_main(live, pr, 1, other)

    assert merge(live, 416) == {416: "merge_failed"}

    detail = stage(live, 416)["detail"]
    assert "A new commit arrived on the PR while the merge waited" in detail
    assert f"saw {foreign[:7]}" in detail and f"expected {heads[1][:7]}" in detail
    assert state_of(live, pr) == "open"


def test_an_old_own_head_fails_once_the_grace_has_passed(live, moving, monkeypatch):
    pr = clean_pr(live, 417)
    other = seed(live, 487, "low")
    heads = lagging_host(live, monkeypatch, pushes=1, polls=100)
    monkeypatch.setattr(merge_stage, "PUSH_GRACE_S", 0.0)
    moving["hold"] = moves_main(live, pr, 1, other)

    assert merge(live, 417) == {417: "merge_failed"}

    detail = stage(live, 417)["detail"]
    assert f"saw {heads[0][:7]}" in detail and f"expected {heads[1][:7]}" in detail


# ---- a restart after the rebase, before the push (#268) ---------------------------------------------------------


def restart_in_tests(live, monkeypatch, actions: list) -> list[str]:
    """The targeted tests act in turn: an int is an exit code, "stop" is the server stopping mid-run (the task is
    cancelled before the push). Afterwards they exit 0. Returns the commands run."""
    ran: list[str] = []

    async def shell(command, *, cwd, env, timeout_s, cap=0):
        ran.append(command)
        action = actions.pop(0) if actions else 0
        if action == "stop":
            raise asyncio.CancelledError
        return ShellResult(action, "FAILED tests/test_move_rules.py::test_x" if action else "1 passed")

    monkeypatch.setattr(merge_stage, "run_shell", shell)
    return ran


def restart(live) -> None:
    """The server comes back: the stage that was running is marked failed ("Retry after restart")."""
    ctx = ctx_of(live)
    merge_manager.interrupt_stages(ctx.engine, ctx.runtime.paths)


def run_until_stopped(live, number: int) -> str:
    """Press Merge, let the stage stop mid-tests, restart; returns the unpushed rebased head left in the worktree."""
    merge_started(live, number)
    wait_for_stages(live)
    restart(live)
    wt = ctx_of(live).runtime.paths.worktree(str(number))
    assert git(wt, "rev-parse", "HEAD") != git(wt, "rev-parse", f"origin/mifal/issue-{number}")
    return git(wt, "rev-parse", "HEAD")


def assert_dropped_and_kept(live, number: int, old: str) -> None:
    wt = ctx_of(live).runtime.paths.worktree(str(number))
    details = " ".join(s["detail"] for s in stage(live, number)["steps"])
    assert f"Dropped an unpushed rebase of this stage ({old[:7]})" in details
    assert git(wt, "rev-parse", f"refs/mifal/replaced/{number}-{old[:7]}") == old
    assert not (ctx_of(live).runtime.paths.merge_dir(str(number)) / "own-rebase.json").exists()  # pushed: cleared


def test_a_restart_during_the_tests_after_a_clean_rebase_is_retried_without_a_person(live, moving, stage_env, monkeypatch):
    _, _, pushes = stage_env
    restart_in_tests(live, monkeypatch, ["stop"])
    pr, _ = landed_pr(live, 420)
    set_resolver(live, Fixer())

    old = run_until_stopped(live, 420)
    assert pushes == []
    assert merge(live, 420) == {420: "merged"}

    assert len(pushes) == 1 and state_of(live, pr) == "merged"
    assert_dropped_and_kept(live, 420, old)


def test_a_restart_during_the_tests_after_a_coder_conflict_round_is_retried(live, stage_env, monkeypatch):
    _, _, pushes = stage_env
    restart_in_tests(live, monkeypatch, ["stop"])
    pr = conflicting_pr(live, 421)
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))

    old = run_until_stopped(live, 421)
    assert merge(live, 421) == {421: "merged"}

    assert len(pushes) == 1 and state_of(live, pr) == "merged"
    assert_dropped_and_kept(live, 421, old)


def test_a_restart_after_a_fix_commit_is_retried_and_the_fix_head_is_the_one_dropped(live, moving, stage_env, monkeypatch):
    _, _, pushes = stage_env
    restart_in_tests(live, monkeypatch, [1, 1, "stop"])  # the tests fail, the Coder fixes, the server stops in the re-run
    pr, _ = landed_pr(live, 422)
    set_resolver(live, Fixer())

    old = run_until_stopped(live, 422)
    wt = ctx_of(live).runtime.paths.worktree("422")
    assert git(wt, "log", "-1", "--format=%s", old) == "Fix tests after rebase (mifal merge stage)"
    assert merge(live, 422) == {422: "merged"}

    assert len(pushes) == 1 and state_of(live, pr) == "merged"
    assert_dropped_and_kept(live, 422, old)


@pytest.fixture
def stopped(live, stage_env, monkeypatch):
    """A conflicting PR whose first stage rebased and stopped in the tests; yields (number, worktree, rebased head)."""
    restart_in_tests(live, monkeypatch, ["stop"])
    conflicting_pr(live, 424)
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))
    old = run_until_stopped(live, 424)
    return 424, ctx_of(live).runtime.paths.worktree("424"), old


def commit_by_hand(wt: Path) -> str:
    (wt / "mine.txt").write_text("hand work\n")
    git(wt, "add", "mine.txt")
    git(wt, "commit", "-q", "-m", "by hand")
    return git(wt, "rev-parse", "HEAD")


def test_a_local_commit_the_stage_did_not_make_still_fails_and_is_kept(live, stage_env):
    pr = conflicting_pr(live, 423)
    ctx = ctx_of(live)
    git(ctx.project.root, "fetch", "-q", "origin")
    wt = ctx.runtime.paths.worktree("423")
    ctx.runtime.ports.git.ensure_worktree(wt, "mifal/issue-423", "origin/main", False)
    mine = commit_by_hand(wt)  # no stage rebased anything: there is no record

    assert merge(live, 423) == {423: "merge_failed"}

    assert "differs from the PR on GitHub. Resolve it by hand." in stage(live, 423)["detail"]
    assert git(wt, "rev-parse", "HEAD") == mine and state_of(live, pr) == "open"


def test_a_foreign_commit_on_top_of_the_recorded_rebase_still_fails_and_is_kept(live, stopped):
    number, wt, old = stopped
    mine = commit_by_hand(wt)

    assert merge(live, number) == {number: "merge_failed"}

    assert "differs from the PR on GitHub. Resolve it by hand." in stage(live, number)["detail"]
    assert git(wt, "rev-parse", "HEAD") == mine
    git(wt, "merge-base", "--is-ancestor", old, mine)  # the stage's own commit is still under it


def test_a_pr_head_that_moved_after_the_rebase_makes_the_record_stale_and_still_fails(live, stopped):
    number, wt, old = stopped
    root = ctx_of(live).project.root
    branch = f"mifal/issue-{number}"
    git(root, "fetch", "-q", "origin")
    git(root, "checkout", "-q", "--detach", f"origin/{branch}")  # the branch itself is held by the stage's worktree
    (root / "other.txt").write_text("a person updated it\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "by a person")
    git(root, "push", "-q", "origin", f"HEAD:refs/heads/{branch}")
    git(root, "checkout", "-q", "main")

    assert merge(live, number) == {number: "merge_failed"}

    assert "differs from the PR on GitHub. Resolve it by hand." in stage(live, number)["detail"]
    assert git(wt, "rev-parse", "HEAD") == old


def test_the_tests_step_waits_for_a_check_slot_and_runs_once_it_is_free(live, stage_env, monkeypatch):
    import os

    from mifal.runtime import check_slots
    from mifal.settings import load_settings

    monkeypatch.setattr(check_slots, "POLL_S", 0.02)
    ran, _, _ = stage_env
    project = ctx_of(live).project
    directory, limit = check_slots.slots_dir(project.home), load_settings(project).max_concurrent_checks
    directory.mkdir(parents=True, exist_ok=True)
    held = [check_slots._try_slot(directory, limit) for _ in range(limit)]  # every slot is busy
    assert None not in held
    conflicting_pr(live, 311)
    set_resolver(live, Resolver("# demo\nresolved\n"))
    try:
        assert merge_started(live, 311) == {311: "merging"}
        deadline = time.monotonic() + 15
        while True:
            steps = [s for s in stage(live, 311)["steps"] if s["name"] == "Tests"]
            if steps and "Waiting for another check" in steps[0]["detail"]:
                break
            assert time.monotonic() < deadline, "the Tests step never showed that it waits"
            time.sleep(0.05)
        assert ran == []
    finally:
        for fd in held:
            os.close(fd)
    wait_for_stages(live)
    assert ran and merge_manager.merge_states(ctx_of(live).engine)[311] == "merged"
    free = check_slots._try_slot(directory, limit)  # the stage gave its slot back
    assert free is not None
    os.close(free)
    # #351: the wait for the slot and the machine's load are on the step, for "Where the time goes"
    tests_step = next(s for s in stage(live, 311)["steps"] if s["name"] == "Tests")
    assert tests_step["slot_wait_ms"] >= 20 and tests_step["cpus"] == (os.cpu_count() or None)
    assert "load_start" in tests_step and "load_end" in tests_step


def test_the_tests_step_has_its_own_port_block_and_temp_folder_and_gives_them_back(live, stage_env, monkeypatch):
    """#1348: the merge stage's tests carry MIFAL_PORT_BASE and MIFAL_TEST_TMP, a folder that exists while they run."""
    from mifal.runtime import port_blocks

    monkeypatch.setattr(port_blocks, "port_busy", lambda port: False)  # the machine's real ports must not decide
    inner, seen = merge_stage.run_shell, []

    async def shell(command, *, cwd, env, timeout_s, cap=0):
        seen.append((env.get(port_blocks.BASE_ENV), env.get(port_blocks.TMP_ENV), Path(env.get(port_blocks.TMP_ENV, "/nope")).is_dir()))
        return await inner(command, cwd=cwd, env=env, timeout_s=timeout_s, cap=cap)

    monkeypatch.setattr(merge_stage, "run_shell", shell)
    conflicting_pr(live, 321)
    set_resolver(live, Resolver("# demo\nresolved\n"))
    assert merge_started(live, 321) == {321: "merging"}
    wait_for_stages(live)
    assert seen and all(base and tmp and exists for base, tmp, exists in seen), seen
    home = ctx_of(live).project.home
    assert not any(True for _ in port_blocks.folders(home))  # given back with the step


def diff_risk_of(live, number: int):
    path = RuntimePaths(ctx_of(live).project).run_json(str(number), 1)
    return RunRecord.model_validate_json(path.read_text(encoding="utf-8")).risk_diff


def test_a_push_with_coder_changes_scores_the_diff_of_the_new_head_again(live, moving, stage_env, monkeypatch):
    shell_exits(monkeypatch, [1, 1, 0])
    pr, _ = landed_pr(live, 411, "medium")
    write_verified(live, 411, fake(live).get_pr(pr).head_sha)
    assert diff_risk_of(live, 411) is None
    merge_manager._write_mark(ctx_of(live).engine, 411, {"pr": pr, "sha": fake(live).get_pr(pr).head_sha, "run": 1})
    set_resolver(live, Fixer())

    merge(live, 411)

    scored = diff_risk_of(live, 411)
    assert scored is not None and scored.head_sha == fake(live).get_pr(pr).head_sha
    assert {"shared.py", "fix1.txt"} <= {f.path for f in scored.files}


def test_a_rebase_without_coder_changes_keeps_the_diff_risk_as_it_was(live, stage_env):
    pr = clean_pr(live, 504)
    write_verified(live, 504, fake(live).get_pr(pr).head_sha)
    land_on_main(live, "another change (#498)")

    assert merge(live, 504) == {504: "merged"}

    assert diff_risk_of(live, 504) is None


# ---- the test map in the Tests step (#255) --------------------------------------------------------------------


def map_setup(live, *, toggle: bool = True, commit: str | None = None, store: bool = True) -> str:
    """Six more test files on main, a map that lists `feature.py` in `tests/test_e3.py`, and the toggle."""
    from mifal import features
    from mifal.runtime import testmap

    for i in range(6):
        commit_on_main(live, f"tests/test_e{i}.py", "def test_it():\n    pass\n", f"test e{i}")
    ctx = ctx_of(live)
    sha = commit or git(ctx.project.root, "rev-parse", "HEAD")
    tests = {f"tests/test_{n}.py": [] for n in ("unrelated", "feature", "other", *(f"e{i}" for i in range(6)))}
    tests["tests/test_e3.py"] = ["feature.py"]
    if store:
        testmap.store(ctx.project.mifal_dir / "context", json.dumps({"version": 1, "commit": sha, "tests": tests}), sha)
    features.set_feature(ctx.project.home, "mifal-255-test-map-selection", "on" if toggle else "off", by="test")
    return sha


def run_conflicting(live, stage_env, number: int, resolver_text="# demo\nfrom main\nfrom the branch\n"):
    ran, _, _ = stage_env
    conflicting_pr(live, number)
    set_resolver(live, Resolver(resolver_text))
    assert merge(live, number) == {number: "merged"}
    return [c for c, _ in ran], next(s for s in stage(live, number)["steps"] if s["name"] == "Tests")["detail"]


def test_the_tests_step_runs_the_files_the_map_lists_in_place_of_the_import_rule(live, stage_env):
    sha = map_setup(live)
    ran, detail = run_conflicting(live, stage_env, 350)
    assert ran == [f"{PYTEST} tests/test_e3.py tests/test_feature.py tests/test_other.py{NOT_PERF}"]
    assert f"3 test file(s), selected by the map of {sha[:7]}" in detail


@pytest.mark.parametrize("how", ["no_map", "toggle_off", "old_map", "does_not_wait"])
def test_without_a_usable_map_the_tests_step_keeps_the_import_rule(live, stage_env, how):
    map_setup(live, toggle=how != "toggle_off", store=how != "no_map", commit="c" * 40 if how == "old_map" else None)
    if how == "does_not_wait":
        set_rule(live, required_checks=[], wait_for_checks=False)
    ran, detail = run_conflicting(live, stage_env, 351)
    assert ran == [f"{PYTEST} tests/test_feature.py tests/test_other.py{NOT_PERF}"]
    assert "selected by the map" not in detail and "from this PR's own tests" in detail


def test_a_stage_waiting_for_the_git_lock_names_the_holder(live, stage_env, monkeypatch):
    monkeypatch.setattr(merge_stage, "GIT_LOCK_NOTICE_S", 0.1)
    monkeypatch.setattr(merge_stage, "_GIT_LOCK_REFRESH_S", 0.1)
    rt = ctx_of(live).runtime
    loop = rt._loop
    assert loop is not None
    state: dict = {}

    async def hold() -> None:
        async with rt.git("restack of #333"):
            state["held"].set()
            await state["release"].wait()

    async def start_holding() -> None:
        state["held"], state["release"] = asyncio.Event(), asyncio.Event()
        asyncio.ensure_future(hold())
        await state["held"].wait()

    asyncio.run_coroutine_threadsafe(start_holding(), loop).result(10)
    conflicting_pr(live, 321)
    set_resolver(live, Resolver("# demo\nresolved\n"))
    try:
        assert merge_started(live, 321) == {321: "merging"}
        deadline = time.monotonic() + 15
        while True:
            steps = [s for s in stage(live, 321)["steps"] if s["name"] == "Rebase"]
            if steps and "Waiting for the git lock (restack of #333)" in steps[0]["detail"]:
                break
            assert time.monotonic() < deadline, "the Rebase step never named the lock holder"
            time.sleep(0.05)
        assert "Rebasing" not in steps[0]["detail"]
    finally:
        loop.call_soon_threadsafe(state["release"].set)
    wait_for_stages(live)
    assert merge_manager.merge_states(ctx_of(live).engine)[321] == "merged"
    assert rt.git_holder is None and not rt.git_lock.locked()


def test_a_stage_says_at_once_that_the_git_lock_is_taken(live, stage_env, monkeypatch):
    monkeypatch.setattr(merge_stage, "GIT_LOCK_NOTICE_S", 60)  # the first timed notice is far away: the step must not wait for it
    monkeypatch.setattr(merge_stage, "_GIT_LOCK_REFRESH_S", 60)
    rt = ctx_of(live).runtime
    loop = rt._loop
    assert loop is not None
    state: dict = {}

    async def hold() -> None:
        async with rt.git("restack of #333"):
            state["held"].set()
            await state["release"].wait()

    async def start_holding() -> None:
        state["held"], state["release"] = asyncio.Event(), asyncio.Event()
        asyncio.ensure_future(hold())
        await state["held"].wait()

    asyncio.run_coroutine_threadsafe(start_holding(), loop).result(10)
    conflicting_pr(live, 322)
    set_resolver(live, Resolver("# demo\nresolved\n"))
    try:
        assert merge_started(live, 322) == {322: "merging"}
        deadline = time.monotonic() + 15
        while True:
            steps = [s for s in stage(live, 322)["steps"] if s["name"] == "Rebase"]
            if steps and steps[0]["detail"] == "Waiting for the git lock (restack of #333).":
                break
            assert time.monotonic() < deadline, "the Rebase step never said the lock was taken"
            time.sleep(0.05)
    finally:
        loop.call_soon_threadsafe(state["release"].set)
    wait_for_stages(live)
    assert merge_manager.merge_states(ctx_of(live).engine)[322] == "merged"


def test_a_repo_with_ci_and_no_merge_tests_value_skips_the_tests_after_a_rebase(live, stage_env):
    ran, _, pushes = stage_env
    root = ctx_of(live).project.root
    wf = root / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "ci.yml").write_text("on:\n  pull_request:\njobs: {}\n")
    merge_tests_default.refresh(ctx_of(live).project)  # the settings load (or a setup) recomputes the cached default
    pr = conflicting_pr(live, 361)
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))

    assert merge(live, 361) == {361: "merged"}

    assert ran == []  # the computed default is ci: no targeted tests, no Fix after rebase rounds
    rec = stage(live, 361)
    names = [s["name"] for s in rec["steps"]]
    assert not any(n.startswith("Fix after rebase") for n in names)
    tests_step = next(s for s in rec["steps"] if s["name"] == "Tests")
    assert tests_step["status"] == "skipped" and tests_step["detail"] == merge_stage.TESTS_IN_CI
    assert "Not run here" in merge_stage.TESTS_IN_CI
    assert pushes == [("mifal/issue-361", True)]
    assert state_of(live, pr) == "merged"


def test_tests_in_ci_rebases_a_behind_pr_without_local_tests_and_merges_the_pushed_head(live, stage_env):
    """#838: behind -> rebase -> push -> the one CI on that head -> merge; `merge_tests` is unset and follows `tests_in`."""
    from mifal.schemas import RepoSettings
    from mifal.settings import save_repo_settings

    ran, _, pushes = stage_env
    save_repo_settings(ctx_of(live).project, RepoSettings(tests_in="ci"))
    pr = clean_pr(live, 362)
    land_on_main(live, "another change (#498)")

    assert merge(live, 362) == {362: "merged"}

    assert ran == []  # no local test command
    steps = stage(live, 362)["steps"]
    tests_step = next(s for s in steps if s["name"] == "Tests")
    assert tests_step["status"] == "skipped" and tests_step["detail"] == merge_stage.TESTS_IN_CI
    assert pushes == [("mifal/issue-362", True)]
    assert state_of(live, pr) == "merged"


def test_tests_in_ci_merges_an_up_to_date_pr_at_once_with_no_rebase_push_or_tests(live, stage_env):
    from mifal.schemas import RepoSettings
    from mifal.settings import save_repo_settings

    ran, _, pushes = stage_env
    save_repo_settings(ctx_of(live).project, RepoSettings(tests_in="ci"))
    pr = clean_pr(live, 363)

    assert merge(live, 363) == {363: "merged"}

    assert ran == [] and pushes == []
    assert not any(s["name"].startswith(("Tests", "Push")) for s in stage(live, 363)["steps"])
    assert state_of(live, pr) == "merged"


def test_moved_by_reads_the_pr_named_by_the_tip_commit_without_listing_every_merged_pr():
    import asyncio
    from types import SimpleNamespace

    from mifal.merge_stage import MergeStage

    listed = []
    hub = SimpleNamespace(
        list_prs=lambda *a, **k: listed.append(1) or [],
        get_pr=lambda n: SimpleNamespace(number=n, state="merged", base="main"),
    )
    git = SimpleNamespace(fetch=lambda b: None, commits_ahead=lambda base, head: [("abc1234", "Add the thing (#57)")])
    stage = SimpleNamespace(hub=hub, git=git, req=SimpleNamespace(pr=9))
    assert asyncio.run(MergeStage._moved_by(stage, SimpleNamespace(base="main"))) == "#57"
    assert listed == []


def test_the_merge_of_a_flaky_fix_stores_the_cause_line_of_its_coder(live):
    """#1518: the line the Coder ended with goes to the registry row in the write that marks the test fixed; a round that
    came later without the line does not lose it."""
    from mifal import flaky

    engine = ctx_of(live).engine
    flaky.record_flake(engine, "tests/a.py::test_race", pr=1, head="x", run_url="", source="retry")
    flaky.set_fix_ticket(engine, "tests/a.py::test_race", 61)
    first = coder_step(4, "Fixes the race.")
    first.flaky_cause = "Two runs raced to the same step."
    flaky.set_fix_proof(engine, ["tests/a.py::test_race"], True)
    seed_with_steps(live, 61, [first, coder_step(9, "Review notes.")])

    assert merge(live) == {61: "merged"}

    row = flaky.get(engine, "tests/a.py::test_race")
    assert row.state == "fixed" and row.cause == "Two runs raced to the same step." and row.cause_at is not None


def test_the_merge_of_a_flaky_fix_without_the_cause_line_still_marks_it_fixed(live):
    from mifal import flaky

    engine = ctx_of(live).engine
    flaky.record_flake(engine, "tests/a.py::test_race", pr=1, head="x", run_url="", source="retry")
    flaky.set_fix_ticket(engine, "tests/a.py::test_race", 62)
    flaky.set_fix_proof(engine, ["tests/a.py::test_race"], True)
    seed_with_steps(live, 62, [coder_step(4, "Fixes the race.")])

    assert merge(live) == {62: "merged"}

    row = flaky.get(engine, "tests/a.py::test_race")
    assert row.state == "fixed" and row.cause == ""


def _left_out_setup(live, stage_env, monkeypatch, number: int, outputs: dict[str, tuple[int, str]]):
    """#1527 + #1526: a work PR whose listed commands answer as `outputs` says; the contract test `web/src/a.test.ts` of another
    ticket is left out."""
    from types import SimpleNamespace

    from mifal import merge_ci
    from mifal.runtime import integration

    ran, _, _ = stage_env

    async def shell(command, *, cwd, env, timeout_s, cap=0):
        ran.append((command, cwd))
        code, text = next((v for k, v in outputs.items() if k in command), (0, "1 passed"))
        return ShellResult(code, text)

    monkeypatch.setattr(merge_stage, "run_shell", shell)
    monkeypatch.setattr(merge_stage.MergeStage, "_no_wait", lambda self: True)
    monkeypatch.setattr(integration, "autonomous_umbrella", lambda engine, ticket: 1)
    monkeypatch.setattr(integration, "test_list", lambda engine, umbrella: [
        (["feature.py"], "make web-check"), (["feature.py"], "make server-check")])
    monkeypatch.setattr(merge_ci, "_left_out_promises",
                        lambda *a: [SimpleNamespace(check="web/src/a.test.ts::moves", id="C2")])
    conflicting_pr(live, number)
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))
    return ran


def test_a_listed_command_red_only_on_a_left_out_non_pytest_test_does_not_block_the_work_pr(live, stage_env, monkeypatch):
    ran = _left_out_setup(live, stage_env, monkeypatch, 370,
                          {"web-check": (1, "FAIL src/a.test.ts > moves\nTests  1 failed")})

    assert merge(live, 370) == {370: "merged"}

    assert [c for c, _ in ran][:2] == ["(make web-check)", "(make server-check)"]  # the one after the red one still ran


def test_a_listed_command_red_on_another_test_still_blocks_the_work_pr(live, stage_env, monkeypatch):
    _left_out_setup(live, stage_env, monkeypatch, 371,
                    {"web-check": (1, "FAIL src/a.test.ts > moves\nFAIL src/b.test.ts > mine\n")})

    assert merge(live, 371) == {371: "merge_failed"}


def test_a_listed_command_whose_failure_cannot_be_read_still_blocks_the_work_pr(live, stage_env, monkeypatch):
    _left_out_setup(live, stage_env, monkeypatch, 372, {"web-check": (1, "something broke")})

    assert merge(live, 372) == {372: "merge_failed"}


def test_the_merge_stage_leaves_other_tickets_go_tests_out_of_the_env_and_of_a_command_with_its_own_goflags(live, stage_env, monkeypatch):
    """#1563: `GOFLAGS=-skip=...` for the Go tests of other tickets, with the flags that were there kept."""
    from types import SimpleNamespace

    from mifal import merge_ci
    from mifal.runtime import integration, umbrella_contract

    ran, _, _ = stage_env
    seen: list[tuple[str, dict]] = []

    async def shell(command, *, cwd, env, timeout_s, cap=0):
        ran.append((command, cwd))
        seen.append((command, env))
        return ShellResult(0, "1 passed")

    monkeypatch.setattr(merge_stage, "run_shell", shell)
    monkeypatch.setattr(merge_stage.MergeStage, "_no_wait", lambda self: True)
    monkeypatch.setattr(integration, "autonomous_umbrella", lambda engine, ticket: 1)
    monkeypatch.setattr(integration, "test_list", lambda engine, umbrella: [
        (["feature.py"], "GOFLAGS=-race go test ./..."), (["feature.py"], "cd go && go test ./...")])
    monkeypatch.setattr(merge_ci, "_left_out_promises", lambda *a: [SimpleNamespace(check="go/a_test.go::TestB", id="C2")])
    monkeypatch.setattr(umbrella_contract, "go_skip", lambda *a: "^TestB$")
    monkeypatch.setenv("GOFLAGS", "-mod=vendor")
    conflicting_pr(live, 373)
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))

    assert merge(live, 373) == {373: "merged"}

    by_command = {c: e for c, e in seen}
    own = next(c for c in by_command if "GOFLAGS=" in c)
    assert "-race -skip=^TestB$" in own  # the command that sets GOFLAGS itself carries the skip in its text
    assert all(e["GOFLAGS"] == "-mod=vendor -skip=^TestB$" for e in by_command.values())  # the rest gets it from the env
