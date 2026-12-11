"""Test helpers of the daily stand-up (#666, docs/daily.md): a scripted agent runner, a manual clock for the daily's
waits, and the seeding of active runs. No sleep, no real agent."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from api_helpers import add_issue, step, write_run

from mifal.runtime.daily import DailyClock
from mifal.runtime.ports import AgentRequest, AgentResult, TraceSink
from mifal.schemas import TokenUsage

Reply = dict[str, Any] | AgentResult | None


class ManualClock(DailyClock):
    """Time that moves only when the test says so. `waits` counts the waits the daily has entered, so a test can wait
    until the daily is idle before it moves the time."""

    def __init__(self) -> None:
        self.t = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)
        self.waits = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ticks: list[asyncio.Event] = []

    def now(self) -> datetime:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += timedelta(seconds=seconds)
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._wake)

    def _wake(self) -> None:
        for tick in self._ticks:
            tick.set()

    async def wait(self, event: asyncio.Event, timeout: float) -> bool:
        self._loop = asyncio.get_running_loop()
        deadline = self.t + timedelta(seconds=timeout)
        self.waits += 1
        while True:
            if event.is_set():
                return True
            if self.t >= deadline:
                return False
            tick = asyncio.Event()
            self._ticks.append(tick)
            tasks = [asyncio.ensure_future(event.wait()), asyncio.ensure_future(tick.wait())]
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            finally:
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                self._ticks.remove(tick)


def turn(say: str = "Noted.", ask: list[dict[str, str]] | None = None, end: bool = False) -> dict[str, Any]:
    return {"say": say, "ask": ask or [], "end": end}


def summary(items: int = 2) -> dict[str, Any]:
    return {
        "summary": "Everyone reported; nothing is blocked.",
        "action_items": [{"title": f"Item {n}", "body": f"Do thing {n}.", "why": "Named in the daily."} for n in range(1, items + 1)],
    }


class DailyAgents:
    """An `AgentRunner` for the daily: scrum-master turns and participant reports come from `script(req)` (a dict, an
    `AgentResult`, or None for the defaults). Defaults: the scrum master ends the daily when `ends` is set, else waits."""

    def __init__(self, script: Callable[[AgentRequest], Reply] | None = None, ends: bool = True) -> None:
        self.script, self.ends = script, ends
        self.calls: list[AgentRequest] = []

    def of(self, node: str) -> list[AgentRequest]:
        return [c for c in self.calls if c.node_name == node]

    async def run(self, req: AgentRequest, on_trace: TraceSink) -> AgentResult:
        self.calls.append(req)
        out = self.script(req) if self.script is not None else None
        if isinstance(out, AgentResult):
            return out
        if out is None:
            out = self.default(req)
        return AgentResult(status="ok", structured=out, cost_usd=0.01, tokens=TokenUsage(input=10, output=5), model=req.model)

    def default(self, req: AgentRequest) -> dict[str, Any]:
        if req.node_name == "Daily: Scrum master":
            if req.prompt.startswith("# The daily is over"):
                return summary()
            if req.prompt.startswith("# The daily starts"):
                return turn("Good morning.")
            return turn("Thanks.", end=self.ends)
        return {"report": f"{req.node_name} reports.", "blockers": "", "next": "Carry on."}


def seed_runs(project: Any, engine: Any) -> None:
    """#101: Coder mid-run (running). #102: waiting at a User review, last agent step the Reviewer. #103: finished (not a participant)."""
    add_issue(engine, 101, title="Add dark mode")
    add_issue(engine, 102, title="Fix the login")
    add_issue(engine, 103, title="Old work", state="closed")
    write_run(
        project, engine, "101", 1, status="running", active=["n_code"],
        steps=[step(1, "n_plan", "Planner", agent="agent-planner.md", summary="Plan written"),
               step(2, "n_code", "Coder", agent="agent-coder.md", status="running", role="coder")],
    )
    write_run(
        project, engine, "102", 1, status="waiting",
        steps=[step(1, "n_review", "Code review", agent="agent-reviewer.md", role="reviewer", outcome="done", summary="Approved")],
    )
    write_run(
        project, engine, "103", 1, status="succeeded",
        steps=[step(1, "n_code", "Coder", agent="agent-coder.md", role="coder")],
    )
