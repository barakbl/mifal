"""Send back to Coder (issue #224): a note on a finished run starts a `feedback` run on the same branch and PR."""

from __future__ import annotations

import asyncio

import pytest
from pydantic import ValidationError

from engine_stubs import Harness, sh
from mifal import merge_manager
from mifal.runtime.engine import MoveRefused
from mifal.schemas import SendBackRequest


def run(coro):
    return asyncio.run(coro)


async def first_run(h: Harness) -> int:
    await h.rt.start()
    n = h.issue()
    await h.run_to_idle()
    assert h.record(n).status == "succeeded"
    return n


def sent_comments(h: Harness, pr_number: int) -> list[str]:
    return [c.body for c in h.gh.state.pr_comments.get(str(pr_number), []) if "<!-- mifal:send-back -->" in c.body]


def prompts(h: Harness, n: int, seq: int, role: str) -> list[str]:
    rec = h.record(n, seq)
    return [
        (h.paths.step_dir(str(n), seq, s.id) / "prompt.md").read_text()
        for s in rec.steps if s.role == role and (h.paths.step_dir(str(n), seq, s.id) / "prompt.md").exists()
    ]


def test_send_back_runs_feedback_on_the_same_branch_and_pr(tmp_path):
    async def main():
        h = Harness(tmp_path)
        n = await first_run(h)
        first = h.record(n)
        old_head = sh("git", "rev-parse", f"origin/{first.branch}", cwd=h.paths.worktree(str(n)))
        creates = [c for c in h.gh.state.calls if c.startswith("create_pr")]
        summary = await h.rt.send_back(n, "change X <!-- mifal:fake -->")
        assert summary.kind == "feedback" and summary.seq == 2
        await h.rt.run_until_idle()
        rec = h.record(n, 2)
        assert rec.status == "succeeded", rec.error
        assert rec.kind == "feedback" and rec.feedback.kind == "sendback" and rec.feedback.note.startswith("change X")
        assert rec.branch == first.branch and rec.pr.number == first.pr.number
        assert [c for c in h.gh.state.calls if c.startswith("create_pr")] == creates
        assert [p.state for p in h.gh.state.prs] == ["open"]
        # nothing is reset: the old head is still in the branch
        new_head = sh("git", "rev-parse", "HEAD", cwd=h.paths.worktree(str(n)))
        sh("git", "merge-base", "--is-ancestor", old_head, new_head, cwd=h.paths.worktree(str(n)))
        assert rec.discarded is False
        assert not any(e["type"] == "run.created" and e.get("reset") for e in h.events(n, 2))
        # the note is posted once, as a mifal comment, without a fake marker
        comments = sent_comments(h, first.pr.number)
        assert len(comments) == 1 and "Sent back to the Coder: change X" in comments[0]
        assert comments[0].count("<!-- mifal:") == 1
        # the Coder and the reviewers read the note
        coder = prompts(h, n, 2, "coder")
        assert coder and all("## Sent back by the owner" in p and "change X" in p for p in coder)
        reviewers = prompts(h, n, 2, "reviewer")
        assert reviewers and all("change X" in p for p in reviewers)
        await h.rt.stop()

    run(main())


def test_send_back_after_a_failed_merge_carries_the_failure_text(tmp_path):
    async def main():
        h = Harness(tmp_path)
        n = await first_run(h)
        pr = h.record(n).pr.number
        merge_manager.remember_outcomes(
            h.rt.engine, [merge_manager.MergeOutcome(number=n, pr=pr, outcome="merge_failed", detail="tests failed")],
        )
        merge_manager.write_stage(h.rt.engine, n, {
            "status": "failed", "pr": pr, "detail": "2 tests failed after the rebase",
            "steps": [{"name": "Tests", "status": "failed", "detail": "test_a, test_b failed"}],
        })
        await h.rt.send_back(n, "fix it")
        await h.rt.run_until_idle()
        assert h.record(n, 2).status == "succeeded"
        coder = prompts(h, n, 2, "coder")
        assert coder and all("### The merge failed" in p and "test_a, test_b failed" in p for p in coder)
        await h.rt.stop()

    run(main())


def test_send_back_is_refused_with_a_reason(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        with pytest.raises(LookupError):
            await h.rt.send_back(999, "x")
        n = await first_run(h)
        h.rt._stages[n] = None  # a merge stage is running
        with pytest.raises(MoveRefused) as exc:
            await h.rt.send_back(n, "x")
        assert exc.value.code == "merge_running"
        h.rt._stages.pop(n)
        h.gh.state.prs[0].state = "merged"
        with pytest.raises(MoveRefused) as exc:
            await h.rt.send_back(n, "x")
        assert exc.value.code == "pr_not_open"
        h.gh.state.prs[0].state = "open"
        await h.rt.send_back(n, "x")  # the allowed case: a run is now active
        with pytest.raises(MoveRefused) as exc:
            await h.rt.send_back(n, "again")
        assert exc.value.code == "run_active"
        await h.rt.run_until_idle()
        assert len(sent_comments(h, h.record(n).pr.number)) == 1  # only the allowed call commented
        await h.rt.stop()

    run(main())


def test_send_back_needs_a_finished_run(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = await first_run(h)
        rec = h.record(n)
        rec.status = "failed"
        rec.pr = None  # a failed run with no PR, and no run before it has one
        from mifal.runtime.runindex import save_record

        save_record(h.paths, rec)
        h.rt.index.upsert(rec)
        with pytest.raises(MoveRefused) as exc:
            await h.rt.send_back(n, "x")
        assert exc.value.code == "no_finished_run"
        await h.rt.stop()

    run(main())


def test_note_length_is_validated():
    assert SendBackRequest(note="  hi  ").note == "hi"
    for bad in ("", "   ", "x" * 5001):
        with pytest.raises(ValidationError):
            SendBackRequest(note=bad)
    assert len(SendBackRequest(note="x" * 5000).note) == 5000
