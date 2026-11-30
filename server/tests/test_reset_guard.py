"""Issue #198: a run never throws away an open PR's work by itself. A Ready move during a run is refused, a trigger label
that appeared during a run is dropped when it ends, an automatic reset keeps the branch, a person's reset keeps the old
head as a ref, the brief states the real branch, and a replaced PR head is never merged without a review."""

from __future__ import annotations

import asyncio
import subprocess
from typing import Any

import pytest
from api_helpers import ctx_of
from engine_stubs import Harness, slow, wait_for
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import board_card, fake, merge_on, seed, state_of, waits  # noqa: F401  (fixtures)

from mifal.runtime.ports import GitError
from mifal.runtime.runindex import save_record
from mifal.schemas import MoveIssueRequest as Move
from mifal.schemas import PrRef, RunRecord


def run(coro):
    return asyncio.run(coro)


def remote_head(h: Harness, n: int) -> str:
    out = subprocess.run(
        ["git", "rev-parse", f"mifal/issue-{n}"], cwd=h.bare, check=True, capture_output=True, text=True,
    )
    return out.stdout.strip()


def remote_has(h: Harness, ref: str) -> str | None:
    out = subprocess.run(["git", "rev-parse", "--verify", "-q", ref], cwd=h.bare, capture_output=True, text=True)
    return out.stdout.strip() or None


def is_ancestor(h: Harness, a: str, b: str) -> bool:
    return subprocess.run(["git", "merge-base", "--is-ancestor", a, b], cwd=h.bare).returncode == 0


def coder_running(h: Harness, n: int):
    def pred():
        try:
            rec = h.record(n)
        except (FileNotFoundError, IndexError):
            return None
        return next((s for s in rec.steps if s.node_name == "Coder" and s.status == "running"), None)

    return pred


def label_calls(h: Harness) -> list[str]:
    return [c for c in h.gh.state.calls if "labels" in c]


async def finished_ticket(h: Harness) -> int:
    n = h.issue(labels=())
    await h.rt.move_issue(n, Move(to="ready", workflow="default"))
    await h.rt.run_until_idle(30)
    assert h.record(n).status == "succeeded" and h.record(n).pr is not None
    return n


class Spy:
    """Agent runner wrapper that keeps every prompt."""

    def __init__(self, inner: Any) -> None:
        self.inner, self.prompts = inner, []

    async def run(self, req: Any, on_trace: Any) -> Any:
        self.prompts.append((req.node_name, req.prompt))
        return await self.inner.run(req, on_trace)


def test_moving_to_ready_during_a_run_is_refused_and_changes_nothing(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 3)])
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await wait_for(coder_running(h, n))
        before = list(h.gh.state.calls)
        labels = h.gh.labels_of(n)

        with pytest.raises(ValueError, match=f"#{n} is running; it goes back to Ready on its own if it fails"):
            await h.rt.move_issue(n, Move(to="ready", workflow="default"))

        assert h.gh.labels_of(n) == labels
        assert [c for c in h.gh.state.calls[len(before):] if "labels" in c] == []
        assert h.paths.list_seqs(str(n)) == [1]
        await h.rt.run_until_idle(30)
        assert h.record(n).status == "succeeded"
        await h.rt.stop()

    run(main())


def test_a_ready_label_added_by_hand_during_a_run_is_removed_and_queues_nothing(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 3)])
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await wait_for(coder_running(h, n))

        h.gh.add_labels(n, ["mifal:ready"])
        await h.rt.sync_now()
        await h.rt.run_until_idle(30)
        await h.rt.sync_now()
        await h.rt.run_until_idle(30)

        assert h.record(n).status == "succeeded"
        assert h.paths.list_seqs(str(n)) == [1]
        assert "mifal:ready" not in h.gh.labels_of(n)
        await h.rt.stop()

    run(main())


def test_sync_continues_on_the_branch_of_an_open_pr(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = await finished_ticket(h)
        head = remote_head(h, n)

        h.gh.add_labels(n, ["mifal:ready"])
        await h.rt.sync_now()
        await h.rt.run_until_idle(30)

        created = [e for e in h.events(n, 2) if e["type"] == "run.created"]
        assert created and not created[0]["data"]["reset"]
        assert is_ancestor(h, head, remote_head(h, n))  # the old head is still part of the branch
        assert h.gh.find_pr(f"mifal/issue-{n}").state == "open"
        await h.rt.stop()

    run(main())


def test_an_automatic_reset_with_an_open_pr_keeps_the_branch(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = await finished_ticket(h)
        head = remote_head(h, n)

        h.rt.create_run("issue", str(n), h.gh.get_issue(n), workflow_id="default", reset=True, manual=False)
        await h.rt.run_until_idle(30)

        assert any("Not resetting" in e["message"] for e in h.events(n, 2))
        assert is_ancestor(h, head, remote_head(h, n))
        assert not h.record(n, 2).reset_discarded
        await h.rt.stop()

    run(main())


def test_a_manual_reset_keeps_the_old_head_and_tells_the_pr(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = await finished_ticket(h)
        pr = h.gh.find_pr(f"mifal/issue-{n}")
        head = remote_head(h, n)

        await h.rt.move_issue(n, Move(to="ready", workflow="default"))  # a person sends it to Ready again
        await h.rt.run_until_idle(30)

        rec = h.record(n, 2)
        ref = f"refs/mifal/replaced/{n}-2"
        assert rec.replaced_ref == ref and rec.reset_discarded
        assert remote_has(h, ref) == head
        assert any(ref in body for body in h.gh.pr_comment_bodies(pr.number))
        assert rec.replaced_pr_head == head  # the new head does not build on the old one
        await h.rt.stop()

    run(main())


def test_a_reset_runs_brief_does_not_claim_the_old_work(tmp_path):
    async def main():
        h = Harness(tmp_path)
        spy = Spy(h.agents)
        h.ports.agents = spy  # type: ignore[assignment]
        await h.rt.start()
        n = await finished_ticket(h)
        h.gh.add_comment(n, "<!-- mifal:status -->\nRun 1 finished: the toggle setup is done and reviewed (PR #3).")
        spy.prompts.clear()

        await h.rt.move_issue(n, Move(to="ready", workflow="default"))  # a person sends it to Ready again
        await h.rt.run_until_idle(30)

        planner = next(p for name, p in spy.prompts if name == "Planner")
        assert "## Branch state" in planner
        assert "Earlier work on this ticket was discarded; the branch starts from `main` again." in planner
        assert "toggle setup is done" not in planner
        assert "Check the worktree" in planner
        await h.rt.stop()

    run(main())


def test_a_failed_replaced_ref_is_logged_and_the_reset_goes_ahead(tmp_path, monkeypatch):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = await finished_ticket(h)

        def boom(sha, ref):
            raise GitError("remote said no")

        monkeypatch.setattr(h.ports.git, "push_ref", boom)
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await h.rt.run_until_idle(30)

        rec = h.record(n, 2)
        assert rec.status == "succeeded" and rec.reset_discarded and rec.replaced_ref is None
        assert any("Could not keep the old head" in e["message"] for e in h.events(n, 2))
        await h.rt.stop()

    run(main())


def test_a_replay_of_the_incident_ends_with_the_pr_head_on_the_first_commit(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 3)])
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        await wait_for(coder_running(h, n))
        with pytest.raises(ValueError):  # the move from the UI while run 1 runs
            await h.rt.move_issue(n, Move(to="ready", workflow="default"))
        h.gh.add_labels(n, ["mifal:ready"])  # ... and the same label by hand
        await h.rt.run_until_idle(30)
        assert h.record(n).status == "succeeded"
        head = remote_head(h, n)

        await h.rt.sync_now()
        await h.rt.run_until_idle(30)
        await h.rt.sync_now()
        await h.rt.run_until_idle(30)

        assert h.paths.list_seqs(str(n)) == [1]
        assert remote_head(h, n) == head
        assert h.gh.find_pr(f"mifal/issue-{n}").state == "open"
        await h.rt.stop()

    run(main())


def test_a_replaced_pr_head_is_not_merged_automatically_at_risk_low(live, waits):  # noqa: F811
    pr = seed(live, 95, "low")
    ctx = ctx_of(live)
    rec = RunRecord(ticket="95", seq=1, kind="issue", status="succeeded", created_at="2026-01-01T00:00:00+00:00",
                    replaced_pr_head="a" * 40)
    save_record(ctx.runtime.paths, rec)

    asyncio.run(ctx.runtime._merge_tick())

    assert state_of(live, pr) == "open"
    card = board_card(live, 95)
    assert card["merge_state"] == "needs_review"
    assert "was replaced by run 1: review before merging" in card["merge_detail"]


def test_a_later_run_on_a_replaced_head_keeps_the_hold(live, waits):  # noqa: F811
    pr = seed(live, 96, "low")
    ctx = ctx_of(live)
    first = RunRecord(ticket="96", seq=1, kind="issue", status="succeeded", created_at="2026-01-01T00:00:00+00:00",
                      replaced_pr_head="a" * 40, pr=PrRef(number=pr, url="https://example.test/pull/%d" % pr))
    save_record(ctx.runtime.paths, first)
    # a conflict fix builds on the replaced head, so its own push replaced nothing
    second = first.model_copy(update={"seq": 2, "replaced_pr_head": None})
    save_record(ctx.runtime.paths, second)

    asyncio.run(ctx.runtime._merge_tick())

    assert state_of(live, pr) == "open"
    assert board_card(live, 96)["merge_state"] == "needs_review"
