"""#1206: what a finished run's files say about how it came to be, with no guessing from prompt text.

Every field is optional: a `run.json` written before them still loads."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

ActorKind = Literal["owner", "manager", "inspector", "sync", "stack", "schedule"]
ActorAction = Literal["ready", "retry", "resume", "send_back", "cancel", "replan"]
RerunReason = Literal["ticket_changed", "overlap_drop", "sent_back", "inspector", "review_findings", "other"]


class RunActor(BaseModel):
    """Who started or cancelled a run: the kind, the actor (a GitHub login, `owner`, or the agent's name) and the action."""
    kind: ActorKind
    actor: str
    action: ActorAction


class ReplanOf(BaseModel):
    """The inspector's re-plan: the run it cancelled and the umbrella it acted for."""
    ticket: str
    seq: int
    umbrella: int | None = None


class StepRerun(BaseModel):
    """Why a Planner step ran again inside a run, and the edge it came by (None: not by an edge)."""
    reason: RerunReason
    via_edge: str | None = None
    note: str = ""  # the first 300 characters of the text the step carried


class RunOriginFields(BaseModel):
    """Mixed into `RunRecord`."""
    started_by: RunActor | None = None
    cancelled_by: RunActor | None = None
    replan_of: ReplanOf | None = None


class StepOriginFields(BaseModel):
    """Mixed into `StepRecord`: the turn limit the step really got (after the agent file's override) and its re-run reason."""
    max_turns: int | None = None
    rerun: StepRerun | None = None
