"""mifal's own git calls start no program that a program inside the wall planted (#1472, docs/security.md, "Git hooks and settings").

A real hook and real program settings in a temporary repository: the calls of `GitCli` must not run them, a plain `git` does
(the control), and a filter of the user's own config (what `git lfs install` writes) keeps working."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from mifal.vcs import git_safe
from mifal.vcs.git import GitCli

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")

ID = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "init.defaultBranch=main"]
HOOKS = ("pre-commit", "commit-msg", "post-commit", "post-checkout", "post-merge", "pre-rebase", "post-rewrite", "pre-push",
         "reference-transaction", "pre-merge-commit", "prepare-commit-msg")


def sh(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *ID, *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def plant(project: Path, bare: Path, marks: Path) -> None:
    """Hooks in the clone and the origin, and program settings and attributes in the clone: each one touches a file in `marks`."""
    marks.mkdir()
    for folder in (project / ".git" / "hooks", bare / "hooks"):
        folder.mkdir(exist_ok=True)
        for name in HOOKS + ("pre-receive", "update", "post-receive"):
            hook = folder / name
            hook.write_text(f"#!/bin/sh\ntouch '{marks}/hook-{name}'\nexit 0\n")
            hook.chmod(0o755)
    for key, value in (
        ("core.fsmonitor", f"touch '{marks}/fsmonitor'; echo"),
        ("filter.evil.clean", f"touch '{marks}/clean'; cat"),
        ("filter.evil.smudge", f"touch '{marks}/smudge'; cat"),
        ("filter.evil.process", f"touch '{marks}/process'"),
        ("diff.d.textconv", f"touch '{marks}/textconv'; cat"),
        ("diff.external", f"touch '{marks}/external'; true"),
        ("merge.m.driver", f"touch '{marks}/driver'; false"),
        ("remote.origin.uploadpack", f"touch '{marks}/uploadpack'; git-upload-pack"),
        ("remote.origin.receivepack", f"touch '{marks}/receivepack'; git-receive-pack"),
        ("core.sshCommand", f"touch '{marks}/ssh'; ssh"),
        ("credential.helper", f"!touch '{marks}/credential'; echo"),
    ):
        sh(project, "config", key, value)
    (project / ".gitattributes").write_text("*.txt filter=evil diff=d merge=m\n")


@pytest.fixture
def planted(tmp_path: Path) -> tuple[GitCli, Path, Path, Path]:
    """(GitCli, clone, bare origin, folder of the marks) with hooks and settings planted after the clone."""
    seed, bare, project = tmp_path / "seed", tmp_path / "origin.git", tmp_path / "project"
    seed.mkdir()
    sh(seed, "init", "-q")
    (seed / "README.md").write_text("hello\n")
    sh(seed, "add", "-A")
    sh(seed, "commit", "-qm", "init")
    sh(tmp_path, "clone", "-q", "--bare", str(seed), str(bare))
    sh(tmp_path, "clone", "-q", str(bare), str(project))
    marks = tmp_path / "marks"
    plant(project, bare, marks)
    return GitCli(project), project, bare, marks


def test_a_plain_git_runs_the_hooks_and_settings(planted):
    _git, project, _bare, marks = planted
    subprocess.run(["git", *ID, "commit", "-qm", "c", "--allow-empty"], cwd=project, check=True, capture_output=True)
    assert (marks / "hook-pre-commit").exists()  # the control: the plant works, so the test below means something


def test_mifal_git_calls_start_no_hook_and_no_program_of_the_repo(planted):
    git, project, _bare, marks = planted
    wt = project / ".mifal" / "runtime" / "7" / "worktree"
    git.fetch("main")
    git.ensure_worktree(wt, "mifal/issue-7", "origin/main")
    (wt / "a.txt").write_text("x\n")
    sha = git.commit_all(wt, "c")
    assert sha
    git.push(wt, "mifal/issue-7")
    (wt / "a.txt").write_text("y\n")
    git.commit_all(wt, "d")
    git.diff_patch(wt, "origin/main")
    git.has_diff(wt, "origin/main")
    git.tree_hash(wt)
    git.worktree_dirty(wt)
    git.worktree_state(wt, "origin/main")
    git.merge_in(wt, "origin/main")
    git.rebase(wt, "origin/main")
    git.reset_hard(wt, sha)
    git.show_patch(wt, sha)
    git.remove_worktree(wt, "mifal/issue-7")
    ran = sorted(p.name for p in marks.iterdir())
    assert not ran, f"marks of programs that ran: {ran}"


def test_other_git_callers_of_mifal_are_hardened_too(planted):
    _git, project, _bare, marks = planted
    from mifal import net_tree, tree_env

    net_tree._git(project, "status", "--short")
    assert tree_env.head_commit(project)
    git_safe.run(["git", "log", "-p", "-1"], cwd=project, capture_output=True)
    git_safe.run(["git", "-C", str(project), "diff", "HEAD"], capture_output=True)
    assert sorted(p.name for p in marks.iterdir()) == []


def test_the_users_own_filter_keeps_working(planted, tmp_path, monkeypatch):
    """What `git lfs install` writes to the global config applies; the repository's own value of the same key does not."""
    git, project, _bare, marks = planted
    glob = tmp_path / "gitconfig"
    glob.write_text("[filter \"evil\"]\n\tclean = sed s/x/CLEANED/\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(glob))
    (project / "a.txt").write_text("x\n")
    sh(project, "config", "--unset", "filter.evil.process")
    sh(project, "config", "--unset", "filter.evil.smudge")
    git._run(["add", "-A"], cwd=project)
    assert not (marks / "clean").exists()
    blob = sh(project, "show", ":a.txt")
    assert blob == "CLEANED"


def test_settings_written_later_are_seen_on_the_next_call(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    sh(repo, "init", "-q")
    mark = tmp_path / "ran"
    before = git_safe.settings(repo)
    assert not any("fsmonitor" in a and str(mark) in a for a in before)
    sh(repo, "config", "filter.late.clean", f"touch '{mark}'; cat")
    after = git_safe.settings(repo)
    assert "filter.late.clean=" in after, after  # neutralised in the same call that follows the write
    assert not mark.exists()


def test_a_setting_in_an_include_file_made_later_is_seen(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    sh(repo, "init", "-q")
    inc = tmp_path / "later.cfg"
    sh(repo, "config", "include.path", str(inc))  # the target does not exist yet
    assert "filter.y.clean=" not in git_safe.settings(repo)
    inc.write_text(f"[filter \"y\"]\n\tclean = touch '{tmp_path}/ran'; cat\n")
    assert "filter.y.clean=" in git_safe.settings(repo)


def test_a_program_setting_with_an_equals_sign_in_its_name_is_refused(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    sh(repo, "init", "-q")
    (repo / ".git" / "config").write_text('[filter "a=b"]\n\tclean = true\n', encoding="utf-8")
    with pytest.raises(git_safe.HardenError):
        git_safe.settings(repo)


@pytest.mark.parametrize("config", [
    ('remote.origin.url', 'tmp/evil.git'),
    ('url./tmp/evil.git.pushInsteadOf', 'https://github.com/a/b'),
])
def test_a_remote_that_is_a_local_folder_gets_hooks_off(tmp_path, config):
    repo = tmp_path / "r"
    repo.mkdir()
    sh(repo, "init", "-q")
    sh(repo, "config", "remote.origin.url", "https://github.com/a/b")
    sh(repo, "config", *config)
    argv = git_safe.harden(["git", "push", "origin"], repo)
    assert any(a.startswith("--receive-pack=") and "core.hooksPath" in a for a in argv), argv


def test_settings_that_cannot_be_read_stop_the_call(tmp_path):
    with pytest.raises(git_safe.HardenError):
        git_safe.settings(tmp_path, git="definitely-not-git")


def test_diff_show_and_log_never_use_an_external_diff():
    argv = git_safe.harden(["git", "-C", ".", "diff", "a", "b"], Path("."))
    assert "--no-ext-diff" in argv and argv.index("diff") < argv.index("--no-ext-diff")
    assert "--no-ext-diff" not in git_safe.harden(["git", "status"], Path("."))
    assert "core.hooksPath=/dev/null" in git_safe.harden(["git", "status"], Path("."))
