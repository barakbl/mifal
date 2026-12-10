"""Schemas: the autonomy dial (issue #622, docs/autonomy.md)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

#: 3 = decide for me (default), 2 = ask when it matters, 1 = ask me everything
Autonomy = Literal[1, 2, 3]
DEFAULT_AUTONOMY: Autonomy = 3


class AutonomySettings(BaseModel):
    """`GET/PUT /workflows/{id}/autonomy`: the board default."""

    level: Autonomy = DEFAULT_AUTONOMY


class IssueAutonomyBody(BaseModel):
    """`PUT /issues/{n}/autonomy`: `level` null = the board default."""

    level: Autonomy | None = None


class IssueAutonomy(BaseModel):
    level: Autonomy | None = None  # the ticket's own value
    effective: Autonomy = DEFAULT_AUTONOMY  # what the next Planner step uses


class DecisionHold(BaseModel):
    """High-risk decisions that hold the merge at level 3 until the owner approves them."""

    pending: int = 0
    unreadable: bool = False  # the run or its plan could not be read: the hold fails closed
    approved: bool = False
    ids: list[str] = Field(default_factory=list)


class ChangeDecisionRequest(BaseModel):
    """`POST /runs/{ticket}/{seq}/decisions/{id}/change`: send a feedback run with the new choice."""

    choice: str = Field(min_length=1, max_length=500)
    note: str = Field("", max_length=2000)
