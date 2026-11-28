"""The merge stage (real git, fake GitHub): rebase on conflict, targeted tests, force-push, wait for checks, merge."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from api_helpers import ctx_of
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_verified_sha import write_verified
from test_merge_manager import (  # noqa: F401  (fixtures)
    board_card, fake, merge, merge_manager, merge_on, merge_started, seed, state_of, wait_for_stages,
)

from mifal import merge_stage
from mifal.profile import save_profile
from mifal.runtime.checks_runner import ShellResult
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.ports import AgentResult
from mifal.schemas import RepoProfile, RunRecord, VerifiedCommand

PYTEST = "python -m pytest -q"


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def conflicting_pr(live, number: int, level: str = "low") -> int:
    """A PR whose branch changes README.md, `feature.py` and its test, while main changed README.md too: it conflicts."""
    pr = seed(live, number, level)
    root = ctx_of(live).project.root
    branch = f"mifal/issue-{number}"
    (root / "tests").mkdir(exist_ok=True)
    (root / "tests" / "test_unrelated.py").write_text("def test_unrelated():\n    pass\n")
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


def set_resolver(live, resolver: Resolver) -> None:
    ctx_of(live).runtime.ports.agents = resolver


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
        "Rebase", "Resolve conflict (Coder)", "Tests", "Push", "Checks", "Merge"]
    assert len(resolver.requests) == 1 and resolver.requests[0].role == "coder"
    assert "README.md" in resolver.requests[0].prompt
    # only the tests of the PR's files (test_feature.py imports feature.py; test_other.py is itself changed), not the
    # whole suite: test_unrelated.py stays out
    assert [c for c, _ in ran] == [f"{PYTEST} tests/test_feature.py tests/test_other.py"]
    # pushed with a lease; the branch on origin is main plus the branch's commit
    assert pushes == [("mifal/issue-301", True)]
    git(root, "fetch", "-q", "origin")
    new_tip = git(root, "rev-parse", "origin/mifal/issue-301")
    assert new_tip != old_tip
    assert git(root, "merge-base", "origin/main", new_tip) == git(root, "rev-parse", "origin/main")
    assert board_card(live, 301)["merge_state"] == "merged"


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
    assert tests_step["status"] == "skipped" and "full suite runs in GitHub" in tests_step["detail"]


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
    assert [s.name for s in rec.steps] == ["Rebase", "Resolve conflict (Coder)", "Tests", "Push", "Checks", "Merge"]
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
    assert rec.status == "failed" and rec.category == "error" and rec.finished_at
    assert [(s.status, bool(s.finished_at)) for s in rec.steps] == [("succeeded", True), ("failed", True)]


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
    pr = conflicting_pr(live, 340)
    engine = ctx_of(live).engine
    flaky.record_flake(engine, "tests/test_feature.py::test_it", pr=1, head="x", run_url="", source="rerun")
    flaky.quarantine(engine, "tests/test_feature.py::test_it")
    set_resolver(live, Resolver("# demo\nfrom main\nfrom the branch\n"))

    assert merge(live, 340) == {340: "merged"}

    assert [c for c, _ in ran] == [
        f"{PYTEST} tests/test_feature.py tests/test_other.py --deselect tests/test_feature.py::test_it"]
    tests_step = next(s for s in stage(live, 340)["steps"] if s["name"] == "Tests")
    assert "Quarantined, not blocking: tests/test_feature.py::test_it" in tests_step["detail"]
