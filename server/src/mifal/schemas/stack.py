"""Schemas: stack."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class StackHold(BaseModel):
    """Why a run is held (it ends `waiting`, no failed label). `kind` `stack`: the blocker (the ticket the stack broke
    at) failed. `kind` `inspector`: the umbrella inspector's pause, approved by the owner (docs/manager.md). `kind` `lane`: a lane of
    an autonomous umbrella waits for another lane that changes the same file; `blocker` is that lane's ticket (#1584)."""

    kind: Literal["stack", "inspector", "lane"] = "stack"
    blocker: int = 0
    reason: str
    since: str
    #: inspector hold: the umbrella and the suggestion (problem key) the owner approved
    umbrella: int | None = None
    suggestion: str | None = None

    def card_text(self) -> str:
        """What the card and the merge line say about the hold."""
        if self.kind == "inspector":
            return f"Paused by the umbrella inspector: {self.reason}"
        if self.kind == "lane":
            return self.reason
        return f"{self.reason}: the stack is paused."


RunHold = StackHold


class ReplacedPr(BaseModel):
    """A run's push replaced the head of an open PR with a commit that does not build on it (docs/merge-stage.md).
    `ref` is where the old head was kept (set when the run reset the branch itself)."""

    pr: int
    old_head: str
    new_head: str | None = None
    ref: str | None = None


StackState = Literal[
    "queued", "waiting_blocker", "waiting_slot", "coding", "in_review", "restacking", "ready_to_merge", "in_branch", "merged",
    "paused", "closed_not_planned", "in_lane",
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


FinalPrState = Literal["waiting_ci", "ci_failed", "needs_review", "merging", "merged", "stuck", "closed"]


class FinalPr(BaseModel):
    """Run as one: the final PR of an integrated umbrella, as its card shows it (docs/workflows.md, "Run as one").
    `ci_done`/`ci_total` are None until the PR's CI counts are known."""

    number: int
    url: str | None = None
    state: FinalPrState
    ci_done: int | None = None
    ci_total: int | None = None
    branch: str | None = None
