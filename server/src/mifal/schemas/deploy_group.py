"""The group of merged tickets that wait for one deploy (docs/prod.md, "Deploy all merged"). Mirrors
docs/api/1479-deploy-merged/openapi.yaml."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

_Risk = Literal["low", "medium", "high"]


class LiveVersion(BaseModel):
    known: bool
    sha: str | None = None
    release: str = ""
    at: str = ""
    reason: str = ""


class TargetCommit(BaseModel):
    sha: str
    subject: str = ""
    at: str = ""
    is_revert: bool = False


class WaitingTicket(BaseModel):
    number: int
    title: str = ""
    seq: int
    workflow: str | None = None
    sha: str
    risk: _Risk = "low"
    wait_for: str = "approval"


class CommitRef(BaseModel):
    sha: str
    subject: str = ""


class Blocked(BaseModel):
    reason: Literal["paused", "busy", "revert_open"]
    text: str


class RunningDeploy(BaseModel):
    id: str
    source: Literal["button", "auto", "deploy_page"] = "button"
    sha: str
    tickets: list[int]
    step: Literal["sandbox", "deploy", "smoke", "outcome"] = "deploy"
    started_at: str = ""
    link: str = ""


class FailedDeploy(BaseModel):
    id: str
    sha: str
    release: str = ""
    tickets: list[int]
    error: str
    link: str = ""
    rollback_to: str | None = None
    toggle: str | None = None
    suggested_fix: int | None = None
    rolled_back: bool = False
    fix_ticket: int | None = None


class DeployMergedView(BaseModel):
    state: Literal["empty", "waiting", "running", "failed"]
    configured: bool
    paused: bool = False
    expect: str = ""
    base: str = ""
    live: LiveVersion
    target: TargetCommit | None = None
    relation: Literal["newer", "contained", "diverged", "unknown"] = "unknown"
    needs_yes: bool = False
    risk: _Risk = "low"
    tickets: list[WaitingTicket] = Field(default_factory=list)
    other_commits: int = 0
    lost: list[CommitRef] = Field(default_factory=list)
    #: waiting tickets whose sandbox test failed or is on hold but whose commit is inside the target: they ship too
    held: list[WaitingTicket] = Field(default_factory=list)
    blocked: Blocked | None = None
    running: RunningDeploy | None = None
    next: list[int] = Field(default_factory=list)
    failed: FailedDeploy | None = None


class DeployMergedRequest(BaseModel):
    expect: str = Field(min_length=1, max_length=64)
    confirm: str = ""


class DeployMergedStarted(BaseModel):
    id: str
    sha: str
    tickets: list[int]


class DeployMergedDecision(BaseModel):
    deploy: str
    action: Literal["rollback", "toggle_off", "keep"]
    fix_ticket: int | None = None
    confirm: bool = False


class DeployMergedDecided(BaseModel):
    deploy: str
    action: Literal["rollback", "toggle_off", "keep"]
    fix_ticket: int | None = None
