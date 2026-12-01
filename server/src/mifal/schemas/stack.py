"""Schemas: stack."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class StackHold(BaseModel):
    """Why a stacked run is paused: the blocker (the ticket the stack broke at) failed."""

    blocker: int
    reason: str
    since: str


class ReplacedPr(BaseModel):
    """A run's push replaced the head of an open PR with a commit that does not build on it (docs/merge-stage.md).
    `ref` is where the old head was kept (set when the run reset the branch itself)."""

    pr: int
    old_head: str
    new_head: str | None = None
    ref: str | None = None


StackState = Literal[
    "queued", "waiting_blocker", "waiting_slot", "coding", "in_review", "restacking", "ready_to_merge", "merged",
    "paused", "closed_not_planned",
]


class SubTicket(BaseModel):
    """One sub-ticket of an umbrella as the board shows it (docs/workflows.md, "Stack UI")."""

    number: int
    title: str
    url: str
    state: Literal["open", "closed"]
    stack_state: StackState
    #: the sibling sub-tickets it is blocked by (open or not); the first is its parent in the stack tree
    blocked_by: list[int] = Field(default_factory=list)
    #: the sub-ticket its run is stacked on right now (None = not stacked)
    stack_on: int | None = None
    run_seq: int | None = None
    pr: int | None = None
    stack_hold: StackHold | None = None


class StackRef(BaseModel):
    """A run next to this one in a stack (the run page strip)."""

    number: int
    title: str = ""
    url: str = ""
    state: Literal["open", "closed"] = "open"
    stack_state: StackState
    run_seq: int | None = None


class RunStack(BaseModel):
    #: the blocker this run is stacked on (below), and the runs stacked on it (above)
    on: StackRef | None = None
    above: list[StackRef] = Field(default_factory=list)
