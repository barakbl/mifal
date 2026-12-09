"""A reset never discards an open PR's work (issue 198): sync and every automatic path continue on the branch, a
person's confirmed start keeps the old head as a pushed ref, the brief tells the truth about the worktree."""

from __future__ import annotations

import asyncio
import subprocess

import pytest
from engine_stubs import Harness

from mifal.runtime.engine import MoveRefused
from mifal.runtime.paths import issue_branch
from mifal.runtime.ports import GitError, GitHubError
from mifal.runtime.runindex import save_record
from mifal.schemas import MoveIssueRequest as Move


def run(coro):
    return asyncio.run(coro)


def remote_head(h: Harness, ref: str) -> str:
    return subprocess.run(
        ["git", "--git-dir", str(h.bare), "rev-parse", ref], check=True, capture_output=True, text=True,
    ).stdout.strip()


def pr_comments(h: Harness, pr: int) -> list[str]:
    return [c.body for c in h.gh._state.pr_comments.get(str(pr), [])]


def created(h: Harness, n: int, seq: int) -> dict:
    return next(e for e in h.events(n, seq) if e["type"] == "run.created")["data"]


async def delivered(h: Harness) -> tuple[int, int, str]:
    """Run 1 finished with an open PR: (issue, PR number, remote head of its branch)."""
    n = h.issue()
    await h.run_to_idle()
    rec = h.record(n)
    assert rec.status == "succeeded" and rec.pr is not None, rec.error
    pr = h.gh.find_pr(issue_branch(n))
    assert pr is not None and pr.state == "open"
    return n, pr.number, remote_head(h, issue_branch(n))


def mark(h: Harness, n: int, status: str) -> None:
    rec = h.record(n)
    rec.status = status  # type: ignore[assignment]
    save_record(h.paths, rec)
    h.rt.index.upsert(rec)


def capture_prompts(h: Harness) -> list[tuple[int, str, str]]:
    seen: list[tuple[int, str, str]] = []
    inner = h.agents.run

    async def spy(req, on_trace):
        seen.append((int(req.ticket) if req.ticket.isdigit() else 0, req.node_name, req.prompt))
        return await inner(req, on_trace)

    h.agents.run = spy  # type: ignore[method-assign]
    return seen


def test_sync_with_a_stale_ready_label_after_success_continues_on_the_branch(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n, pr, head = await delivered(h)
        h.gh.add_labels(n, ["mifal:ready"])  # the stale trigger of the incident
        await h.run_to_idle()
        assert h.paths.list_seqs(str(n)) == [1, 2]
        assert created(h, n, 2)["reset"] is False
        rec = h.record(n, 2)
        assert rec.discarded is False and rec.replaced is None
        new = remote_head(h, issue_branch(n))
        assert h.git.is_ancestor(head, new)  # built on the PR's head: never replaced
        assert h.gh.find_pr(issue_branch(n)).state == "open" and pr_comments(h, pr) == []
        await h.rt.stop()

    run(main())


def test_sync_after_a_failed_run_with_an_open_pr_does_not_reset(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n, _, head = await delivered(h)
        mark(h, n, "failed")
        h.gh.add_labels(n, ["mifal:ready"])
        await h.rt.sync_now()
        assert created(h, n, 2)["reset"] is True  # asked for by sync, refused by the run start
        await h.rt.run_until_idle(30)
        rec = h.record(n, 2)
        assert rec.discarded is False
        assert any("continuing on the branch" in e["message"] for e in h.events(n, 2))
        assert h.git.is_ancestor(head, remote_head(h, issue_branch(n)))
        await h.rt.stop()

    run(main())


def test_sync_after_a_failed_run_without_a_pr_still_resets(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[{"match": {"node": "Planner"}, "error": "boom"}])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "failed"
        h.gh.add_labels(n, ["mifal:ready"])
        await h.rt.sync_now()
        assert created(h, n, 2)["reset"] is True
        await h.rt.run_until_idle(30)
        assert h.record(n, 2).discarded is True
        await h.rt.stop()

    run(main())


def test_a_confirmed_scratch_retry_keeps_the_old_head_and_comments(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n, pr, head = await delivered(h)
        mark(h, n, "failed")
        with pytest.raises(MoveRefused) as exc:
            await h.rt.retry_issue(n, "scratch")
        assert exc.value.code == "replaces_pr" and exc.value.extra["pr"] == pr
        assert str(exc.value) == f"This replaces the work on PR #{pr}"
        assert h.paths.list_seqs(str(n)) == [1]  # nothing queued
        await h.rt.retry_issue(n, "scratch", confirm_replace=True)
        await h.rt.run_until_idle(30)
        ref = f"refs/mifal/replaced/{n}-2"
        assert remote_head(h, ref) == head  # pushed
        assert h.git.rev_parse(ref) == head  # and local
        assert any(ref in body for body in pr_comments(h, pr))
        rec = h.record(n, 2)
        assert rec.discarded is True and rec.replaced is not None
        assert rec.replaced.pr == pr and rec.replaced.old_head == head and rec.replaced.ref == ref
        assert rec.replaced.new_head == remote_head(h, issue_branch(n)) != head  # delivery saw the replaced head
        await h.rt.stop()

    run(main())


def test_a_failing_pr_comment_still_replaces_the_work_and_warns(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n, pr, head = await delivered(h)
        mark(h, n, "failed")
        post = h.gh.create_comment

        def comment(number, body):
            if "replaces the work" in body:
                raise GitHubError("comment refused")
            return post(number, body)

        h.gh.create_comment = comment  # type: ignore[method-assign]
        await h.rt.retry_issue(n, "scratch", confirm_replace=True)
        await h.run_to_idle()
        rec = h.record(n, 2)
        assert rec.status == "succeeded", rec.error
        assert rec.discarded is True and rec.replaced is not None and rec.replaced.old_head == head
        assert remote_head(h, rec.replaced.ref) == head  # the ref was kept
        warnings = [e for e in h.events(n, 2) if e["type"] == "warning" and "comment on PR" in e["message"]]
        assert len(warnings) == 1
        await h.rt.stop()

    run(main())


def test_a_failing_ref_save_stops_the_run_before_the_reset(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n, pr, head = await delivered(h)
        mark(h, n, "failed")

        def refuse(sha, ref):
            raise GitError("push refused")

        h.git.save_ref = refuse  # type: ignore[method-assign]
        await h.rt.retry_issue(n, "scratch", confirm_replace=True)
        await h.run_to_idle()
        rec = h.record(n, 2)
        assert rec.status == "failed" and rec.error is not None and rec.error.reason == "git_error"
        assert remote_head(h, issue_branch(n)) == head  # never reset without the ref
        assert pr_comments(h, pr) == []
        await h.rt.stop()

    run(main())


def test_a_planner_continuing_on_a_branch_gets_the_files_of_the_branch_diff(tmp_path, monkeypatch):
    from mifal.runtime.executor import RunExecutor

    seen: list[tuple[str, list[str]]] = []
    real = RunExecutor._relevance_text

    def spy(self, names):
        if any(st.role == "planner" and st.status == "running" for st in self.record.steps):
            seen.append((self.record.ticket, list(names)))
        return real(self, names)

    monkeypatch.setattr(RunExecutor, "_relevance_text", spy)

    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n, pr, head = await delivered(h)
        first = [names for t, names in seen if t == str(n)]
        assert first and all(names == [] for names in first[:1])  # a fresh branch: nothing yet
        seen.clear()
        h.gh.add_labels(n, ["mifal:ready"])  # run 2 continues on the branch run 1 built
        await h.run_to_idle()
        assert h.paths.list_seqs(str(n)) == [1, 2]
        changed = sorted(subprocess.run(
            ["git", "--git-dir", str(h.bare), "diff", "--name-only", f"main...{issue_branch(n)}"],
            check=True, capture_output=True, text=True,
        ).stdout.split())
        assert changed
        assert any(set(changed) <= set(names) for t, names in seen if t == str(n)), seen
        await h.rt.stop()

    run(main())


def test_a_ready_move_on_a_succeeded_card_with_an_open_pr_needs_the_confirm(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n, pr, head = await delivered(h)
        h.gh.remove_labels(n, ["mifal:ready"])
        before = list(h.gh.labels_of(n))
        with pytest.raises(MoveRefused) as exc:
            await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        assert exc.value.code == "replaces_pr" and exc.value.extra["pr"] == pr
        assert h.gh.labels_of(n) == before and h.paths.list_seqs(str(n)) == [1]
        await h.rt.move_issue(n, Move(to="ready", workflow="default", confirm_replace=True))
        assert created(h, n, 2) == {"reset": True, "replace_ok": True}
        await h.rt.run_until_idle(30)
        assert remote_head(h, f"refs/mifal/replaced/{n}-2") == head
        await h.rt.stop()

    run(main())


def test_a_ready_move_without_an_open_pr_needs_no_confirm(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        assert created(h, n, 1)["reset"] is False
        await h.rt.stop()

    run(main())


def test_the_api_answers_409_replaces_pr_with_the_pr_number(tmp_path):
    from mifal.api.runtime_routes import issue_error_response

    err = issue_error_response(MoveRefused("replaces_pr", "This replaces the work on PR #3", pr=3), 2)
    assert err.status == 409
    assert err.body["code"] == "replaces_pr" and err.body["pr"] == 3 and err.body["reason"] == "replaces_pr"


def test_the_brief_of_a_reset_run_does_not_claim_the_old_work(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        prompts = capture_prompts(h)
        n, pr, _ = await delivered(h)
        run1 = [p for t, name, p in prompts if name == "Planner"][0]
        assert "## The worktree" in run1 and "Check the worktree" in run1
        mark(h, n, "failed")
        prompts.clear()
        await h.rt.retry_issue(n, "scratch", confirm_replace=True)
        await h.rt.run_until_idle(30)
        planner, coder = [[p for _, name, p in prompts if name == w][0] for w in ("Planner", "Coder")]
        for prompt in (planner, coder):
            assert "was discarded" in prompt and "starts from `main` again" in prompt
            assert "(empty: the branch is at `main`)" in prompt
            assert "<!-- mifal:run" not in prompt  # the earlier run's status comment ("run 1 succeeded, PR #N")
            assert "Check the worktree" in prompt
        assert "Progress so far" not in planner
        await h.rt.stop()

    run(main())


def test_replay_of_the_incident_keeps_the_pr_head_on_the_first_runs_commit(tmp_path):
    """Run 1 delivers a PR; a Ready label was added while it ran and is still there when it finishes."""

    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n, pr, head = await delivered(h)
        h.gh.add_labels(n, ["mifal:ready", "mifal:wf:default"])
        await h.rt.sync_now()
        await h.rt.run_until_idle(30)
        assert h.git.is_ancestor(head, remote_head(h, issue_branch(n)))  # the PR's work is still in the branch
        assert all(h.record(n, s).replaced is None for s in h.paths.list_seqs(str(n)))
        assert not any(f"refs/mifal/replaced/{n}" in c for c in pr_comments(h, pr))
        await h.rt.stop()

    run(main())


def test_the_409_carries_the_facts_of_the_pr_and_the_last_run(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n, pr, head = await delivered(h)
        mark(h, n, "failed")
        with pytest.raises(MoveRefused) as exc:
            await h.rt.retry_issue(n, "scratch")
        extra = exc.value.extra
        assert extra["pr"] == pr and extra["head_sha"] and extra["pr_url"]
        assert extra["run"]["seq"] == 1 and extra["run"]["status"] == "failed"
        await h.rt.stop()

    run(main())


def test_a_keep_pr_move_continues_on_the_branch_without_a_reset(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n, pr, head = await delivered(h)
        h.gh.remove_labels(n, ["mifal:ready"])
        await h.rt.move_issue(n, Move(to="ready", workflow="default", keep_pr=True))  # no 409
        assert created(h, n, 2) == {"reset": True, "replace_ok": False}
        await h.rt.run_until_idle(30)
        rec = h.record(n, 2)
        assert rec.discarded is False and rec.replaced is None
        assert not any("refs/mifal/replaced" in c for c in pr_comments(h, pr))
        assert any("continuing on the branch" in str(e) for e in h.events(n, 2))
        await h.rt.stop()

    run(main())
