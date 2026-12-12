"""The Safety net check of a dev run (docs/safety-net.md, "Check step and net first")."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

NetCheckStatus = Literal["pass", "fail"]


class BehaviorChange(BaseModel):
    """A scenario the Coder changed on purpose: the file and the reason it wrote in the behavior-change note."""

    scenario: str
    reason: str = ""


class NetCheckReport(BaseModel):
    """What the check found: kept on the step's result (`details`) and shown in the PR's Net changes section."""

    status: NetCheckStatus
    affected: list[str] = Field(default_factory=list)  # scenario files that ran
    broken: list[str] = Field(default_factory=list)  # affected scenarios that failed
    new_surfaces: list[str] = Field(default_factory=list)  # surface ids the change adds that no scenario tags
    behavior_changes: list[BehaviorChange] = Field(default_factory=list)
    unexplained: list[str] = Field(default_factory=list)  # changed scenarios with no behavior-change note
    frozen_violations: list[str] = Field(default_factory=list)  # net files changed on a net-first ticket
    fallback: str = ""  # why the whole suite ran ("" = the recorded reach / surface tags picked the scenarios)
