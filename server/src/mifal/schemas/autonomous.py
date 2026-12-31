"""The autonomous umbrella: the start request and answer, the three checks and the log (docs/autonomous-umbrella.md)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from .board import NewTask
from .common import MAX_BATCH_TASKS

LogKind = Literal["start", "decided", "set_aside", "contract", "estimate", "gate", "limit", "lane"]
CheckId = Literal["test_command", "base_green", "author_ok"]


class AutonomousStartRequest(BaseModel):
    """`POST /umbrella/autonomous`: the goal, the tickets that wait for the contract ticket (maybe none) and the limit."""

    goal: str = Field(min_length=1, max_length=4000)
    tickets: list[int] = Field(default_factory=list, max_length=30)
    #: drafts from the "Create task" tabs: made into tickets after the checks pass, and they wait for the contract ticket
    new_tickets: list[NewTask] = Field(default_factory=list, max_length=MAX_BATCH_TASKS)
    limit_usd: float = Field(default=150, gt=0, le=10000)
    workflow: str | None = None
    #: ticket number -> the `text_sha` the owner was shown for another author's ticket
    ok_texts: dict[str, str] = Field(default_factory=dict)

    @field_validator("goal")
    @classmethod
    def _goal(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("the goal is required")
        return value

    @field_validator("tickets")
    @classmethod
    def _tickets(cls, value: list[int]) -> list[int]:
        if len(set(value)) != len(value) or any(n < 1 for n in value):
            raise ValueError("tickets must be distinct issue numbers")
        return value


class TicketText(BaseModel):
    number: int
    title: str
    author: str
    bot: bool
    text_sha: str
    excerpt: str


class StartCheck(BaseModel):
    id: CheckId
    ok: bool
    reason: str
    next: str = ""
    tickets: list[TicketText] = Field(default_factory=list)


class AutonomousStart(BaseModel):
    umbrella: int
    contract_ticket: int
    tickets: list[int]
    branch: str
    limit_usd: float
    created: bool
    warning: str | None = None
    #: the umbrella's own run, which is its page
    run_seq: int | None = None


class StartChecks(BaseModel):
    """`GET /umbrella/autonomous/checks`: the checks before a start and the board it would run on."""

    checks: list[StartCheck]
    workflow: str
    workflow_name: str


class UmbrellaLogEntry(BaseModel):
    id: str | None = None
    at: str
    kind: LogKind
    text: str
    ticket: int | None = None
    usd: float | None = None


class UmbrellaEstimate(BaseModel):
    """What a ticket is expected to cost (the sum of its estimate rows) and what it has cost."""

    ticket: int
    usd: float
    spent_usd: float


class UmbrellaLog(BaseModel):
    autonomous: bool
    limit_usd: float | None = None
    spent_usd: float | None = None
    estimates: list[UmbrellaEstimate] = Field(default_factory=list)
    entries: list[UmbrellaLogEntry] = Field(default_factory=list)


class RaiseLimitRequest(BaseModel):
    """`POST /umbrella/{n}/limit`: the new limit in dollars (owner only)."""

    limit_usd: float = Field(gt=0, le=10000)
