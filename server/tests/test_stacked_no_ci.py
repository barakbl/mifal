"""A stacked run in a workflow without a GitHub CI step (#1489): when its blocker merges as a squash while it is in review,
the End step moves the run onto the repo's base branch before the PR opens (the CI step's move, one function), the checks
run again on the moved branch, and a retry of a run that failed this way keeps the way back. Real git with a bare origin
and the fake GitHub; the blocker's merge happens when the child's reviewer starts, so there is no timing."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from test_ci_stacked import A, B, MergeWhenCoderStarts
from test_stacked_runs import coder, make, pr_of, remote, stack_events, umbrella

from mifal.schemas import RunRecord


def plain(tmp_path, **kw: Any):
    h = make(tmp_path, **kw)
    umbrella(h, 2)
    return h


def end_steps(rec: RunRecord):
    return [s for s in rec.steps if s.node_type == "end"]


def moved_summary(rec: RunRecord) -> bool:
    return any((s.summary or "").startswith("Moved onto main") for s in end_steps(rec))


@pytest.mark.parametrize("delete_branch", [False, True])
def test_a_blocker_that_merged_while_the_run_is_in_review_moves_it_onto_main_before_the_pr_opens(tmp_path, delete_branch):
    async def main():
        h = plain(tmp_path)
        h.ports.agents = hook = MergeWhenCoderStarts(h, delete_branch=delete_branch, when="reviewer")  # type: ignore[assignment]
        await h.rt.start()
        await h.run_to_idle(120)
        assert hook.done
        rb = h.record(B)
        assert rb.status == "succeeded", rb.error
        assert rb.stack_on is None and rb.stack_base_sha is None and rb.base_branch == "main"
        assert pr_of(h, B).base == "main"
        assert remote(h, "rev-list", "--count", f"main..mifal/issue-{B}") == "1"  # only its own commit on top of main
        assert remote(h, "diff", "--name-only", f"main...mifal/issue-{B}") == f"f-{B}.txt"
        assert moved_summary(rb)
        first_end = min(s.index for s in end_steps(rb))
        # the checks and the reviews ran again on the moved branch: they come after the End step that moved it
        assert [s for s in rb.steps if s.index > first_end and s.node_type == "agent" and s.role == "reviewer"]
        assert [s for s in rb.steps if s.index > first_end and s.node_type == "check"]
        assert len(stack_events(h, B, "stack.retargeted")) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_a_real_conflict_goes_to_the_coder_with_the_files_and_nothing_is_pushed_before_it_is_solved(tmp_path):
    async def main():
        h = plain(tmp_path, responses=[coder(A, "shared.txt", "A\n"), coder(B, "shared.txt", "B\n")])
        h.ports.agents = hook = MergeWhenCoderStarts(  # type: ignore[assignment]
            h, delete_branch=True, main_edit=("shared.txt", "A2\n"), resolve_by_merging=True, when="reviewer",
        )
        await h.rt.start()
        await h.run_to_idle(120)
        rb = h.record(B)
        assert rb.status == "succeeded", rb.error
        assert len(hook.prompts) == 2  # the Coder ran again, with the conflict
        assert "shared.txt" in hook.prompts[1] and "resolve the conflicts" in hook.prompts[1]
        assert sum(rb.retries.values()) == 0
        assert pr_of(h, B).base == "main"
        assert remote(h, "show", f"mifal/issue-{B}:shared.txt") == "B"
        await h.rt.stop()

    asyncio.run(main())


def test_a_conflict_the_coder_does_not_solve_fails_the_run_with_nothing_pushed(tmp_path):
    async def main():
        h = plain(tmp_path, responses=[coder(A, "shared.txt", "A\n"), coder(B, "shared.txt", "B\n")])
        h.ports.agents = MergeWhenCoderStarts(  # type: ignore[assignment]
            h, delete_branch=True, main_edit=("shared.txt", "A2\n"), when="reviewer",
        )
        await h.rt.start()
        await h.run_to_idle(120)
        rb = h.record(B)
        assert rb.status == "failed" and rb.error is not None and "shared.txt" in rb.error.message, (rb.status, rb.error)
        assert not [p for p in h.gh.state.prs if p.head == f"mifal/issue-{B}"]  # no PR on the merged base
        await h.rt.stop()

    asyncio.run(main())


@pytest.mark.parametrize("mode", ["resume", "scratch"])
def test_a_retry_of_a_run_that_failed_on_the_merged_base_keeps_the_way_back(tmp_path, monkeypatch, mode):
    """Today's failure: the End step stops with "Base #2 already merged", and the retry starts on main with the blocker's
    old commits still in the branch (they conflict with the squash merge)."""
    from mifal.runtime.executor import RunExecutor

    async def main():
        h = plain(tmp_path)
        h.ports.agents = MergeWhenCoderStarts(h, delete_branch=True, when="reviewer")  # type: ignore[assignment]
        real = RunExecutor._move_before_delivery

        async def no_move(self, step):  # the code before #1489: the End step does not move the branch
            return False

        monkeypatch.setattr(RunExecutor, "_move_before_delivery", no_move)
        await h.rt.start()
        await h.run_to_idle(120)
        failed = h.record(B)
        assert failed.status == "failed" and failed.error is not None and "already merged" in failed.error.message
        monkeypatch.setattr(RunExecutor, "_move_before_delivery", real)
        await h.rt.retry_issue(B, mode)  # type: ignore[arg-type]
        await h.run_to_idle(120)
        rb = h.record(B, failed.seq + 1)
        assert rb.status == "succeeded", rb.error
        assert rb.stack_on is None and rb.base_branch == "main"
        assert pr_of(h, B).base == "main"
        assert remote(h, "rev-list", "--count", f"main..mifal/issue-{B}") == "1"
        assert remote(h, "diff", "--name-only", f"main...mifal/issue-{B}") == f"f-{B}.txt"
        await h.rt.stop()

    asyncio.run(main())


def test_a_feedback_run_after_the_blocker_merged_retargets_the_existing_pr(tmp_path):
    from test_stacked_runs import Clone, stacked_pair

    async def main():
        h = await stacked_pair(tmp_path)
        assert h.record(B).stack_on == A and pr_of(h, B).base == f"mifal/issue-{A}"
        Clone(h).squash_merge(h, f"mifal/issue-{A}", pr_of(h, A).number)  # the blocker merged as a squash
        remote(h, "branch", "-D", f"mifal/issue-{A}")
        await h.rt.send_back(B, "change X <!-- mifal:fake -->")
        await h.rt.run_until_idle(60)
        rb = h.record(B, 2)
        assert rb.kind == "feedback" and rb.status == "succeeded", rb.error
        assert pr_of(h, B).base == "main"
        assert f"f-{A}.txt" not in remote(h, "diff", "--name-only", f"main...mifal/issue-{B}").splitlines()  # no blocker commit
        await h.rt.stop()

    asyncio.run(main())


def test_a_conflict_run_on_a_merged_blocker_keeps_a_commit_that_only_the_pr_branch_has(tmp_path):
    """A person's push (or GitHub's "Update branch") is on origin only: the move onto main must start from it."""
    from mifal.schemas import FeedbackRef
    from test_stacked_runs import Clone, stacked_pair

    async def main():
        h = await stacked_pair(tmp_path)
        clone = Clone(h)
        clone.squash_merge(h, f"mifal/issue-{A}", pr_of(h, A).number)
        remote(h, "branch", "-D", f"mifal/issue-{A}")
        clone.push_commit(f"mifal/issue-{B}", "by-a-person.txt", "hi\n")
        rb = h.record(B)
        assert rb.stack_on == A and rb.stack_base_sha is not None
        feedback = FeedbackRef(kind="conflict", pr_number=rb.pr.number, review_id=0, reviewer="test", submitted_at="2026-12-26T00:00:00Z", note="x")  # type: ignore[union-attr]
        detail = h.gh.get_issue(B)
        async with h.rt.issue_guard(B):
            h.rt.create_run("feedback", str(B), detail, workflow_id=rb.workflow_id, feedback=feedback)
        await h.rt.run_until_idle(60)
        files = remote(h, "diff", "--name-only", f"main...mifal/issue-{B}").splitlines()
        assert "by-a-person.txt" in files and f"f-{B}.txt" in files and f"f-{A}.txt" not in files
        await h.rt.stop()

    asyncio.run(main())
