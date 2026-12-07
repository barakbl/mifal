"""`rebase_onto_base` (#473): a branch that carries the commits of a blocker that was squash-merged. Real git with a bare
origin and FakeGitHub (the harness of the stacked runs); the carried commits are dropped, the run's own stay."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from engine_stubs import Harness
from sqlmodel import Session
from test_stacked_runs import Clone, branch_files, git, pr_of, remote, stacked_pair

from mifal.db import ManagerProblemRow
from mifal.runtime.manager import actions


def stale_stack(h: Harness, a: int, b: int) -> Clone:
    """The blocker #a is squash-merged on origin/main; #b still carries its commits (the manager's #455 case)."""
    clone = Clone(h)
    clone.squash_merge(h, f"mifal/issue-{a}", pr_of(h, a).number)
    return clone


def ctx_of(h: Harness) -> SimpleNamespace:
    return SimpleNamespace(id="test", engine=h.engine, project=h.project, runtime=h.rt, bus=h.rt.bus)


def row(n: int) -> ManagerProblemRow:
    return ManagerProblemRow(key="k", kind="run_failed", ticket=n, summary="s")


def test_the_carried_commits_are_dropped_with_a_lease_and_the_old_head_is_kept(tmp_path, monkeypatch):
    async def main():
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        stale_stack(h, a, b)
        pushes = []
        real = h.git.push
        monkeypatch.setattr(h.git, "push", lambda wt, branch, lease=True: (pushes.append((branch, lease)), real(wt, branch, lease))[1])
        before = remote(h, "rev-parse", f"mifal/issue-{b}")
        assert remote(h, "rev-list", "--count", f"main..mifal/issue-{b}") != "1"  # it carries #2's commits
        done = await h.rt.stack.rebase_onto_base(h.record(b))
        assert done.conflicts == [] and done.dropped >= 1
        assert pushes == [(f"mifal/issue-{b}", True)]  # with the lease
        assert remote(h, "rev-list", "--count", f"main..mifal/issue-{b}") == "1"  # only its own commit stays
        assert branch_files(h, f"mifal/issue-{b}", "main") == [f"f-{b}.txt"]
        assert git(h.project.root, "rev-parse", done.kept_ref) == before  # the old head is kept in the local repo
        rb = h.record(b)
        assert rb.stack_on is None and rb.stack_base_sha is None and rb.base_branch == "main"
        assert pr_of(h, b).base == "main"
        await h.rt.stop()

    asyncio.run(main())


def test_the_action_rebases_then_resumes_the_run(tmp_path, monkeypatch):
    async def main():
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        stale_stack(h, a, b)
        resumed = []

        async def retry(number, mode, **kw):
            resumed.append((number, mode))
            return SimpleNamespace(seq=2, status="queued")

        monkeypatch.setattr(h.rt, "retry_issue", retry)
        out = await actions.execute(ctx_of(h), actions.ACTIONS["rebase_onto_base"], row(b), {}, "Rebase")
        assert resumed == [(b, "resume")]
        assert "dropped" in out.message and "refs/mifal/replaced/" in out.message and out.undo is None
        await h.rt.stop()

    asyncio.run(main())


def test_a_conflict_refuses_the_action_with_the_files_and_pushes_nothing(tmp_path, monkeypatch):
    async def main():
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        clone = stale_stack(h, a, b)
        clone.push_commit("main", f"f-{b}.txt", "somebody else's change\n")  # the run's own file changes on main too
        before = remote(h, "rev-parse", f"mifal/issue-{b}")

        async def retry(*a, **k):
            raise AssertionError("a refused rebase must not resume")

        monkeypatch.setattr(h.rt, "retry_issue", retry)
        with pytest.raises(actions.ApplyError) as exc:
            await actions.execute(ctx_of(h), actions.ACTIONS["rebase_onto_base"], row(b), {}, "Rebase")
        assert exc.value.status == 409 and f"f-{b}.txt" in exc.value.message and "nothing was pushed" in exc.value.message
        assert remote(h, "rev-parse", f"mifal/issue-{b}") == before
        assert remote(h, "for-each-ref", "refs/mifal/replaced") == ""
        assert h.record(b).stack_on == a  # the record is unchanged
        await h.rt.stop()

    asyncio.run(main())


def test_a_run_that_is_active_is_refused(tmp_path):
    async def main():
        h = await stacked_pair(tmp_path)
        rec = h.record(3)
        h.rt._run_tasks[(rec.ticket, rec.seq)] = object()  # noqa: SLF001 - an executor is working in the worktree
        try:
            with pytest.raises(ValueError, match="active"):
                await h.rt.stack.rebase_onto_base(rec)
        finally:
            h.rt._run_tasks.pop((rec.ticket, rec.seq), None)  # noqa: SLF001
        await h.rt.stop()

    asyncio.run(main())


def test_git_reports_the_files_a_merge_would_conflict_in(tmp_path):
    async def main():
        h = await stacked_pair(tmp_path)
        a, b = 2, 3
        clone = stale_stack(h, a, b)
        clone.push_commit("main", f"f-{b}.txt", "other\n")
        h.git.fetch("main")
        h.git.fetch(f"mifal/issue-{b}")
        assert h.git.merge_conflicts("origin/main", f"origin/mifal/issue-{b}") == [f"f-{b}.txt"]
        assert h.git.merge_conflicts(f"origin/mifal/issue-{b}", f"origin/mifal/issue-{b}") == []
        subjects = [s for _, s in h.git.commits_ahead("origin/main", f"origin/mifal/issue-{b}")]
        assert any("#2" in s for s in subjects) and any("#3" in s for s in subjects)
        await h.rt.stop()

    asyncio.run(main())
