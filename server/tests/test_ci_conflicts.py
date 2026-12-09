"""The GitHub CI step and a PR that cannot get CI (#471): a PR that conflicts with its base goes back to the Coder (GitHub
starts no workflow for it), GitHub's `mergeable: null` is waited out, no checks after N minutes is said, and commits
carried from a merged blocker are dropped before the PR opens. Real git with a bare origin, fake GitHub, fake clock."""

from __future__ import annotations

import asyncio
import subprocess
from types import SimpleNamespace
from typing import Any

import pytest
from engine_stubs import wait_for
from test_ci_node import ci_harness, ci_steps, fast_waits, finish, pr_of as first_pr  # noqa: F401 - autouse clock
from test_ci_stacked import ci_outcomes, run_with_green_ci
from test_stacked_runs import Clone, coder, make, remote, stack_events

from mifal.runtime import ci_node
from mifal.runtime.deliver import RunFailure
from mifal.runtime.ports import GhCheck
from mifal.templates import add_ci_node
from mifal.workflows import WorkflowStore

GREEN = [GhCheck(name="server", state="success", url="")]


class PushToMainWhenCoderStarts:
    """When the Coder first starts, someone pushes `path` to main: the branch the Coder then builds conflicts with it."""

    def __init__(self, h: Any, ticket: int, path: str, content: str) -> None:
        self.h, self.inner, self.ticket, self.edit, self.done = h, h.agents, str(ticket), (path, content), False
        self.prompts: list[str] = []

    async def run(self, req: Any, on_trace: Any) -> Any:
        if req.role == "coder" and req.ticket == self.ticket:
            self.prompts.append(req.prompt)
            if not self.done:
                self.done = True
                Clone(self.h).push_commit("main", *self.edit)
        return await self.inner.run(req, on_trace)


def test_a_conflicting_pr_goes_back_to_the_coder_with_the_files_without_waiting_for_the_limit(tmp_path):
    async def main():
        h = ci_harness(tmp_path, responses=[coder(1, "shared.txt", "mine\n")])
        h.ports.agents = hook = PushToMainWhenCoderStarts(h, 1, "shared.txt", "theirs\n")  # type: ignore[assignment]
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await first_pr(h)
            h.gh.state.conflicts.append(pr.number)  # GitHub: CONFLICTING / DIRTY, and no check ever starts
            step = await wait_for(lambda: (s := ci_steps(h, n)) and s[0].outcome == "fail" and s[0])
            assert step.summary == f"PR #{pr.number} conflicts with main in: shared.txt"
            h.gh.state.conflicts.remove(pr.number)  # the Coder resolved it
            while len(ci_steps(h, n)) < 2 or ci_steps(h, n)[1].outcome is None:
                for p in h.gh.state.prs:
                    if not h.gh.list_checks(p.head_sha):
                        h.gh.set_checks(p.head_sha, GREEN)
                await asyncio.sleep(0.005)

        await finish(h, n, driver())
        rec = h.record(n)
        number = h.gh.state.prs[0].number
        assert len(hook.prompts) >= 2 and "shared.txt" in hook.prompts[1] and f"PR #{number} conflicts" in hook.prompts[1]
        assert ci_outcomes(rec)[:2] == ["fail", "pass"]
        await h.rt.stop()

    asyncio.run(main())


def test_a_conflicting_pr_with_no_coder_after_the_step_fails_the_run_with_git_error_and_the_files():
    class Ex:
        def _fail_coder(self, node_id):
            return None

    step = SimpleNamespace(node_id="ci", node_name="GitHub CI")
    with pytest.raises(RunFailure) as err:
        ci_node._conflict_to_coder(
            Ex(), step, "main", ["a.txt", "b.txt"], "abc123", ci_node._PR_LEAD.format(number=7, base="{base}"),  # type: ignore[arg-type]
            "PR #7 conflicts with main in: a.txt, b.txt",
        )
    assert err.value.reason == "git_error" and str(err.value).startswith("PR #7 conflicts with main in: a.txt, b.txt")


def test_conflicts_on_new_heads_stop_the_run_at_the_third_round(monkeypatch):
    class Ex:
        def __init__(self) -> None:
            self.record = SimpleNamespace(conflict_rounds={})
            self.saved = 0
            self._node_change: dict[str, str] = {}

        def _fail_coder(self, node_id):
            return (SimpleNamespace(id="coder"),)

        def _save(self):
            self.saved += 1

        def _event(self, *a, **kw):
            pass

    ex = Ex()
    step = SimpleNamespace(id="s", node_id="ci", node_name="GitHub CI", summary="")
    lead = ci_node._PR_LEAD.format(number=7, base="{base}")
    monkeypatch.setattr(ci_node, "_write", lambda *a, **kw: None)
    for head in ("h1", "h2"):  # each Coder round committed: a new head, a new count
        assert ci_node._conflict_to_coder(ex, step, "main", ["a.txt"], head, lead, "PR #7 conflicts with main in: a.txt") == "fail"  # type: ignore[arg-type]
    with pytest.raises(RunFailure) as err:
        ci_node._conflict_to_coder(ex, step, "main", ["a.txt"], "h3", lead, "PR #7 conflicts with main in: a.txt")  # type: ignore[arg-type]
    assert err.value.reason == "git_error" and "a.txt" in str(err.value)


def test_a_mergeable_that_is_not_computed_yet_is_waited_out(tmp_path):
    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await first_pr(h)
            h.gh.state.mergeable_unknown[str(pr.number)] = 3  # GitHub still computes: mergeable null, state unknown
            h.gh.set_checks(pr.head_sha, GREEN)

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        (ci,) = ci_steps(h, n)
        assert ci.outcome == "pass"
        assert h.gh.state.mergeable_unknown[str(h.gh.state.prs[0].number)] == 0
        await h.rt.stop()

    asyncio.run(main())


def test_no_checks_after_the_limit_is_said_in_the_summary_and_an_event_and_ci_then_goes_on(tmp_path):
    async def main():
        h = ci_harness(tmp_path)
        await h.rt.start()
        n = h.issue()

        async def driver():
            pr = await first_pr(h)
            step = await wait_for(lambda: (s := ci_steps(h, n)) and s[0].summary.startswith("No CI started on") and s[0])
            assert step.summary.startswith(f"No CI started on {pr.head_sha[:7]} after 10 min")
            await asyncio.sleep(0.05)  # later polls keep the text while it is still empty
            assert ci_steps(h, n)[0].summary.startswith("No CI started on")
            h.gh.set_checks(pr.head_sha, GREEN)

        await finish(h, n, driver())
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        said = [e for e in h.events(n) if e["type"] == "warning" and e["message"].startswith("No CI started on")]
        assert len(said) == 1
        await h.rt.stop()

    asyncio.run(main())


class CarryBlockerCommit:
    """When the Coder of `ticket` starts, its worktree gets a commit named for the blocker `other` (what a run that was
    stacked and went on with main still has), and the blocker's change is squash-merged to main, with a later fix."""

    def __init__(self, h: Any, ticket: int, other: int, path: str) -> None:
        self.h, self.inner, self.ticket, self.other, self.path, self.done = h, h.agents, str(ticket), other, path, False

    async def run(self, req: Any, on_trace: Any) -> Any:
        if req.role == "coder" and req.ticket == self.ticket and not self.done:
            self.done = True
            wt = str(self.h.paths.worktree(self.ticket))
            Clone(self.h).push_commit("main", self.path, "merged blocker, later fixed\n")
            with open(f"{wt}/{self.path}", "w") as f:
                f.write("blocker\n")
            for cmd in (["add", "-A"], ["-c", "user.name=m", "-c", "user.email=m@e.x", "commit", "-q", "-m", f"mifal(#{self.other}): Coder"]):
                subprocess.run(["git", *cmd], cwd=wt, check=True, capture_output=True)
        return await self.inner.run(req, on_trace)


def single(tmp_path, **kw):
    h = make(tmp_path, stack=False, **kw)
    store = WorkflowStore(h.project)
    graph = add_ci_node(store.latest("default").graph)
    assert graph is not None
    store.set_active("default", store.publish("default", graph, note="ci").version)
    return h


def test_commits_carried_from_a_merged_blocker_are_dropped_before_the_pr_opens(tmp_path):
    async def main():
        h = single(tmp_path)
        h.ports.agents = CarryBlockerCommit(h, 1, 9, "blocker.txt")  # type: ignore[assignment]
        await h.rt.start()
        assert h.issue() == 1
        await run_with_green_ci(h)
        rec = h.record(1)
        assert rec.status == "succeeded", rec.error
        assert remote(h, "rev-list", "--count", "main..mifal/issue-1") == "1"  # only its own commit stays
        assert "mifal(#9)" not in remote(h, "log", "--format=%s", "main..mifal/issue-1")
        (message,) = [e["message"] for e in stack_events(h, 1, "stack.retargeted")]
        assert message.startswith("Dropped 1 commit(s) carried from merged #9")
        assert ci_outcomes(rec) == ["pass"]
        await h.rt.stop()

    asyncio.run(main())


def test_a_conflict_while_dropping_the_carried_commits_goes_to_the_coder(tmp_path):
    async def main():
        h = single(tmp_path, responses=[coder(1, "shared.txt", "mine\n")])
        h.ports.agents = CarryBlockerCommit(h, 1, 9, "shared.txt")  # type: ignore[assignment]
        await h.rt.start()
        assert h.issue() == 1
        await run_with_green_ci(h)
        rec = h.record(1)
        first = next(s for s in rec.steps if s.check_kind == "ci")
        assert first.outcome == "fail" and "shared.txt" in first.summary
        await h.rt.stop()

    asyncio.run(main())
