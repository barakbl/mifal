"""What a Lab runner must do (#1386, docs/lab.md "The runner"). The first one is `lab_trial.PlannerTrial` (#1388); small tests use a fake.

The loop `mifal-lab` (`runtime/lab_loop.py`) asks the gate, then hands ONE job at a time to the runner of the experiment's
mode and step (`lab.RUNNERS`). Money, state, stop and restart are the loop's; the runner only does the work."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, Protocol

from sqlalchemy import Engine

from .db import LabExperimentRow, LabJobRow

if TYPE_CHECKING:
    from .runtime.engine import Runtime


@dataclass(frozen=True)
class JobSpec:
    """A job the runner plans: `key` is unique inside the experiment (a key that was planned once is never planned again),
    `max_usd` is the most the job may cost (held before it starts)."""

    key: str
    title: str
    max_usd: float
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class JobResult:
    """What a job returns: its result (JSON), the real cost, and how it was billed (`subscription`: a measure, not a bill)."""

    result: Any
    cost_usd: float
    billing: str = "api"


class LabUsageLimited(Exception):
    """The job was refused with the account's Claude usage limit. `reset` is when it ends, when known."""

    def __init__(self, reset: datetime | None = None) -> None:
        super().__init__("the Claude usage limit is in effect")
        self.reset = reset


class LabNotReady(Exception):
    """The job could not start because something it needs is not there (Docker is not running). It is given back, uses no try and
    no money, and runs again when the loop looks again (#1465)."""


class LabStop(Exception):
    """Raised by a runner's `prepare` or `plan`: the experiment ends here as `stopped`, with `reason` in plain words (for
    example when too many tickets were left out). No job is open then, so no money is held."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class JobContext:
    """What a running job gets. `report_cost` tells the loop what the job has spent so far (the total, not a step), so a
    cost is not lost when the job is cut off."""

    def __init__(self, rt: Runtime, experiment: LabExperimentRow, job: LabJobRow, billing: str) -> None:
        self.rt = rt
        self.experiment = experiment
        self.job = job
        self.max_usd = job.max_usd
        self.billing = billing
        self.cost_usd = 0.0
        self.uses_claude = True  # the runner says no (`uses_claude = False`): the usage limit is neither asked nor told (#1465)
        self.reported = False  # `report_cost` was called: the cost is known even when the job fails or is cut off

    def report_cost(self, usd: float, billing: str | None = None) -> None:
        self.cost_usd = max(0.0, float(usd))
        self.reported = True
        if billing is not None:
            self.billing = billing


class LabRunner(Protocol):
    """One runner for one (mode, step). `plan` and `finish` are quick and free (no agent call). `run` stays under
    `job.max_usd`, ends within 5 seconds of a cancel (it gets `asyncio.CancelledError`), leaves no process behind, and can be
    run again from its start: a job that was cut off runs again after a restart. Whatever `run` returns after a cancel is
    thrown away."""

    #: how the money is held: `api` (a bill) or `subscription` (a measure)
    billing: str

    def start(self, engine: Engine, row: LabExperimentRow) -> None:
        """Checked when the experiment is approved, quickly. Raising stops the experiment with the reason."""

    # Optional, found with `getattr` so that a fake runner needs neither:
    #   `check(row)`: called when the plan is submitted; raises `lab.LabError` (a 422) for a plan it cannot run
    #   `async prepare(rt, row)`: called before `plan` when no job is open (the pick of the tickets needs the repo); may raise
    #   `LabStop`
    #   `resize(rt, row, job) -> (max_usd | None, result)`: called before the gate for an open job (#1464); a number is the most
    #   the job may cost now, None drops the job (it is done at no cost with `result`)

    async def plan(self, engine: Engine, row: LabExperimentRow, jobs: list[LabJobRow]) -> list[JobSpec]:
        """Called when no job is open: the jobs still to do. Empty means there are no more. May raise `LabStop`."""

    async def run(self, job: LabJobRow, ctx: JobContext) -> JobResult:
        """Do one job."""

    async def finish(self, engine: Engine, row: LabExperimentRow, jobs: list[LabJobRow]) -> tuple[str, dict[str, Any]]:
        """Every job is done: the verdict (one of `lab.VERDICTS`) and the result."""
