"""#929: the merge stage rebuilds a branch that holds merge commits or another ticket's commits instead of rebasing it,
and runs lint, typecheck and a duplicate guard on a conflict fix before it pushes. Real git, fake GitHub."""

from __future__ import annotations

from pathlib import Path

import pytest

from api_helpers import ctx_of
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import merge, merge_on, seed  # noqa: F401  (merge_on: autouse fixture)
from test_merge_stage import (  # noqa: F401  (fixtures and helpers)
    PYTEST, Resolver, conflicting_pr, git, land_on_main, set_resolver, stage, stage_env, step_names,
)

from mifal import merge_stage
from mifal.profile import save_profile
from mifal.runtime.checks_runner import ShellResult
from mifal.runtime.stack import carried_anywhere
from mifal.schemas import RepoProfile, RunRecord, VerifiedCommand
from mifal.vcs.git import GitCli, GitError


def commit(root: Path, rel: str, text: str, message: str, *, append: bool = False) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text((path.read_text() if append and path.exists() else "") + text)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)


def blocker_branch(live, number: int, blocker: int = 873) -> None:
    """The history of #874: a branch with the commits of blocker #873, its own commit, a merge commit of main and one more
    #873 commit after it. #873 was squash-merged to main (one commit with all of its change)."""
    seed(live, number, "low")
    root = ctx_of(live).project.root
    branch = f"mifal/issue-{number}"
    git(root, "checkout", "-q", "main")
    git(root, "checkout", "-q", "-b", branch)
    commit(root, "shared.py", "def one():\n    return 1\n", f"mifal(#{blocker}): first part")
    commit(root, f"feat{number}.py", "VALUE = 1\n", f"mifal(#{number}): own change")
    git(root, "checkout", "-q", "main")
    commit(root, "early.txt", "landed early\n", "another PR (#10)")
    git(root, "checkout", "-q", branch)
    git(root, "merge", "-q", "--no-edit", "main")
    commit(root, "shared.py", "def two():\n    return 2\n", f"mifal(#{blocker}): second part", append=True)
    git(root, "push", "-q", "-f", "origin", branch)
    git(root, "checkout", "-q", "main")
    commit(root, "shared.py", "def one():\n    return 1\ndef two():\n    return 2\n", f"Blocker (#{blocker})")
    git(root, "push", "-q", "origin", "main")


def test_a_branch_with_a_merge_commit_and_a_squash_merged_blockers_commits_reaches_the_turn_as_its_own_change(live, stage_env):
    _, _, pushes = stage_env
    resolver = Resolver(None)
    blocker_branch(live, 601)
    land_on_main(live, "main moved (#923)")
    set_resolver(live, resolver)
    root = ctx_of(live).project.root
    git(root, "fetch", "-q", "origin")
    old = git(root, "rev-parse", "origin/mifal/issue-601")

    assert merge(live, 601) == {601: "merged"}

    git(root, "fetch", "-q", "origin")
    head = "origin/mifal/issue-601"
    assert resolver.requests == []  # nothing to resolve: the blocker's stale commits were never replayed
    assert git(root, "rev-list", "--count", f"origin/main..{head}") == "1"
    assert git(root, "rev-parse", f"{head}^") == git(root, "rev-parse", "origin/main")  # one commit on main
    assert git(root, "diff", "--name-only", f"origin/main..{head}").split() == ["feat601.py"]  # only the run's own change
    shared = git(root, "show", f"{head}:shared.py")
    assert shared.count("def one") == 1 and shared.count("def two") == 1
    assert "Rebuilt onto main" in stage(live, 601)["steps"][0]["detail"]
    assert pushes == [("mifal/issue-601", True)]
    assert git(root, "for-each-ref", "--format=%(objectname)", "refs/mifal/replaced/") == old  # the old head is kept
    assert "Rebase" in step_names(live, 601)[0]


def lint_profile(live) -> None:
    save_profile(ctx_of(live).project, RepoProfile(status="verified", commands={
        "test": VerifiedCommand(kind="test", command=PYTEST, status="pass"),
        "lint": VerifiedCommand(kind="lint", command="make lint", status="pass")}))


def test_a_conflict_fix_that_leaves_lint_red_goes_back_to_the_coder_and_is_not_pushed(live, stage_env, monkeypatch):
    _, _, pushes = stage_env
    lint_profile(live)
    ran: list[str] = []

    async def shell(command, *, cwd, env, timeout_s, cap=0):
        ran.append(command)
        return ShellResult(1, "x.py:1: E999 broken") if command == "make lint" else ShellResult(0, "1 passed")

    monkeypatch.setattr(merge_stage, "run_shell", shell)
    conflicting_pr(live, 610)
    resolver = Resolver("# demo\nresolved\n")
    set_resolver(live, resolver)
    root = ctx_of(live).project.root
    git(root, "fetch", "-q", "origin")
    before = git(root, "rev-parse", "origin/mifal/issue-610")

    assert merge(live, 610) == {610: "merge_failed"}

    assert ran.count("make lint") == merge_stage.MAX_CHECK_FIX_ROUNDS + 1
    assert len(resolver.requests) == 1 + merge_stage.MAX_CHECK_FIX_ROUNDS  # the conflict, then the fix rounds
    assert "Fix the checks" in resolver.requests[-1].prompt and "E999" in resolver.requests[-1].prompt
    assert pushes == []
    git(root, "fetch", "-q", "origin")
    assert git(root, "rev-parse", "origin/mifal/issue-610") == before
    assert stage(live, 610)["category"] == "conflict" and "local check red" in stage(live, 610)["detail"]


def test_a_lint_that_is_green_after_a_fix_round_lets_the_stage_go_on(live, stage_env, monkeypatch):
    _, _, pushes = stage_env
    lint_profile(live)
    state = {"fixed": False}

    async def shell(command, *, cwd, env, timeout_s, cap=0):
        if command == "make lint":
            return ShellResult(0 if state["fixed"] else 1, "" if state["fixed"] else "lint: unused import")
        return ShellResult(0, "1 passed")

    monkeypatch.setattr(merge_stage, "run_shell", shell)
    conflicting_pr(live, 611)

    class Fixing(Resolver):
        async def run(self, req, on_trace):
            if "Fix the checks" in req.prompt:
                state["fixed"] = True
            return await super().run(req, on_trace)

    resolver = Fixing("# demo\nresolved\n")
    set_resolver(live, resolver)

    assert merge(live, 611) == {611: "merged"}
    assert len(resolver.requests) == 2 and pushes == [("mifal/issue-611", True)]
    assert "Local checks" in step_names(live, 611)


def test_a_conflict_fix_that_writes_a_section_twice_is_stopped_by_the_duplicate_guard(live, stage_env):
    _, _, pushes = stage_env
    conflicting_pr(live, 612)

    class Doubling(Resolver):
        async def run(self, req, on_trace):
            if "Fix the checks" in req.prompt:
                assert "appears twice" in req.prompt
                self.content = "# demo\n## Notes\nresolved\n"
            return await super().run(req, on_trace)

    resolver = Doubling("# demo\n## Notes\none\n## Notes\ntwo\n")
    set_resolver(live, resolver)

    assert merge(live, 612) == {612: "merged"}
    assert len(resolver.requests) == 2 and pushes == [("mifal/issue-612", True)]
    root = ctx_of(live).project.root
    git(root, "fetch", "-q", "origin")
    assert git(root, "show", "origin/mifal/issue-612:README.md").count("## Notes") == 1


def init_repo(path: Path) -> Path:
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    git(path, "config", "user.name", "t")
    git(path, "config", "user.email", "t@e.x")
    commit(path, "a.txt", "a\n", "start")
    return path


def test_carried_anywhere_finds_a_carried_commit_after_the_runs_own_commit_and_one_by_content(tmp_path):
    repo = init_repo(tmp_path / "r")
    git(repo, "checkout", "-q", "-b", "feature")
    commit(repo, "own.txt", "own\n", "mifal(#5): own")
    commit(repo, "late.txt", "late\n", "mifal(#4): carried late")  # named for another ticket, after the own commit
    commit(repo, "same.txt", "same\n", "work without a ticket name")  # unnamed, but main gets the same change
    git(repo, "checkout", "-q", "main")
    commit(repo, "same.txt", "same\n", "Blocker squash (#4)")
    git(repo, "update-ref", "refs/remotes/origin/main", "main")
    git(repo, "checkout", "-q", "feature")
    cli = GitCli(repo)
    ahead = cli.commits_ahead("origin/main", "HEAD", repo)

    shas, other = carried_anywhere(cli, repo, "main", RunRecord.model_construct(ticket="5"), ahead)

    subjects = dict(ahead)
    assert [subjects[s] for s in shas] == ["mifal(#4): carried late", "work without a ticket name"]
    assert other == 4
    assert cli.carried_by_content(repo, "origin/main") == [shas[1]]  # by content, not by the subject


def test_squash_onto_makes_one_commit_with_the_tree_and_merge_abort_is_a_no_op_without_a_merge(tmp_path):
    repo = init_repo(tmp_path / "r")
    git(repo, "checkout", "-q", "-b", "feature")
    commit(repo, "b.txt", "b\n", "one")
    commit(repo, "c.txt", "c\n", "two")
    cli = GitCli(repo)
    cli.merge_abort(repo)
    tree = git(repo, "rev-parse", "HEAD^{tree}")

    head = cli.squash_onto(repo, "main", "squashed")

    assert git(repo, "rev-list", "--count", "main..HEAD") == "1" and git(repo, "rev-parse", "HEAD^{tree}") == tree
    assert head == git(repo, "rev-parse", "HEAD")
    assert cli.squash_onto(repo, "HEAD", "again") is None  # nothing differs from the base: no commit


def test_a_squash_whose_commit_fails_puts_the_branch_back_on_its_old_head(tmp_path):
    """#1570: `git reset --soft` needs no index.lock, `git commit` does. With the lock held the commit fails; the branch
    must not stay on the base with the work only staged."""
    repo = init_repo(tmp_path / "r")
    git(repo, "checkout", "-q", "-b", "feature")
    commit(repo, "b.txt", "b\n", "one")
    commit(repo, "c.txt", "c\n", "two")
    cli = GitCli(repo)
    old, tree = git(repo, "rev-parse", "HEAD"), git(repo, "rev-parse", "HEAD^{tree}")
    lock = repo / ".git" / "index.lock"
    lock.write_text("")

    with pytest.raises(GitError):
        cli.squash_onto(repo, "main", "squashed")
    lock.unlink()

    assert git(repo, "rev-parse", "HEAD") == old and git(repo, "rev-parse", "HEAD^{tree}") == tree
    assert git(repo, "rev-list", "--count", "main..HEAD") == "2"
    assert git(repo, "status", "--porcelain") == ""  # the index is the old tree again: nothing is left staged
