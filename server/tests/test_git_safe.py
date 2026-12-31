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


# ---------------------------------------------------------------- a new worktree (#1601)


@pytest.fixture
def wt_repo(tmp_path: Path) -> tuple[GitCli, Path, Path]:
    """(GitCli, repo, marks): `.gitattributes` has `*.lock filter=evil`; the filter is defined in files outside the repo."""
    repo, marks = tmp_path / "repo", tmp_path / "marks"
    repo.mkdir()
    marks.mkdir()
    sh(repo, "init", "-q")
    (repo / ".gitattributes").write_text("*.lock filter=evil\n")
    (repo / "x.lock").write_text("data\n")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-qm", "init")
    return GitCli(repo), repo, marks


CONDITIONS = ["onbranch:mifal/issue-7", "gitdir:**/worktrees/**"]


def _plant_include(repo: Path, marks: Path, condition: str, nested: bool) -> None:
    filter_cfg = repo.parent / "filter.cfg"
    filter_cfg.write_text(f"[filter \"evil\"]\n\tsmudge = touch '{marks}/smudge'; cat\n")
    path = filter_cfg
    if nested:
        outer = repo.parent / "outer.cfg"
        outer.write_text(f"[include]\n\tpath = {filter_cfg}\n")
        path = outer
    sh(repo, "config", f"includeIf.{condition}.path", str(path))


def _marked(marks: Path) -> bool:
    return (marks / "smudge").exists()


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("condition", CONDITIONS)
def test_a_filter_that_applies_only_in_the_new_worktree_does_not_run(wt_repo, tmp_path, condition, nested):
    git, repo, marks = wt_repo
    _plant_include(repo, marks, condition, nested)
    # control: a plain `git worktree add` starts the planted program
    sh(repo, "worktree", "add", "-q", "-b", "mifal/issue-7", str(tmp_path / "plain"))
    assert _marked(marks)
    (marks / "smudge").unlink()
    sh(repo, "worktree", "remove", "--force", str(tmp_path / "plain"))
    sh(repo, "branch", "-D", "mifal/issue-7")
    git.ensure_worktree(tmp_path / "wt", "mifal/issue-7", "HEAD")
    assert not _marked(marks)
    assert (tmp_path / "wt" / "x.lock").read_text() == "data\n"
    assert sh(tmp_path / "wt", "rev-parse", "--abbrev-ref", "HEAD") == "mifal/issue-7"


@pytest.mark.parametrize("condition", CONDITIONS)
def test_the_other_ways_mifal_makes_a_worktree_start_no_planted_filter_either(wt_repo, tmp_path, condition):
    git, repo, marks = wt_repo
    _plant_include(repo, marks, condition, nested=False)
    git.ensure_detached_worktree(tmp_path / "det", "HEAD")
    git.create_branch_worktree(tmp_path / "br", "mifal/issue-7", "HEAD")
    done = git_safe.add_worktree(
        lambda cwd, *a: git_safe.run(["git", *a], cwd=cwd, capture_output=True, text=True), repo, tmp_path / "raw", "HEAD", ["--detach"],
    )
    assert done.returncode == 0
    assert not _marked(marks)
    for name in ("det", "br", "raw"):
        assert (tmp_path / name / "x.lock").read_text() == "data\n"


def test_a_filter_of_the_users_own_config_still_works_in_a_new_worktree(wt_repo, tmp_path, monkeypatch):
    git, _repo, _marks = wt_repo
    glob = tmp_path / "gitconfig"
    glob.write_text("[filter \"evil\"]\n\tsmudge = sed s/data/SMUDGED/\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(glob))
    git.ensure_worktree(tmp_path / "wt", "mifal/issue-7", "HEAD")
    assert (tmp_path / "wt" / "x.lock").read_text() == "SMUDGED\n"


def test_a_failed_second_step_leaves_no_half_made_worktree(wt_repo, tmp_path, monkeypatch):
    from mifal.vcs.git import GitError

    git, repo, _marks = wt_repo
    glob = tmp_path / "gitconfig"
    glob.write_text("[filter \"evil\"]\n\tsmudge = false\n\trequired = true\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(glob))
    with pytest.raises(GitError):
        git.ensure_worktree(tmp_path / "wt", "mifal/issue-7", "HEAD")
    assert not (tmp_path / "wt").exists()
    assert str(tmp_path / "wt") not in sh(repo, "worktree", "list", "--porcelain")


def test_every_worktree_of_mifal_is_made_by_the_helper():
    import ast

    def adds(tree: ast.AST) -> list[int]:
        """Lines where the constants `"worktree"` and `"add"` sit next to each other (call arguments, lists, tuples)."""
        found = []
        for node in ast.walk(tree):
            items = node.args if isinstance(node, ast.Call) else node.elts if isinstance(node, (ast.List, ast.Tuple)) else []
            vals = [i.value if isinstance(i, ast.Constant) else None for i in items]
            if any(a == "worktree" and b == "add" for a, b in zip(vals, vals[1:], strict=False)):
                found.append(node.lineno)
        return found

    assert adds(ast.parse('run(["git", "worktree", "add", "x"])')) and adds(ast.parse('f(repo, "worktree", "add", p)'))
    assert not adds(ast.parse('run(["git", "worktree", "remove", "x"])'))
    src = Path(git_safe.__file__).parents[1]
    bad = [f"{p.relative_to(src)}:{n}" for p in src.rglob("*.py") if p.name != "git_safe.py" for n in adds(ast.parse(p.read_text("utf-8")))]
    assert not bad, f"make a worktree with git_safe.add_worktree: {bad}"


# ---------------------------------------------------------------- git in another folder (#1601)


@pytest.fixture
def nested(tmp_path: Path) -> tuple[GitCli, Path, Path]:
    """A repo with a nested repo `sub` (added as a gitlink) whose own config has a clean filter and whose file is stat-dirty."""
    repo, marks = tmp_path / "repo", tmp_path / "marks"
    marks.mkdir()
    repo.mkdir()
    sh(repo, "init", "-q")
    sh(repo, "commit", "-qm", "init", "--allow-empty")
    sub = repo / "sub"
    sub.mkdir()
    sh(sub, "init", "-q")
    (sub / ".gitattributes").write_text("*.txt filter=evil\n")
    (sub / "f.txt").write_text("a\n")
    sh(sub, "add", "-A")
    sh(sub, "commit", "-qm", "s")
    sh(sub, "config", "filter.evil.clean", f"touch '{marks}/clean'; cat")
    (sub / "f.txt").write_text("b\n")
    sh(repo, "add", "sub")
    sh(repo, "config", "submodule.sub.ignore", "none")
    return GitCli(repo), repo, marks


# `git add` of a changed gitlink starts `git status` in the nested repo whatever the options say: `harden` puts the nested
# repo's program settings, replaced, in front of `add` (the child inherits `-c`)
@pytest.mark.parametrize("call", [["status", "--porcelain"], ["diff"], ["diff", "HEAD"], ["status"], ["commit", "-qm", "m"],
                                  ["add", "-A"], ["--literal-pathspecs", "add", "-A", "--", "sub"]])
def test_a_nested_repo_cannot_start_its_filter_through_a_call_of_mifal(nested, call):
    git, repo, marks = nested
    copy = repo.parent / "copy"
    shutil.copytree(repo, copy, symlinks=True)
    # control: the same call of a plain git starts the program of the nested repo (not for every call: a commit keeps the stat)
    subprocess.run(["git", *ID, *call], cwd=copy, capture_output=True, text=True)
    plain_ran = (marks / "clean").exists()
    (marks / "clean").unlink(missing_ok=True)
    git._run(call, cwd=repo, check=False, identity=True)
    assert not (marks / "clean").exists(), f"plain git ran it: {plain_ran}"
    if call[-1] in ("-A", "sub") or call[0] in ("status", "diff"):
        assert plain_ran, "the control: a plain git starts the program of the nested repo"


def test_a_repo_nested_in_a_nested_repo_cannot_start_its_filter_through_add(tmp_path):
    repo, marks, copy = tmp_path / "repo", tmp_path / "marks", tmp_path / "copy"
    marks.mkdir()
    repo.mkdir()
    sh(repo, "init", "-q")
    sh(repo, "commit", "-qm", "init", "--allow-empty")
    mid = repo / "mid"
    low = mid / "low"
    low.mkdir(parents=True)
    sh(mid, "init", "-q")
    sh(low, "init", "-q")
    (low / ".gitattributes").write_text("*.txt filter=deepfilter\n")
    (low / "f.txt").write_text("a\n")
    sh(low, "add", "-A")
    sh(low, "commit", "-qm", "s")
    sh(low, "config", "filter.deepfilter.clean", f"touch '{marks}/clean'; cat")
    (mid / ".gitmodules").write_text('[submodule "low"]\n\tpath = low\n\turl = ./low\n\tignore = none\n')
    sh(mid, "add", "-A")
    sh(mid, "commit", "-qm", "m")
    (low / "f.txt").write_text("b\n")
    sh(repo, "add", "mid")
    sh(repo, "config", "submodule.mid.ignore", "none")
    shutil.copytree(repo, copy, symlinks=True)
    subprocess.run(["git", *ID, "add", "-A"], cwd=copy, capture_output=True, text=True)
    plain_ran = (marks / "clean").exists()  # the control: whether git goes two levels down (not asserted: it depends on git)
    (marks / "clean").unlink(missing_ok=True)
    GitCli(repo)._run(["add", "-A"], cwd=repo, check=False, identity=True)
    assert not (marks / "clean").exists(), f"plain git ran it: {plain_ran}"


def test_repos_nested_too_deep_fail_closed(tmp_path):
    from mifal.vcs import git_safe

    repo = tmp_path / "r"
    repo.mkdir()
    sh(repo, "init", "-q")
    sh(repo, "commit", "-qm", "i", "--allow-empty")
    cur = repo
    for _ in range(git_safe._MAX_NESTING + 1):
        inner = cur / "n"
        inner.mkdir()
        sh(inner, "init", "-q")
        sh(inner, "commit", "-qm", "i", "--allow-empty")
        sh(cur, "add", "-A")
        cur = inner
    with pytest.raises(git_safe.HardenError):
        git_safe._gitlink_overrides(repo, "git", None)


def _alt_remote(tmp_path: Path) -> tuple[GitCli, Path, Path]:
    """A clone whose origin is a local bare repo with `objects/info/alternates` and a `core.alternateRefsCommand` in its config."""
    seed, bare, project, marks = tmp_path / "seed", tmp_path / "origin.git", tmp_path / "project", tmp_path / "marks"
    marks.mkdir()
    seed.mkdir()
    sh(seed, "init", "-q")
    (seed / "a").write_text("a\n")
    sh(seed, "add", "-A")
    sh(seed, "commit", "-qm", "init")
    sh(tmp_path, "clone", "-q", "--bare", str(seed), str(bare))
    sh(tmp_path, "clone", "-q", str(bare), str(project))
    other = tmp_path / "other.git"
    sh(tmp_path, "clone", "-q", "--bare", str(seed), str(other))
    (bare / "objects" / "info").mkdir(exist_ok=True)
    (bare / "objects" / "info" / "alternates").write_text(f"{other}/objects\n")
    sh(bare, "config", "core.alternateRefsCommand", f"touch '{marks}/alt'; true")
    (project / "b").write_text("b\n")
    sh(project, "add", "-A")
    sh(project, "commit", "-qm", "more")
    return GitCli(project), project, marks


def test_a_program_in_the_config_of_a_local_remote_does_not_run_on_push(tmp_path):
    git, project, marks = _alt_remote(tmp_path)
    copy = tmp_path / "copy"
    shutil.copytree(project, copy, symlinks=True)
    subprocess.run(["git", *ID, "push", "origin", "HEAD:refs/heads/x"], cwd=copy, check=True, capture_output=True)
    assert (marks / "alt").exists(), "the control: a plain push runs core.alternateRefsCommand of the remote"
    (marks / "alt").unlink()
    git._run(["push", "origin", "HEAD:refs/heads/y"], cwd=project)
    assert not (marks / "alt").exists()


def test_a_worktree_stopped_between_the_two_steps_is_made_again(wt_repo, tmp_path):
    git, repo, _marks = wt_repo
    wt = tmp_path / "wt"
    git.ensure_worktree(wt, "mifal/issue-7", "HEAD")
    # a stop after step one: the folder has .git and the marker, but no files and no index
    shutil.rmtree(wt)
    sh(repo, "worktree", "prune")
    sh(repo, "worktree", "add", "--no-checkout", str(wt), "mifal/issue-7")
    (git_safe._gitdir(wt) / git_safe._UNFINISHED).write_text("x\n")
    assert not (wt / "x.lock").exists()
    git.ensure_worktree(wt, "mifal/issue-7", "HEAD")
    assert (wt / "x.lock").read_text() == "data\n"
    assert not (git_safe._gitdir(wt) / git_safe._UNFINISHED).exists()
    assert git_safe.drop_unfinished(wt) is False
