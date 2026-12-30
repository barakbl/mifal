"""Main moved during the run and merges cleanly (#1314): when GitHub CI is about to start on a new head anyway, the run
brings main in first, so the merge stage finds the branch up to date. Real git with a bare origin, fake GitHub."""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from engine_stubs import Harness
from test_ci_node import ci_harness, ci_steps, still_clock  # noqa: F401 - autouse clock
from test_main_moved import Hooked, someone
from test_stacked_runs import coder, git

from mifal import merge_manager as mm
from mifal.runtime import executor as executor_mod
from mifal.runtime.executor import RunExecutor
from mifal.runtime.ports import GhCheck
from mifal.schemas import VerifiedCommand
from mifal.schemas.repos import RepoProfile
from mifal.vcs.git import GitCli

RED = [GhCheck(name="server", state="failure", url="")]
GREEN = [GhCheck(name="server", state="success", url="")]


async def run_with_ci(h: Harness, reds: int = 0, on_start: Any = None) -> list[str]:
    """CI of the fake repo: every PR head gets checks as soon as it exists (the first `reds` of them red).
    `on_start(head)` runs when the checks of a head are set. Returns the heads that got checks."""
    heads: list[str] = []
    stop = asyncio.Event()

    async def ci() -> None:
        while not stop.is_set():
            for pr in h.gh.state.prs:
                real = await asyncio.to_thread(subprocess.run, ["git", "rev-parse", "--verify", "-q", "mifal/issue-1"],
                                               cwd=h.bare, capture_output=True, text=True)
                if real.returncode == 0 and real.stdout.strip() != pr.head_sha:
                    h.gh.set_head_sha(pr.number, real.stdout.strip())  # what GitHub does when the branch is pushed
                if pr.head_sha not in heads and not h.gh.list_checks(pr.head_sha):
                    heads.append(pr.head_sha)
                    if on_start:
                        await asyncio.to_thread(on_start, pr.head_sha)
                    h.gh.set_checks(pr.head_sha, RED if len(heads) <= reds else GREEN)
            await asyncio.sleep(0.005)

    task = asyncio.create_task(ci())
    try:
        await h.rt.start()
        h.issue()
        await h.run_to_idle(120)
    finally:
        stop.set()
        await task
    return heads


def messages(h: Harness) -> list[str]:
    return [e["message"] for e in h.events(1)]


def test_main_that_moved_before_the_first_ci_is_brought_in_in_round_1(tmp_path):
    async def main():
        h = ci_harness(tmp_path, responses=[coder(1, "mine.txt", "mine\n")])
        push = someone(h)
        h.ports.agents = Hooked(h, before=lambda n: push("theirs.txt", "theirs (#7)\n"))
        heads = await run_with_ci(h)
        rec = h.record(1)
        await h.rt.stop()
        return h, rec, heads

    h, rec, heads = asyncio.run(main())
    main_sha = git(h.bare, "rev-parse", "main")
    assert rec.status == "succeeded", rec.error
    assert rec.clean_merges == [main_sha] and rec.main_merges == [] and rec.base_sha == main_sha
    assert len(heads) == 1 and len(ci_steps(h, 1)) == 1  # CI ran once, on a head that holds main
    assert git(h.bare, "merge-base", "--is-ancestor", main_sha, "mifal/issue-1") == ""
    assert "Brought in main (1 commit) before CI" in messages(h)


def test_like_1308_main_moves_during_the_run_ci_fails_the_coder_fixes_and_ci_runs_once_on_the_merged_head(tmp_path):
    async def main():
        h = ci_harness(tmp_path, responses=[coder(1, "mine.txt", "mine {attempt}\n")])
        push = someone(h)
        moved: list[str] = []
        h.ports.agents = hook = Hooked(h)

        def move_main(head: str) -> None:  # main moves once the first CI runs: seen when the fix is done
            if not moved:
                moved.append(push("theirs.txt", "theirs\n"))

        heads = await run_with_ci(h, reds=1, on_start=move_main)
        rec = h.record(1)
        await h.rt.stop()
        return h, rec, heads, moved, hook

    h, rec, heads, moved, hook = asyncio.run(main())
    assert rec.status == "succeeded", rec.error
    assert len(hook.prompts) == 2 and rec.clean_merges == moved and rec.main_merges == []
    assert len(heads) == 2  # the red one, and one green one that holds main: no third round
    assert git(h.bare, "merge-base", "--is-ancestor", moved[0], "mifal/issue-1") == ""
    assert [s.outcome for s in ci_steps(h, 1)] == ["fail", "pass"]


def test_main_that_moves_after_ci_started_is_left_to_the_merge_stage(tmp_path):
    async def main():
        h = ci_harness(tmp_path, responses=[coder(1, "mine.txt", "mine\n")])
        push = someone(h)
        heads = await run_with_ci(h, on_start=lambda head: push("theirs.txt", "theirs\n"))
        rec = h.record(1)
        await h.rt.stop()
        return h, rec, heads

    h, rec, heads = asyncio.run(main())
    assert rec.status == "succeeded", rec.error
    assert rec.clean_merges == [] and len(heads) == 1
    assert git(h.bare, "rev-list", "--merges", "--count", "main..mifal/issue-1") == "0"
    assert git(h.bare, "rev-list", "--count", "mifal/issue-1..main") == "1"  # still behind: the merge stage rebases


def test_main_that_moves_between_the_local_checks_and_ci_is_merged_and_the_checks_do_not_run_again(tmp_path):
    async def main():
        h = ci_harness(tmp_path, responses=[coder(1, "mine.txt", "mine\n")])
        push = someone(h)
        inner, moved = h.ports.checks, []

        class Checks:
            async def run(self, req: Any) -> Any:
                out = await inner.run(req)
                if not moved:
                    moved.append(await asyncio.to_thread(push, "theirs.txt", "theirs\n"))
                return out

            def __getattr__(self, name: str) -> Any:
                return getattr(inner, name)

        h.ports.checks = Checks()  # type: ignore[assignment]
        await run_with_ci(h)
        rec = h.record(1)
        await h.rt.stop()
        return h, rec, moved

    h, rec, moved = asyncio.run(main())
    assert rec.status == "succeeded", rec.error
    assert rec.clean_merges == moved and git(h.bare, "merge-base", "--is-ancestor", moved[0], "mifal/issue-1") == ""
    local = [s.node_name for s in rec.steps if s.node_type == "check" and s.check_kind != "ci"]
    assert len(local) == len(set(local))  # each local check ran once


def test_a_merge_that_fails_leaves_the_worktree_clean_and_the_run_goes_on(tmp_path, monkeypatch):
    def boom(self: GitCli, worktree: Path, ref: str) -> list[str]:
        raise executor_mod.GitError("simulated")  # type: ignore[attr-defined]

    async def main():
        h = ci_harness(tmp_path, responses=[coder(1, "mine.txt", "mine\n")])
        push = someone(h)
        h.ports.agents = Hooked(h, before=lambda n: push("theirs.txt", "theirs\n"))
        monkeypatch.setattr(GitCli, "merge_in", boom)
        await run_with_ci(h)
        rec = h.record(1)
        await h.rt.stop()
        return h, rec

    if not hasattr(executor_mod, "GitError"):
        from mifal.vcs.git import GitError

        monkeypatch.setattr(executor_mod, "GitError", GitError, raising=False)
    h, rec = asyncio.run(main())
    assert rec.status == "succeeded", rec.error
    assert any(m.startswith("Could not bring in main before CI") for m in messages(h))
    assert git(h.paths.worktree("1"), "status", "--porcelain") == ""


def test_three_clean_merges_leave_the_limit_for_conflicts_untouched(tmp_path):
    async def main():
        h = ci_harness(tmp_path, responses=[coder(1, "mine.txt", "mine {attempt}\n")])
        push = someone(h)
        h.ports.agents = Hooked(h, before=lambda n: push(f"theirs{n}.txt", "x\n"))  # main moves before every round
        await run_with_ci(h, reds=2)
        rec = h.record(1)
        await h.rt.stop()
        return rec

    rec = asyncio.run(main())
    assert rec.status == "succeeded", rec.error
    assert len(rec.clean_merges) == 3 and rec.main_merges == []


def test_clean_merges_are_limited_per_run(tmp_path, monkeypatch):
    monkeypatch.setattr(executor_mod, "_CLEAN_MERGES_MAX", 1)

    async def main():
        h = ci_harness(tmp_path, responses=[coder(1, "mine.txt", "mine {attempt}\n")])
        push = someone(h)
        h.ports.agents = Hooked(h, before=lambda n: push(f"theirs{n}.txt", "x\n"))
        await run_with_ci(h, reds=1)
        rec = h.record(1)
        await h.rt.stop()
        return h, rec

    h, rec = asyncio.run(main())
    assert rec.status == "succeeded", rec.error
    assert len(rec.clean_merges) == 1 and rec.main_merges == []  # the second main stays for the merge stage
    assert git(h.bare, "rev-list", "--count", "mifal/issue-1..main") == "1"


@pytest.mark.parametrize("off", ["rule", "no_ci"])
def test_nothing_is_merged_when_the_merge_stage_would_not_need_it(tmp_path, off):
    async def main():
        if off == "no_ci":
            h = Harness(tmp_path, responses=[coder(1, "mine.txt", "mine\n")])
        else:
            h = ci_harness(tmp_path, responses=[coder(1, "mine.txt", "mine\n")])
            rules = mm.get_rules(h.engine, "default")
            mm.set_rules(h.engine, "default", rules.model_copy(update={"require_up_to_date": False}))
        push = someone(h)
        h.ports.agents = Hooked(h, before=lambda n: push("theirs.txt", "theirs\n"))
        if off == "no_ci":
            await h.rt.start()
            h.issue()
            await h.run_to_idle(120)
        else:
            await run_with_ci(h)
        rec = h.record(1)
        await h.rt.stop()
        return h, rec

    h, rec = asyncio.run(main())
    assert rec.status == "succeeded", rec.error
    assert rec.clean_merges == [] and git(h.bare, "rev-list", "--merges", "--count", "main..mifal/issue-1") == "0"


def test_a_branch_with_carried_commits_is_left_alone(tmp_path, monkeypatch):
    import mifal.runtime.stack as stack

    async def carried(*a: Any, **k: Any) -> Any:
        return (True, [])

    def sync_carried(*a: Any, **k: Any) -> Any:
        return (True, [])

    monkeypatch.setattr(stack, "carried_anywhere", sync_carried)

    async def main():
        h = ci_harness(tmp_path, responses=[coder(1, "mine.txt", "mine\n")])
        push = someone(h)
        h.ports.agents = Hooked(h, before=lambda n: push("theirs.txt", "theirs\n"))
        await run_with_ci(h)
        rec = h.record(1)
        await h.rt.stop()
        return h, rec

    h, rec = asyncio.run(main())
    assert rec.clean_merges == [] and git(h.bare, "rev-list", "--merges", "--count", "main..mifal/issue-1") == "0"


def test_a_stacked_run_is_left_alone():
    ex = object.__new__(RunExecutor)
    ex.record = SimpleNamespace(stack_on=5, kind="issue", clean_merges=[], main_merges=[], base_branch="main")  # type: ignore[assignment]
    ex.env = SimpleNamespace(ports=SimpleNamespace(git=object()))  # type: ignore[assignment]
    ex.graph, ex._tasks = object(), set()  # type: ignore[assignment]
    acts = [object()]
    assert asyncio.run(ex._main_conflict_first(acts)) is acts  # type: ignore[arg-type]
    assert ex.record.clean_merges == []


@pytest.mark.parametrize("lock", [True, False])
def test_the_setup_runs_again_only_when_main_changed_a_file_it_installs_from(tmp_path, monkeypatch, lock):
    from mifal import profile as repo_profile

    async def main():
        h = ci_harness(tmp_path, responses=[coder(1, "mine.txt", "mine\n")])
        push = someone(h)
        repo_profile.save_profile(h.project, RepoProfile(
            status="verified", install=VerifiedCommand(kind="install", command="echo installed"),  # type: ignore[arg-type]
        ))
        h.ports.agents = Hooked(h, before=lambda n: push("package-lock.json" if lock else "theirs.txt", "{}\n"))
        await run_with_ci(h)
        rec = h.record(1)
        await h.rt.stop()
        return h, rec

    h, rec = asyncio.run(main())
    assert rec.status == "succeeded", rec.error
    ran = [m for m in messages(h) if m.startswith("Setting up the worktree")]
    assert len(ran) == (2 if lock else 1)


# ---- approvals and the diff stay the ticket's own ---------------------------------------------------------------------


def sh(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


def put(cwd: Path, path: str, text: str, msg: str) -> str:
    (cwd / path).parent.mkdir(parents=True, exist_ok=True)
    (cwd / path).write_text(text)
    sh(cwd, "add", "-A")
    sh(cwd, "commit", "-q", "-m", msg)
    return sh(cwd, "rev-parse", "HEAD")


def reviewer_stub(repo: Path, reviewed_base: str, reviewed_sha: str, base_sha: str, paths: list[str] | None):
    class Stub(RunExecutor):
        worktree = repo  # type: ignore[assignment]

    ex = object.__new__(Stub)
    step = SimpleNamespace(node_id="rev", index=2)
    last = SimpleNamespace(node_id="rev", index=1, status="succeeded", verdict="approve", approved_round=1, attempt=1,
                           reviewed_sha=reviewed_sha, reviewed_base=reviewed_base, reviewed_criteria=None)
    ex.record = SimpleNamespace(kind="issue", steps=[last, step], base_sha=base_sha, base_branch="main")  # type: ignore[assignment]
    ex._issue = None
    ex.env = SimpleNamespace(ports=SimpleNamespace(git=GitCli(repo)))  # type: ignore[assignment]
    ex._join_after = lambda node_id: SimpleNamespace(lean_review_rounds=True)  # type: ignore[method-assign]
    return ex, step, SimpleNamespace(paths=paths)


@pytest.mark.parametrize("paths", [None, ["web/**"]])
@pytest.mark.parametrize("coder_change", [False, True])
def test_an_approval_stands_after_a_clean_merge_unless_the_coder_changed_a_file_under_its_paths(tmp_path, paths, coder_change):
    repo = tmp_path / "r"
    repo.mkdir()
    sh(repo, "init", "-q", "-b", "main")
    base = put(repo, "README.md", "x\n", "root")
    sh(repo, "checkout", "-q", "-b", "feature")
    reviewed = put(repo, "web/own.js", "own\n", "ticket")
    sh(repo, "checkout", "-q", "main")
    main_sha = put(repo, "web/theirs.js", "theirs\n", "main moves")
    sh(repo, "checkout", "-q", "feature")
    sh(repo, "merge", "-q", "--no-edit", "main")
    if coder_change:
        put(repo, "web/own.js", "own, fixed\n", "fix")
    ex, step, node = reviewer_stub(repo, base, reviewed, main_sha, paths)
    kept, _why = asyncio.run(ex._kept_approval(step, node))  # type: ignore[arg-type]
    assert (kept is None) == (coder_change and paths is not None)


def test_the_diff_of_the_ticket_holds_none_of_mains_files_after_the_merge(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    sh(repo, "init", "-q", "-b", "main")
    put(repo, "README.md", "x\n", "root")
    sh(repo, "checkout", "-q", "-b", "feature")
    put(repo, "own.txt", "own\n", "ticket")
    sh(repo, "checkout", "-q", "main")
    main_sha = put(repo, "theirs.txt", "theirs\n", "main moves")
    sh(repo, "checkout", "-q", "feature")
    sh(repo, "merge", "-q", "--no-edit", "main")
    assert [n for n, _, _ in GitCli(repo).diff_stat(repo, main_sha, "HEAD")] == ["own.txt"]  # `base_sha` = main's head
