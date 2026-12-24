"""Helpers of the Lab's tests (#1386): a scripted runner and an approved experiment."""

from __future__ import annotations

import asyncio
from typing import Any

import yaml

from mifal import lab
from mifal.lab_runner import JobContext, JobResult, JobSpec, LabUsageLimited

REPO = "r"


class FakeRunner:
    """A runner with scripted jobs: `keys` are planned once, a job in `hold` waits for its `asyncio.Event`, one in `fail`
    raises, one in `limited` is refused with the usage limit. `calls` counts the runs of each key, `started` is set when a
    key's job begins."""

    billing = "subscription"

    def __init__(self, keys: tuple[str, ...] = ("a", "b"), max_usd: float = 2.0, cost: float = 1.0, verdict: str = "clear") -> None:
        self.keys, self.max_usd, self.cost, self.verdict = keys, max_usd, cost, verdict
        self.started_on: list[int] = []
        self.calls: dict[str, int] = {}
        self.begun: dict[str, asyncio.Event] = {}
        self.hold: dict[str, asyncio.Event] = {}
        self.fail: set[str] = set()
        self.limited: set[str] = set()
        self.report_then_wait: set[str] = set()
        self.returns_after_cancel = False
        self.cancelled: list[str] = []
        self.finished_with: list[int] = []

    def start(self, engine, row) -> None:
        self.started_on.append(row.id)

    def begin_event(self, key: str) -> asyncio.Event:
        return self.begun.setdefault(key, asyncio.Event())

    def holding(self, key: str) -> asyncio.Event:
        """Make the job of `key` wait; set the event to let it go."""
        return self.hold.setdefault(key, asyncio.Event())

    async def plan(self, engine, row, jobs) -> list[JobSpec]:
        have = {j.key for j in jobs}
        return [JobSpec(key=k, title=f"job {k}", max_usd=self.max_usd) for k in self.keys if k not in have]

    async def run(self, job, ctx: JobContext) -> JobResult:
        self.calls[job.key] = self.calls.get(job.key, 0) + 1
        self.begin_event(job.key).set()
        if job.key in self.report_then_wait:
            ctx.report_cost(0.5)
        try:
            if job.key in self.hold:
                await self.hold[job.key].wait()
        except asyncio.CancelledError:
            self.cancelled.append(job.key)
            if self.returns_after_cancel:
                return JobResult({"late": True}, self.cost, "subscription")
            raise
        if job.key in self.fail:
            raise RuntimeError(f"job {job.key} broke")
        if job.key in self.limited:
            raise LabUsageLimited(None)
        return JobResult({"key": job.key}, self.cost, "subscription")

    async def finish(self, engine, row, jobs) -> tuple[str, dict[str, Any]]:
        self.finished_with.append(row.id)
        return self.verdict, {"jobs": len(jobs)}


def install(monkeypatch, runner: FakeRunner | None = None) -> FakeRunner:
    runner = runner or FakeRunner()
    monkeypatch.setitem(lab.RUNNERS, ("trial", "planner"), runner)
    monkeypatch.setitem(lab.RUNNERS, ("explore", "planner"), runner)
    return runner


def body(**kw) -> dict[str, Any]:
    d = yaml.safe_load(lab.TEMPLATE)
    d.update(kw)
    return d


def approved(engine, repo: str = REPO, **kw) -> int:
    """An experiment moved to `running` by the real writers (a runner must be installed)."""
    i = lab.create(engine, repo, body(**kw), "owner").id
    lab.submit(engine, repo, i, "owner")
    lab.approve(engine, repo, i, "owner")
    return i
