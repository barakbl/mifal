from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from mifal.runtime.ports import Git, GitError
from mifal.vcs.git import GitCli, git_version, parse_github_remote

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")

ENV_ARGS = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "init.defaultBranch=main"]


def sh(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *ENV_ARGS, *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> tuple[GitCli, Path, Path]:
    """(GitCli, project clone, bare origin) with origin/main fetched."""
    bare = tmp_path / "origin.git"
    seed = tmp_path / "seed"
    seed.mkdir()
    sh(seed, "init", "-q")
    (seed / "README.md").write_text("hello\n")
    sh(seed, "add", "-A")
    sh(seed, "commit", "-qm", "init")
    sh(tmp_path, "clone", "-q", "--bare", str(seed), str(bare))
    project = tmp_path / "project"
    sh(tmp_path, "clone", "-q", str(bare), str(project))
    return GitCli(project), project, bare


def wt_path(project: Path) -> Path:
    return project / ".mifal" / "runtime" / "7" / "worktree"


def test_protocol_and_version(repo):
    assert isinstance(repo[0], Git)
    assert git_version()
    assert git_version("definitely-not-git") is None


@pytest.mark.parametrize(("url", "expected"), [
    ("https://github.com/o/r", "o/r"),
    ("https://github.com/o/r.git", "o/r"),
    ("https://user:tok@github.com/o/r.git\n", "o/r"),
    ("git@github.com:o/r.git", "o/r"),
    ("git@github.com:o/r", "o/r"),
    ("ssh://git@github.com/o/r.git", "o/r"),
    ("ssh://git@github.com/o/r", "o/r"),
    ("https://github.com/o/my.repo.git", "o/my.repo"),
    ("https://gitlab.com/o/r.git", None),
    ("git@bitbucket.org:o/r.git", None),
    ("/local/path/repo.git", None),
    ("", None),
])
def test_parse_github_remote(url, expected):
    assert parse_github_remote(url) == expected


def test_origin_repo(repo, tmp_path):
    git, project, _ = repo
    assert git.origin_repo() is None  # local path remote
    sh(project, "remote", "set-url", "origin", "git@github.com:acme/widgets.git")
    assert git.origin_repo() == "acme/widgets"
    sh(project, "remote", "remove", "origin")
    assert git.origin_repo() is None


def test_fetch_rev_parse_remote_branch_exists(repo):
    git, project, _ = repo
    git.fetch("main")
    assert git.rev_parse("origin/main") == sh(project, "rev-parse", "HEAD")
    assert git.remote_branch_exists("main")
    assert not git.remote_branch_exists("nope")
    with pytest.raises(GitError, match="rev-parse"):
        git.rev_parse("does-not-exist")


def test_worktree_new_branch_reuse_and_exclude(repo):
    git, project, _ = repo
    path = wt_path(project)
    git.ensure_worktree(path, "mifal/issue-7", "origin/main")
    assert (path / "README.md").exists()
    assert sh(path, "rev-parse", "--abbrev-ref", "HEAD") == "mifal/issue-7"
    (path / "wip.txt").write_text("keep me")
    git.ensure_worktree(path, "mifal/issue-7", "origin/main")  # reuse: untouched
    assert (path / "wip.txt").exists()
    assert sh(project, "status", "--porcelain") == ""
    git.ensure_worktree(wt_path(project).parent.parent / "8" / "worktree", "mifal/issue-8", "origin/main")
    exclude = (project / ".git" / "info" / "exclude").read_text()
    assert exclude.splitlines().count("/.mifal/runtime/") == 1
    assert exclude.splitlines().count("/.mifal/prod/") == 1  # private to the operator (docs/prod.md)
    assert exclude.splitlines().count("/.mifal/sandbox/") == 1  # so are the sandboxes (docs/sandbox.md)


def test_worktree_existing_local_branch(repo):
    git, project, _ = repo
    sh(project, "branch", "mifal/issue-7", "origin/main")
    path = wt_path(project)
    git.ensure_worktree(path, "mifal/issue-7", "origin/main")
    assert sh(path, "rev-parse", "--abbrev-ref", "HEAD") == "mifal/issue-7"


def test_worktree_remote_only_branch(repo, tmp_path):
    git, project, bare = repo
    other = tmp_path / "other"
    sh(tmp_path, "clone", "-q", str(bare), str(other))
    sh(other, "checkout", "-q", "-b", "mifal/issue-7")
    (other / "feature.txt").write_text("remote work\n")
    sh(other, "add", "-A")
    sh(other, "commit", "-qm", "remote work")
    sh(other, "push", "-q", "origin", "mifal/issue-7")
    git.fetch("mifal/issue-7")
    path = wt_path(project)
    git.ensure_worktree(path, "mifal/issue-7", "origin/main")
    assert (path / "feature.txt").read_text() == "remote work\n"
    assert sh(project, "branch", "--list", "mifal/issue-7")


def test_worktree_reset_recreates_from_base(repo):
    git, project, _ = repo
    path = wt_path(project)
    git.ensure_worktree(path, "mifal/issue-7", "origin/main")
    (path / "x.txt").write_text("x")
    assert git.commit_all(path, "work")
    git.push(path, "mifal/issue-7", force_with_lease=False)  # remote-tracking ref now exists
    git.ensure_worktree(path, "mifal/issue-7", "origin/main", reset=True)
    assert not (path / "x.txt").exists()
    assert git.rev_parse("HEAD", cwd=path) == git.rev_parse("origin/main")


def test_worktree_stale_registration_pruned(repo):
    git, project, _ = repo
    path = wt_path(project)
    git.ensure_worktree(path, "mifal/issue-7", "origin/main")
    shutil.rmtree(path)  # directory gone, registration remains
    git.ensure_worktree(path, "mifal/issue-7", "origin/main")
    assert (path / "README.md").exists()


def test_worktree_leftover_directory_errors_when_not_empty(repo):
    git, project, _ = repo
    path = wt_path(project)
    path.mkdir(parents=True)
    (path / "junk").write_text("x")
    with pytest.raises(GitError, match="not a worktree"):
        git.ensure_worktree(path, "mifal/issue-7", "origin/main")


def test_remove_worktree(repo):
    git, project, _ = repo
    path = wt_path(project)
    git.ensure_worktree(path, "mifal/issue-7", "origin/main")
    (path / "dirty.txt").write_text("x")
    git.remove_worktree(path, delete_branch="mifal/issue-7")
    assert not path.exists()
    assert sh(project, "branch", "--list", "mifal/issue-7") == ""
    git.remove_worktree(path, delete_branch="mifal/issue-7")  # idempotent


def test_commit_patch_stat_diff_push(repo):
    git, project, bare = repo
    path = wt_path(project)
    git.ensure_worktree(path, "mifal/issue-7", "origin/main")
    base = git.rev_parse("origin/main")
    assert git.commit_all(path, "nothing") is None
    assert not git.has_diff(path, base)

    (path / "a.txt").write_text("1\n2\n3\n")
    (path / "README.md").write_text("changed\n")
    (path / "bin.dat").write_bytes(bytes(range(256)) * 4)
    sha = git.commit_all(path, "mifal(#7): coder (step 03)")
    assert sha == git.rev_parse("HEAD", cwd=path)
    assert git.commit_all(path, "again") is None
    assert git.has_diff(path, base)

    patch = git.show_patch(path, sha)
    assert patch.startswith("diff --git") and "+3" in patch
    full = git.diff_patch(path, base)
    assert "diff --git a/a.txt b/a.txt" in full and "+3" in full and "-changed" not in full and "+changed" in full
    stat = dict((p, (a, d)) for p, a, d in git.diff_stat(path, base))
    assert stat == {"a.txt": (3, 0), "README.md": (1, 1), "bin.dat": (0, 0)}

    git.push(path, "mifal/issue-7")
    assert sh(bare, "rev-parse", "mifal/issue-7") == sha
    (path / "a.txt").write_text("again\n")
    sha2 = git.commit_all(path, "more")
    git.push(path, "mifal/issue-7")
    assert sh(bare, "rev-parse", "mifal/issue-7") == sha2


def test_has_diff_false_when_changes_cancel_out(repo):
    git, project, _ = repo
    path = wt_path(project)
    git.ensure_worktree(path, "mifal/issue-7", "origin/main")
    base = git.rev_parse("origin/main")
    (path / "t.txt").write_text("x")
    git.commit_all(path, "add")
    (path / "t.txt").unlink()
    git.commit_all(path, "remove")
    assert not git.has_diff(path, base)


def test_commit_uses_fallback_identity_without_config(repo, tmp_path, monkeypatch):
    git, project, _ = repo
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / "none"))
    for key in ("user.name", "user.email"):
        subprocess.run(["git", "config", "--local", "--unset", key], cwd=project, capture_output=True)
    path = wt_path(project)
    git.ensure_worktree(path, "mifal/issue-7", "origin/main")
    (path / "n.txt").write_text("n")
    sha = git.commit_all(path, "msg")
    assert sh(path, "log", "-1", "--format=%an <%ae>", sha) == "mifal <mifal@users.noreply.github.com>"


def _diverge(git: GitCli, project: Path, bare: Path, tmp_path: Path, *, same_file: bool) -> Path:
    """A worktree on `mifal/issue-7` with one commit, while origin/main moved on (same README line, or another file)."""
    git.ensure_worktree(wt_path(project), "mifal/issue-7", "origin/main")
    wt = wt_path(project)
    (wt / "README.md").write_text("from the branch\n")
    sh(wt, "commit", "-qam", "branch change")
    other = tmp_path / "other"
    sh(tmp_path, "clone", "-q", str(bare), str(other))
    (other / ("README.md" if same_file else "other.txt")).write_text("from main\n")
    sh(other, "add", "-A")
    sh(other, "commit", "-qm", "main change")
    sh(other, "push", "-q", "origin", "HEAD:main")
    git.fetch("main")
    return wt


def test_merge_in_leaves_conflicts_for_the_caller(repo, tmp_path):
    git, project, bare = repo
    wt = _diverge(git, project, bare, tmp_path, same_file=True)
    assert git.merge_in(wt, "origin/main") == ["README.md"]
    assert "<<<<<<<" in (wt / "README.md").read_text()  # left in place, never aborted
    assert (wt / ".git").exists() and sh(wt, "status", "--porcelain").startswith("UU")


def test_commit_all_concludes_a_merge_resolved_in_favour_of_our_side(repo, tmp_path):
    git, project, bare = repo
    wt = _diverge(git, project, bare, tmp_path, same_file=True)
    assert git.merge_in(wt, "origin/main") == ["README.md"]
    sh(wt, "checkout", "--ours", "README.md")  # the resolution is the branch's own file: nothing is staged
    assert git.commit_all(wt, "resolved") is not None  # the merge commit, although it stages no change
    assert len(sh(wt, "log", "--merges", "--format=%H").splitlines()) == 1
    assert sh(wt, "merge-base", "--is-ancestor", "origin/main", "HEAD") == ""


def test_merge_in_merges_cleanly_and_is_a_no_op_when_up_to_date(repo, tmp_path):
    git, project, bare = repo
    wt = _diverge(git, project, bare, tmp_path, same_file=False)
    assert git.merge_in(wt, "origin/main") == []
    assert (wt / "other.txt").read_text() == "from main\n"
    assert len(sh(wt, "log", "--merges", "--format=%H").splitlines()) == 1  # the merge commit exists
    assert git.merge_in(wt, "origin/main") == []


def test_merge_in_raises_for_an_unknown_ref(repo):
    git, project, _ = repo
    git.ensure_worktree(wt_path(project), "mifal/issue-7", "origin/main")
    with pytest.raises(GitError):
        git.merge_in(wt_path(project), "origin/nope")


def test_unresolved_conflicts_tracks_markers_not_the_index(repo, tmp_path):
    git, project, bare = repo
    wt = _diverge(git, project, bare, tmp_path, same_file=True)
    assert git.merge_in(wt, "origin/main") == ["README.md"]
    assert git.unmerged_files(wt) == ["README.md"]
    assert git.unresolved_conflicts(wt) == ["README.md"]
    (wt / "README.md").write_text("resolved\n")  # edited, not yet `git add`ed: resolved all the same
    assert git.unresolved_conflicts(wt) == []


def test_rebase_leaves_conflicts_then_continues_after_they_are_resolved(repo, tmp_path):
    git, project, bare = repo
    wt = _diverge(git, project, bare, tmp_path, same_file=True)
    assert git.rebase(wt, "origin/main") == ["README.md"]
    assert "<<<<<<<" in (wt / "README.md").read_text()  # left in place for the caller
    (wt / "README.md").write_text("resolved\n")  # not even staged: `rebase_continue` stages it
    assert git.rebase_continue(wt) == []
    assert sh(wt, "log", "--format=%s", "-2").splitlines() == ["branch change", "main change"]  # linear, no merge
    assert git.changed_files(wt, "origin/main") == ["README.md"]


def test_rebase_is_clean_when_the_files_differ(repo, tmp_path):
    git, project, bare = repo
    wt = _diverge(git, project, bare, tmp_path, same_file=False)
    assert git.rebase(wt, "origin/main") == []
    assert (wt / "other.txt").read_text() == "from main\n"


def test_rebase_abort_restores_the_branch_and_is_a_no_op_when_nothing_is_in_progress(repo, tmp_path):
    git, project, bare = repo
    wt = _diverge(git, project, bare, tmp_path, same_file=True)
    before = git.rev_parse("HEAD", cwd=wt)
    assert git.rebase(wt, "origin/main") == ["README.md"]
    git.rebase_abort(wt)
    assert git.rev_parse("HEAD", cwd=wt) == before and sh(wt, "status", "--porcelain") == ""
    git.rebase_abort(wt)


def test_rebase_raises_for_an_unknown_ref(repo):
    git, project, _ = repo
    git.ensure_worktree(wt_path(project), "mifal/issue-7", "origin/main")
    with pytest.raises(GitError):
        git.rebase(wt_path(project), "origin/nope")


def test_is_ancestor_and_save_ref_keep_a_replaced_head_on_origin(repo):
    git, project, bare = repo
    path = wt_path(project)
    git.ensure_worktree(path, "mifal/issue-7", "origin/main")
    (path / "a.txt").write_text("1\n")
    first = git.commit_all(path, "first")
    git.push(path, "mifal/issue-7", False)
    (path / "b.txt").write_text("2\n")
    second = git.commit_all(path, "second")
    assert git.is_ancestor(first, second, path) and git.is_ancestor(first, first, path)
    assert not git.is_ancestor(second, first, path)
    git.save_ref(first, "refs/mifal/replaced/7-2")
    assert git.rev_parse("refs/mifal/replaced/7-2") == first
    assert sh(bare, "rev-parse", "refs/mifal/replaced/7-2") == first
    git.ensure_worktree(path, "mifal/issue-7", "origin/main", reset=True)  # a reset leaves the kept ref alone
    assert not git.is_ancestor(first, git.rev_parse("HEAD", cwd=path), path)
    assert git.rev_parse("refs/mifal/replaced/7-2") == first


def test_worktree_changes_lists_committed_staged_unstaged_new_and_deleted_files(repo, tmp_path):
    git, project, _ = repo
    base = sh(project, "rev-parse", "HEAD")
    (project / "keep.txt").write_text("1\n")
    (project / "gone.txt").write_text("1\n")
    sh(project, "add", "-A")
    sh(project, "commit", "-qm", "more")
    base = sh(project, "rev-parse", "HEAD")
    assert git.worktree_changes(project, base) == []
    (project / "committed.txt").write_text("c\n")
    sh(project, "add", "-A")
    sh(project, "commit", "-qm", "committed")
    (project / "staged.txt").write_text("s\n")
    sh(project, "add", "staged.txt")
    (project / "README.md").write_text("edited\n")  # unstaged
    (project / "gone.txt").unlink()
    (project / "new dir").mkdir()
    (project / "new dir" / "untracked.txt").write_text("u\n")
    assert git.worktree_changes(project, base) == [
        "README.md", "committed.txt", "gone.txt", "new dir/untracked.txt", "staged.txt",
    ]


# ---------------------------------------------------------------------- process counter and caches (issue #257)


def test_origin_repo_is_read_once_until_the_config_changes(repo):
    git, project, _ = repo
    sh(project, "remote", "set-url", "origin", "git@github.com:acme/widgets.git")
    before = git.count
    assert [git.origin_repo() for _ in range(4)] == ["acme/widgets"] * 4
    assert git.count - before == 1 and git.counts["remote"] == 1
    sh(project, "remote", "set-url", "origin", "git@github.com:acme/other.git")  # a person changes it
    assert git.origin_repo() == "acme/other" and git.count - before == 2
    assert GitCli(project).origin_repo() == "acme/other"  # a new GitCli (a new `repo` setting) reads it afresh


def test_identity_is_checked_once_per_worktree(repo):
    git, project, _ = repo
    git.ensure_worktree(wt_path(project), "mifal/issue-7", "origin/main")
    other = project / ".mifal" / "runtime" / "8" / "worktree"
    git.ensure_worktree(other, "mifal/issue-8", "origin/main")
    for wt in (wt_path(project), other):
        (wt / "a.txt").write_text("x\n")
        git.commit_all(wt, "one")
        (wt / "b.txt").write_text("y\n")
        git.commit_all(wt, "two")
    assert git.counts["config"] == 2  # not one per commit; one per worktree
    assert len(sh(wt_path(project), "log", "--oneline").splitlines()) == 3


def test_identity_check_sees_a_changed_config(repo):
    git, project, _ = repo
    wt = wt_path(project)
    git.ensure_worktree(wt, "mifal/issue-7", "origin/main")
    sh(project, "config", "user.name", "")  # no identity: mifal supplies its own
    sh(project, "config", "user.email", "")
    (wt / "a.txt").write_text("x\n")
    git.commit_all(wt, "one")
    assert sh(wt, "log", "-1", "--format=%an") == "mifal"
    sh(project, "config", "user.name", "Person")
    sh(project, "config", "user.email", "p@example.com")
    (wt / "b.txt").write_text("y\n")
    git.commit_all(wt, "two")
    assert sh(wt, "log", "-1", "--format=%an") == "Person"


def test_has_diff_is_one_process_and_sees_outside_commits(repo):
    git, project, _ = repo
    wt = wt_path(project)
    git.ensure_worktree(wt, "mifal/issue-7", "origin/main")
    base = git.rev_parse("origin/main")
    before = git.count
    assert git.has_diff(wt, base) is False
    assert git.count - before == 1
    (wt / "new.txt").write_text("x\n")
    sh(wt, "add", "-A")
    sh(wt, "commit", "-qm", "outside mifal")
    assert git.has_diff(wt, base) is True and git.diff_stat(wt, base) == [("new.txt", 1, 0)]
    with pytest.raises(GitError):
        git.has_diff(wt, "no-such-ref")


def test_head_is_read_from_the_files_of_git_and_is_what_git_says(repo):
    git, project, _ = repo
    wt = wt_path(project)
    git.ensure_worktree(wt, "mifal/issue-7", "origin/main")

    def same(checkout):
        before = git.counts["rev-parse"]
        sha = git.rev_parse("HEAD", cwd=checkout)
        assert git.counts["rev-parse"] == before and sha == sh(checkout, "rev-parse", "HEAD").strip()
        return sha

    first = same(wt)
    assert same(project)
    (wt / "a.txt").write_text("x\n")
    second = git.commit_all(wt, "one")
    assert second != first and same(wt) == second
    sh(wt, "commit", "-q", "--amend", "-m", "reworded")
    amended = same(wt)
    assert amended != second
    sh(project, "pack-refs", "--all")  # the branch is only in packed-refs now
    assert same(wt) == amended
    sh(wt, "checkout", "-q", "--detach", first)
    assert same(wt) == first
    (wt / "sub").mkdir()
    assert git.rev_parse("HEAD", cwd=wt / "sub") == first  # not the top of a checkout: git is asked


def test_head_without_a_commit_or_a_repo_is_still_an_error(tmp_path):
    sh(tmp_path, "init", "-q", "fresh")
    for folder in (tmp_path / "fresh", tmp_path):
        with pytest.raises(GitError):
            GitCli(folder).rev_parse("HEAD")


def test_a_comparison_of_two_commits_is_asked_once_and_of_a_moving_name_every_time(repo):
    git, project, _ = repo
    wt = wt_path(project)
    git.ensure_worktree(wt, "mifal/issue-7", "origin/main")
    base = git.rev_parse("origin/main")
    (wt / "a.txt").write_text("x\n")
    git.commit_all(wt, "one")
    asks = [lambda b: git.diff_stat(wt, b), lambda b: git.changed_name_status(wt, b), lambda b: git.has_diff(wt, b),
            lambda b: git.diff_numstat_exact(wt, b), lambda b: git.changed_files(wt, b)]
    first = [ask(base) for ask in asks]
    before = git.counts["diff"]
    assert [ask(base) for ask in asks] == first and git.counts["diff"] == before
    assert [ask("origin/main") for ask in asks] == first and git.counts["diff"] == before + len(asks)
    (wt / "b.txt").write_text("y\n")
    sh(wt, "add", "-A")
    sh(wt, "commit", "-qm", "outside mifal")
    assert git.diff_stat(wt, base) == [("a.txt", 1, 0), ("b.txt", 1, 0)] and git.changed_files(wt, base) == ["a.txt", "b.txt"]
    (wt / ".gitattributes").write_text("a.txt binary\n")  # not committed, and it changes what a diff counts
    assert git.diff_stat(wt, base) == [("a.txt", 0, 0), ("b.txt", 1, 0)]


def test_commit_all_without_changes_is_two_processes_and_still_concludes_a_merge(repo):
    git, project, _ = repo
    wt = wt_path(project)
    git.ensure_worktree(wt, "mifal/issue-7", "origin/main")
    before = git.count
    assert git.commit_all(wt, "nothing") is None
    assert git.count - before == 2  # add, diff --cached
