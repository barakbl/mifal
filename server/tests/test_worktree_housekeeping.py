"""Housekeeping (issue #226): idle worktrees of finished runs, stale tracking refs, the disk row of the health check.

Real git in tmp repos (the Harness's repo plus its bare origin) and the fake GitHub; nothing touches ~/.mifal.
"""

from __future__ import annotations

import asyncio
import logging
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from engine_stubs import Harness, sh

from mifal import doctor, merge_manager
from mifal.runtime.paths import issue_branch
from mifal.runtime.ports import GitError
from mifal.schemas import IssueRef, PrRef, RepoSettings, RunRecord
from mifal.settings import load_settings
from mifal.vcs.git import GitCli


def run(coro):
    return asyncio.run(coro)


def ago(**kw) -> str:
    return (datetime.now(timezone.utc) - timedelta(**kw)).isoformat()


def seed_run(h: Harness, n: int, status: str = "failed", finished: str | None = None, pr: PrRef | None = None,
             seq: int = 1, kind: str = "issue") -> RunRecord:
    """A run file plus index row for ticket n."""
    from mifal.runtime.runindex import save_record

    rec = RunRecord(
        ticket=str(n), seq=seq, kind=kind, status=status,  # type: ignore[arg-type]
        issue=IssueRef(number=n, title=f"Issue {n}", url=f"https://gh/{n}"),
        created_at=finished or ago(days=10), started_at=finished or ago(days=10),
        finished_at=finished if status in ("succeeded", "failed", "cancelled") else None, pr=pr,
    )
    save_record(h.paths, rec)
    h.rt.index.upsert(rec)
    return rec


def make_worktree(h: Harness, n: int, commit: bool = True) -> Path:
    path = h.paths.worktree(str(n))
    h.git.ensure_worktree(path, issue_branch(n), "origin/main")
    if commit:
        (path / f"work{n}.txt").write_text("work\n")
        h.git.commit_all(path, f"work on {n}")
    return path


def branch_exists(h: Harness, n: int) -> bool:
    return h.git._local_branch_exists(issue_branch(n))


def clean(h: Harness, n: int, **kw) -> Path:
    """An idle worktree: a finished run (10 days ago unless given) and a committed worktree."""
    seed_run(h, n, **{"finished": ago(days=10), **kw})
    return make_worktree(h, n)


def cleanup(h: Harness) -> None:
    run(h.rt._syncer._cleanup(h.gh))


def test_an_idle_worktree_is_removed_and_its_branch_kept(tmp_path):
    h = Harness(tmp_path)
    path = clean(h, 5)
    cleanup(h)
    assert not path.exists()
    assert branch_exists(h, 5)


@pytest.mark.parametrize("status", ["succeeded", "failed", "cancelled"])
def test_every_ended_status_counts(tmp_path, status):
    h = Harness(tmp_path)
    path = clean(h, 5, status=status)
    cleanup(h)
    assert not path.exists()


def test_a_run_that_ended_too_recently_keeps_its_worktree(tmp_path):
    h = Harness(tmp_path)
    path = clean(h, 5, finished=ago(days=1))
    cleanup(h)
    assert path.exists()


def test_worktree_keep_days_is_a_repo_setting(tmp_path):
    h = Harness(tmp_path, runtime_settings={"worktree_keep_days": 0})
    assert load_settings(h.project).worktree_keep_days == 0
    path = clean(h, 5, finished=ago(minutes=5))
    cleanup(h)
    assert not path.exists()


def test_the_default_keep_days_is_three_and_bounded(tmp_path):
    h = Harness(tmp_path)
    assert load_settings(h.project).worktree_keep_days == 3
    with pytest.raises(ValueError):
        RepoSettings(worktree_keep_days=-1)


@pytest.mark.parametrize("status", ["queued", "running", "waiting", "interrupted"])
def test_an_active_run_keeps_the_worktree(tmp_path, status):
    h = Harness(tmp_path)
    path = clean(h, 5)
    seed_run(h, 5, status=status, seq=2, finished=None)
    cleanup(h)
    assert path.exists()


def test_an_open_pr_keeps_the_worktree(tmp_path):
    h = Harness(tmp_path)
    path = clean(h, 5)
    h.git.push(path, issue_branch(5), False)
    h.gh.create_pr(issue_branch(5), "main", "t", "b")
    cleanup(h)
    assert path.exists()


def test_a_running_merge_stage_keeps_the_worktree(tmp_path):
    h = Harness(tmp_path)
    path = clean(h, 5)
    merge_manager.write_stage(h.engine, 5, {"status": "running"})
    cleanup(h)
    assert path.exists()
    merge_manager.write_stage(h.engine, 5, {"status": "failed"})
    cleanup(h)
    assert not path.exists()


def test_a_tracked_edit_or_an_untracked_file_keeps_the_worktree(tmp_path):
    h = Harness(tmp_path)
    edited, untracked = clean(h, 5), clean(h, 6)
    (edited / "work5.txt").write_text("changed\n")
    (untracked / "new.txt").write_text("x\n")
    cleanup(h)
    assert edited.exists() and untracked.exists()


def test_ignored_files_do_not_make_a_worktree_dirty(tmp_path):
    h = Harness(tmp_path)
    path = clean(h, 5)
    (path / "node_modules").mkdir()
    (path / "node_modules" / "x.js").write_text("x\n")
    sh("git", "config", "core.excludesFile", str(tmp_path / "ignore"), cwd=h.root)
    (tmp_path / "ignore").write_text("node_modules/\n")
    assert not h.git.worktree_dirty(path)
    cleanup(h)
    assert not path.exists()


def test_a_merge_in_progress_is_dirty(tmp_path):
    h = Harness(tmp_path)
    path = make_worktree(h, 5)
    git_dir = Path(sh("git", "rev-parse", "--absolute-git-dir", cwd=path))
    (git_dir / "MERGE_HEAD").write_text(sh("git", "rev-parse", "HEAD", cwd=path) + "\n")
    assert h.git.worktree_dirty(path)


def test_a_dirty_worktree_is_logged_once(tmp_path, caplog):
    h = Harness(tmp_path)
    path = clean(h, 5)
    (path / "new.txt").write_text("x\n")
    with caplog.at_level(logging.INFO, logger="mifal.runtime"):
        cleanup(h)
        cleanup(h)
    assert [r for r in caplog.records if "left alone" in r.getMessage()].__len__() == 1


def test_a_worktree_without_a_run_is_left_alone(tmp_path):
    h = Harness(tmp_path)
    path = make_worktree(h, 5)
    cleanup(h)
    assert path.exists()


def test_a_retry_makes_the_removed_worktree_again_from_the_branch(tmp_path):
    h = Harness(tmp_path)
    path = clean(h, 5)
    cleanup(h)
    assert not path.exists()
    h.git.ensure_worktree(path, issue_branch(5), "origin/main")
    assert (path / "work5.txt").read_text() == "work\n"
    assert sh("git", "rev-parse", "--abbrev-ref", "HEAD", cwd=path) == issue_branch(5)


# ---- tracking refs -------------------------------------------------------------------------------


def push_branch(h: Harness, name: str) -> None:
    sh("git", "push", "-q", "origin", f"origin/main:refs/heads/{name}", cwd=h.root)


def drop_on_remote(h: Harness, *names: str) -> None:
    """Delete branches in the bare origin only, as GitHub does; the clone keeps its (now stale) tracking refs."""
    for n in names:
        sh("git", "update-ref", "-d", f"refs/heads/{n}", cwd=h.bare)


def tracking(h: Harness) -> set[str]:
    out = sh("git", "for-each-ref", "--format=%(refname:short)", "refs/remotes/origin/", cwd=h.root)
    return set(out.split())


def test_stale_tracking_refs_are_pruned_and_live_ones_kept(tmp_path):
    h = Harness(tmp_path)
    for b in ("mifal/issue-1", "mifal/issue-2", "mifal/issue-3", "feature/x"):
        push_branch(h, b)
    sh("git", "fetch", "-q", "origin", cwd=h.root)
    drop_on_remote(h, "mifal/issue-3", "feature/x")
    assert h.git.prune_stale_tracking_refs() == ["mifal/issue-3"]
    refs = tracking(h)
    assert {"origin/mifal/issue-1", "origin/mifal/issue-2", "origin/main", "origin/feature/x"} <= refs
    assert "origin/mifal/issue-3" not in refs


def test_nothing_is_pruned_when_the_remote_cannot_be_listed(tmp_path):
    h = Harness(tmp_path)
    push_branch(h, "mifal/issue-1")
    sh("git", "fetch", "-q", "origin", cwd=h.root)
    sh("git", "remote", "set-url", "origin", str(tmp_path / "missing.git"), cwd=h.root)
    with pytest.raises(GitError):
        h.git.prune_stale_tracking_refs()
    assert "origin/mifal/issue-1" in tracking(h)


def test_the_cleanup_pass_prunes(tmp_path):
    h = Harness(tmp_path)
    push_branch(h, "mifal/issue-1")
    sh("git", "fetch", "-q", "origin", cwd=h.root)
    drop_on_remote(h, "mifal/issue-1")
    cleanup(h)
    assert "origin/mifal/issue-1" not in tracking(h)


def test_ensure_worktree_ignores_a_tracking_ref_gone_on_the_remote(tmp_path):
    h = Harness(tmp_path)
    push_branch(h, "mifal/issue-8")
    sh("git", "fetch", "-q", "origin", cwd=h.root)
    drop_on_remote(h, "mifal/issue-8")
    # move the stale ref away from main so it is distinguishable
    (h.root / "other.txt").write_text("o\n")
    sh("git", "checkout", "-q", "-b", "side", cwd=h.root)
    sh("git", "add", "-A", cwd=h.root)
    sh("git", "commit", "-qm", "side", cwd=h.root)
    sh("git", "update-ref", "refs/remotes/origin/mifal/issue-8", "side", cwd=h.root)
    sh("git", "checkout", "-q", "main", cwd=h.root)
    path = h.paths.worktree("8")
    h.git.ensure_worktree(path, "mifal/issue-8", "origin/main")
    assert not (path / "other.txt").exists()


def test_ensure_worktree_still_starts_from_a_live_tracking_ref(tmp_path):
    h = Harness(tmp_path)
    other = tmp_path / "other"
    sh("git", "clone", "-q", str(h.bare), str(other), cwd=tmp_path)
    sh("git", "checkout", "-q", "-b", "mifal/issue-9", cwd=other)
    (other / "remote.txt").write_text("r\n")
    sh("git", "add", "-A", cwd=other)
    sh("git", "-c", "user.name=t", "-c", "user.email=t@e.com", "commit", "-qm", "r", cwd=other)
    sh("git", "push", "-q", "origin", "mifal/issue-9", cwd=other)
    sh("git", "fetch", "-q", "origin", cwd=h.root)
    path = h.paths.worktree("9")
    h.git.ensure_worktree(path, "mifal/issue-9", "origin/main")
    assert (path / "remote.txt").exists()


# ---- the health check ------------------------------------------------------------------------------


def test_the_health_check_shows_the_runtime_size_and_the_count(tmp_path):
    h = Harness(tmp_path)
    clean(h, 5)
    clean(h, 6, finished=ago(hours=1))
    check = doctor._check_disk(h.project, h.rt)
    assert check.id == "disk" and check.status == "ok"
    assert "`.mifal/runtime` is" in check.detail
    assert "would remove 1 worktree." in check.detail
    assert h.rt.idle_worktree_count() == 1


def test_the_health_check_counts_a_stored_open_pr_as_in_use(tmp_path):
    h = Harness(tmp_path)
    clean(h, 5, pr=PrRef(number=1, url="u", state="open"))
    assert h.rt.idle_worktree_count() == 0


def test_the_health_check_without_a_runtime_shows_only_the_size(tmp_path):
    h = Harness(tmp_path)
    check = doctor._check_disk(h.project, None)
    assert check.detail.endswith(".") and "would remove" not in check.detail


def test_the_size_helper_counts_files_and_skips_symlinks(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "f").write_bytes(b"x" * 1500)
    (tmp_path / "link").symlink_to(tmp_path / "a")
    assert doctor._dir_size(tmp_path) == 1500
    assert doctor._human_size(1500) == "1.5 KB"
    assert doctor._human_size(6_600_000_000) == "6.6 GB"


def test_phone_audit_limits_are_repo_settings_with_defaults_and_bounds(tmp_path):
    h = Harness(tmp_path)
    s = load_settings(h.project)
    assert (s.phone_audit_max_routes, s.phone_audit_timeout_s) == (6, 240)
    h2 = Harness(tmp_path / "b", runtime_settings={"phone_audit_max_routes": 0, "phone_audit_timeout_s": 60})
    s2 = load_settings(h2.project)
    assert (s2.phone_audit_max_routes, s2.phone_audit_timeout_s) == (0, 60)
    with pytest.raises(ValueError):
        RepoSettings(phone_audit_timeout_s=5)
