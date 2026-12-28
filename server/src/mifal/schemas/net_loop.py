"""Gauge loop models (docs/safety-net.md, "Gauge loop"): rounds, child tickets, findings, the loop record."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ChildKind = Literal["harness", "scenario", "gap"]
ChildStatus = Literal["open", "in_progress", "merged", "closed"]
LoopStatus = Literal["building_harness", "running", "paused", "targets_met", "plateau", "budget", "cannot_measure"]
PauseReason = Literal["queued", "usage_limit", "user"]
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


class ProgramResult(BaseModel):
    """One program of the repo (a named target of the harness) and how the same tests did against it."""

    name: str
    passed: int = 0
    failed: int = 0
    reason: str = ""  # why it could not be run, or what failed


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
    user_paused: bool = False  # a person pressed Pause: nothing is measured or filed until Go on
    next_step: str = ""  # what comes next, in plain words (the page shows it next to why the net waits)
    measuring: bool = False  # a round is being measured right now
    missing: list[str] = Field(default_factory=list)  # what is still missing for the targets, in plain words
    programs: list[ProgramResult] = Field(default_factory=list)  # the last round's result per program
    measured_on: str = ""  # the program that reach and mutation were measured on ("" = the only one)
    result_sent: bool = False  # the one result message went out
    check_step: list[str] | None = None  # the final report's action: None = not done, else one note per workflow changed ([] = already there)
