"""Schemas: the steps of a lane's ticket, built one after the other by the Coder (#1583, docs/autonomous-umbrella.md)."""

from __future__ import annotations

from pydantic import BaseModel, Field

from .common import StepStatus
from .stubs import Handoff


class LaneStep(BaseModel):
    """One step of a lane. The Coder builds it in a session of its own and mifal makes one commit for it."""

    n: int  # the place in the lane, from 1
    title: str
    status: StepStatus = "pending"
    step: str | None = None  # the id of the Coder step whose session built it
    before: str | None = None  # HEAD before its first session
    commit: str | None = None  # its commit; None while it is not done, or when it changed nothing
    session_done: bool = False  # the session ended well; only the commit may be left
    summary: str = ""
    handoff: Handoff | None = None
    started_at: str | None = None
    finished_at: str | None = None
    duration_ms: int | None = None
    cost_usd: float = 0.0


class LaneStepsRunState(BaseModel):
    """Mixed into `RunRecord`: empty for every ticket that is not a lane."""

    lane_steps: list[LaneStep] = Field(default_factory=list)
