"""The one-time background ranking of follow-ups saved before reviewers gave impact, effort and category (#155)."""

from __future__ import annotations

import asyncio

import pytest
from engine_stubs import Harness
from sqlmodel import Session, select

from mifal.db import FollowUp
from mifal.runtime import follow_up_backfill as bf
from mifal.settings import get_setting


def seed(engine, n: int, **kw) -> list[int]:
    ids = []
    with Session(engine) as s:
        for i in range(n):
            row = FollowUp(summary=f"item {i}", detail="Suggested fix: x", reviewer="Code review", run_ticket="7", run_seq=1, **kw)
            s.add(row)
            s.commit()
            s.refresh(row)
            ids.append(row.id)
    return ids


def all_rows(engine) -> list[FollowUp]:
    with Session(engine) as s:
        return list(s.exec(select(FollowUp).order_by(FollowUp.id)).all())


class Counting:
    """Wraps the agent runner: counts the calls and can cancel the run on the n-th one."""

    def __init__(self, inner, cancel_on: int | None = None, cost: float = 0.0) -> None:
        self.inner, self.cancel_on, self.calls, self.cost, self.prompts = inner, cancel_on, 0, cost, []

    async def run(self, req, on_trace):
        self.calls += 1
        if self.cancel_on == self.calls:
            raise asyncio.CancelledError
        self.prompts.append(req.prompt)
        assert req.tools == [] and req.ticket == bf.TICKET
        result = await self.inner.run(req, on_trace)
        result.cost_usd = self.cost
        return result


def test_ranks_in_batches_of_twenty_and_runs_once(tmp_path):
    async def main():
        h = Harness(tmp_path)
        rt = h.rt
        seed(h.engine, 45)
        spy = Counting(h.ports.agents, cost=0.25)
        h.ports.agents = spy
        await bf.run_backfill(rt)
        assert spy.calls == 3
        rows = all_rows(h.engine)
        assert all(r.impact and r.effort and r.category and r.ranked_by == "backfill" for r in rows)
        assert "item 0" in spy.prompts[0] and "Code review" in spy.prompts[0] and "Suggested fix: x" in spy.prompts[0]
        state = get_setting(h.engine, bf.SETTING_KEY)
        assert state["done"] is True
        assert [r["batch"] for r in state["runs"]] == [20, 20, 5]
        assert sum(r["cost_usd"] for r in state["runs"]) == pytest.approx(0.75)
        # a second run does nothing, even with new unranked rows
        seed(h.engine, 1)
        await bf.run_backfill(rt)
        assert spy.calls == 3

    asyncio.run(main())


def test_a_stop_resumes_with_the_rows_left(tmp_path):
    async def main():
        h = Harness(tmp_path)
        seed(h.engine, 45)
        first = Counting(h.ports.agents, cancel_on=2)
        h.ports.agents = first
        with pytest.raises(asyncio.CancelledError):
            await bf.run_backfill(h.rt)
        assert sum(1 for r in all_rows(h.engine) if r.impact) == 20
        assert get_setting(h.engine, bf.SETTING_KEY)["done"] is False
        again = Counting(h.ports.agents.inner)
        h.ports.agents = again
        await bf.run_backfill(h.rt)
        assert again.calls == 2  # only the 25 rows left: 20 + 5
        assert all(r.impact for r in all_rows(h.engine))
        assert get_setting(h.engine, bf.SETTING_KEY)["done"] is True

    asyncio.run(main())


def test_rows_ranked_by_reviewers_and_closed_rows_are_untouched(tmp_path):
    async def main():
        h = Harness(tmp_path)
        (ranked,) = seed(h.engine, 1, impact="high", effort="L", category="tests", ranked_by="reviewer")
        (closed,) = seed(h.engine, 1, status="closed")
        (open_,) = seed(h.engine, 1)
        await bf.run_backfill(h.rt)
        by_id = {r.id: r for r in all_rows(h.engine)}
        assert (by_id[ranked].impact, by_id[ranked].effort, by_id[ranked].ranked_by) == ("high", "L", "reviewer")
        assert by_id[closed].impact is None
        assert by_id[open_].ranked_by == "backfill"

    asyncio.run(main())


def test_a_failed_batch_stops_without_the_done_flag(tmp_path):
    async def main():
        h = Harness(tmp_path)
        seed(h.engine, 3)

        class Failing:
            async def run(self, req, on_trace):
                from mifal.runtime.ports import AgentResult

                return AgentResult(status="error", error="boom", cost_usd=0.1)

        h.ports.agents = Failing()
        await bf.run_backfill(h.rt)
        assert not any(r.impact for r in all_rows(h.engine))
        state = get_setting(h.engine, bf.SETTING_KEY)
        assert state["done"] is False and state["runs"][0]["cost_usd"] == pytest.approx(0.1)  # the spend is kept

    asyncio.run(main())


def test_invalid_values_and_unknown_ids_are_skipped(tmp_path):
    async def main():
        h = Harness(tmp_path)
        a, b = seed(h.engine, 2)

        class Odd:
            async def run(self, req, on_trace):
                from mifal.runtime.ports import AgentResult

                return AgentResult(status="ok", structured={"items": [
                    {"id": a, "impact": "huge", "effort": "S", "category": "x"},
                    {"id": 999, "impact": "low", "effort": "S", "category": "x"},
                    {"id": b, "impact": "low", "effort": "M", "category": "  Tests  "},
                ]})

        h.ports.agents = Odd()
        await bf.run_backfill(h.rt)
        by_id = {r.id: r for r in all_rows(h.engine)}
        assert by_id[a].impact is None
        assert (by_id[b].impact, by_id[b].effort, by_id[b].category) == ("low", "M", "tests")

    asyncio.run(main())
