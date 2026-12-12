"""Gauge loop models (docs/safety-net.md, "Gauge loop"): rounds, child tickets, findings, the loop record."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ChildKind = Literal["harness", "scenario", "gap"]
ChildStatus = Literal["open", "in_progress", "merged", "closed"]
LoopStatus = Literal["building_harness", "running", "paused", "targets_met", "plateau", "budget"]
PauseReason = Literal["queued", "usage_limit"]
DeadCodeStatus = Literal["waiting", "confirmed", "rejected"]


class Gauges(BaseModel):
    """The three gauges in percent; None = not available for the repo's languages."""

    surface: float | None = None
    reach: float | None = None
    mutation: float | None = None


class Round(BaseModel):
    n: int
    scenarios_added: int = 0
    gauges: Gauges = Gauges()
    delta: Gauges = Gauges()
    cost_usd: float = 0.0
    at: str = ""


class ChildTicket(BaseModel):
    issue: int
    kind: ChildKind
    targets: list[str] = []  # surface ids or file paths the ticket is about
    status: ChildStatus = "open"
    pr: int | None = None
    cost_usd: float = 0.0
    passes_on_base: int = 0  # consecutive passes of the scenario against the base commit (R43)
    approvals: int = 0  # approving reviews on the PR (R43)
    round: int = 0  # the round that filed it


class SuspectedBug(BaseModel):
    id: str
    scenario: str = ""
    observed: str = ""
    why: str = ""
    ticket: int | None = None


class DeadCode(BaseModel):
    id: str
    file: str
    lines: list[int] = []
    reason: str = ""
    status: DeadCodeStatus = "waiting"


class Mutant(BaseModel):
    file: str
    line: int
    kind: Literal["flip_condition", "drop_call", "change_constant"]
    before: str = ""
    after: str = ""
    reached_by: list[str] = []
    killed: bool | None = None


class StopStatus(BaseModel):
    state: LoopStatus = "running"
    reason: str = ""


class NetLoopState(BaseModel):
    issue: int
    stop: StopStatus = StopStatus()
    gauges: Gauges = Gauges()
    rounds: list[Round] = []
    children: list[ChildTicket] = []
    spent_usd: float = 0.0
    paused_reason: PauseReason | None = None
    bugs: list[SuspectedBug] = []
    dead_code: list[DeadCode] = []
    survivors: list[Mutant] = []
    weak: list[str] = Field(default_factory=list)  # surface ids whose scenarios let a mutant live
    uncovered: list[str] = Field(default_factory=list)  # the final report: what is still not covered
    unavailable: dict[str, str] = Field(default_factory=dict)  # gauge -> why it is blank (shown by the UI)
    round_open: bool = False  # children of the current round are still in flight
    check_step: list[str] | None = None  # the final report's action: None = not done, else one note per workflow changed ([] = already there)
