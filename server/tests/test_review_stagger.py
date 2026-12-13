"""Reviewers share one prompt cache (#214): the first reviewer of a round starts alone, the others after it."""

from __future__ import annotations

import pytest
import asyncio
import time
from typing import Any

from engine_stubs import Harness, reviewer
from mifal.runtime.executor import reviewer_nodes
from mifal.runtime.stagger import StaggerGate
from mifal.schemas import TokenUsage
from mifal.workflows import WorkflowStore
from test_lean_review_rounds import configure, steps_of


def run(coro):
    return asyncio.run(coro)


class Spy:
    """Agent runner wrapper: records when each session starts (first start per node)."""

    def __init__(self, inner: Any, usage: dict[str, TokenUsage] | None = None) -> None:
        self.inner, self.usage = inner, usage or {}
        self.starts: dict[str, float] = {}
        self.prompts: dict[str, tuple[str, str]] = {}

    async def run(self, req: Any, on_trace: Any) -> Any:
        self.starts.setdefault(req.node_name, time.monotonic())
        self.prompts.setdefault(req.node_name, (req.system_prompt, req.prompt))
        result = await self.inner.run(req, on_trace)
        if req.node_name in self.usage:
            result.tokens = self.usage[req.node_name]
        return result


def reviewer_names(h: Harness) -> list[str]:
    return [n.name for n in reviewer_nodes(WorkflowStore(h.project).latest("default").graph, h.project)]


def test_followers_start_after_the_leaders_first_response(tmp_path):
    async def main():
        names = reviewer_names(h := Harness(tmp_path, responses=[]))
        leader = names[0]
        h.agents._rules.insert(0, {"match": {"node": leader}, "delay_s": 2.0})
        spy = Spy(h.agents)
        h.ports.agents = spy
        h.rt.stagger_timeout_s = 120.0  # followers that waited for it would outlast `run_to_idle`'s deadline
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        t0 = spy.starts[leader]
        assert min(spy.starts[x] for x in names[1:]) - t0 >= 0.1  # not before its first response
        assert max(spy.starts[x] for x in names[1:]) - t0 < 1.8  # but well before the leader ended
        assert all(spy.starts[leader] <= spy.starts[x] for x in names[1:])
        # the briefs are built before the gate, so a follower never sees a sibling's step in its progress
        progress = {x: spy.prompts[x][1].split("## Progress so far", 1)[1].split("\n\n## ", 1)[0] for x in names}
        assert len(set(progress.values())) == 1
        assert len({spy.prompts[x][0] for x in names}) == 1  # one system prompt for the whole round
        await h.rt.stop()

    run(main())


def test_followers_start_at_the_timeout(tmp_path):
    async def main():
        names = reviewer_names(h := Harness(tmp_path, responses=[]))
        h.agents._rules.insert(0, {"match": {"node": names[0]}, "delay_s": 1.5})  # the leader answers long after the 0.3 s timeout
        spy = Spy(h.agents)
        h.ports.agents = spy
        h.rt.stagger_timeout_s = 0.3
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        wait = min(spy.starts[x] for x in names[1:]) - spy.starts[names[0]]
        assert 0.25 <= wait < 1.0
        await h.rt.stop()

    run(main())


def test_followers_start_at_once_when_the_leader_fails(tmp_path):
    async def main():
        names = reviewer_names(h := Harness(tmp_path, responses=[]))
        # The leader waits 1 s before it fails: a failing leader aborts the run, and the abort cancels
        # followers that have not reached the gate yet. The delay parks every follower first.
        h.agents._rules.insert(0, {"match": {"node": names[0]}, "delay_s": 1.0, "error": "boom"})
        spy = Spy(h.agents)
        h.ports.agents = spy
        h.rt.stagger_timeout_s = 10.0
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert steps_of(rec, names[0])[0].status == "failed"
        assert all(x in spy.starts for x in names[1:])
        await h.rt.stop()

    run(main())


def test_one_reviewer_in_a_round_starts_at_once(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[reviewer("Code review", attempt=1)])
        spy = Spy(h.agents)
        h.ports.agents = spy
        h.rt.stagger_timeout_s = 120.0  # a wait would outlast `run_to_idle`'s deadline
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        # round 2: only the Code review runs again (the other four keep their approval), so no gate
        assert [s.status for s in steps_of(rec, "Security review")] == ["succeeded", "skipped"]
        await h.rt.stop()

    run(main())


def test_gate_with_a_skipped_leader_and_one_runner():
    async def main():
        gate = StaggerGate(["a", "b", "c"], timeout_s=30.0)
        gate.leave("a")  # skipped (path filter, kept approval)
        await asyncio.wait_for(gate.enter("b"), 1)  # b leads
        assert gate.is_leader("b")
        waiting = asyncio.create_task(gate.enter("c"))
        await asyncio.sleep(0.05)
        assert not waiting.done()
        gate.first_response()
        await asyncio.wait_for(waiting, 1)

    run(main())


def test_gate_releases_when_the_leader_ends_and_never_waits_for_a_later_one():
    async def main():
        gate = StaggerGate(["a", "b"], timeout_s=30.0)
        b = asyncio.create_task(gate.enter("b"))  # b asks first: it must wait for a's turn
        await asyncio.sleep(0.05)
        assert not b.done()
        await gate.enter("a")
        gate.leave("a")
        await asyncio.wait_for(b, 1)
        await asyncio.wait_for(gate.enter("a"), 1)  # a retry of the leader does not wait for itself

    run(main())


def test_join_summary_shows_the_reviewers_cache_tokens(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[])
        names = reviewer_names(h)
        h.ports.agents = Spy(h.agents, {x: TokenUsage(input=1, output=1, cache_read=1000, cache_write=200) for x in names})
        h.rt.stagger_timeout_s = 0.1
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        join = next(s for s in rec.steps if s.node_type == "join")
        assert "Reviewers: 7.0k tokens read from cache, 1.4k written" in join.summary
        await h.rt.stop()

    run(main())


def test_followers_share_the_leaders_first_block_byte_for_byte(tmp_path):
    """#739: every reviewer of a round sends the same cacheable shared block; only the role part differs."""

    async def main():
        names = reviewer_names(h := Harness(tmp_path, responses=[]))
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        seen = {name: (prompt, cut) for name, prompt, cut in h.agents.prompts_seen if name in names}
        assert set(seen) == set(names)
        blocks = {prompt[:cut] for prompt, cut in seen.values()}
        assert len(blocks) == 1, "the shared block differs between reviewers"
        (shared,) = blocks
        assert shared.endswith("\n\n") and "## The change" in shared
        rests = {prompt[cut:] for prompt, cut in seen.values()}
        assert len(rests) == len(names) and all(r.startswith("## Your role") for r in rests)
        await h.rt.stop()

    run(main())
