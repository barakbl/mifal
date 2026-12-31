"""Schemas: the result of an autonomous umbrella's gate and the owner's three routes (docs/autonomous-umbrella.md, #1532)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class UmbrellaFixRequest(BaseModel):
    """`POST /umbrella/{n}/fix`: rows of the result and the owner's own words. Both empty = check again."""

    rows: list[str] = Field(default_factory=list, max_length=30)
    words: str = Field("", max_length=4000)


class UmbrellaDropRequest(BaseModel):
    """`POST /umbrella/{n}/drop`: the id of an open promise."""

    promise: str = Field(min_length=1, max_length=40)


class ResultPromise(BaseModel):
    id: str
    text: str = ""
    state: str = ""
    why: str = ""
    tried: list[int] = Field(default_factory=list)


class ResultPerson(BaseModel):
    id: str
    text: str = ""
    check: str = ""


class ResultProblem(BaseModel):
    id: str
    kind: str = ""
    title: str = ""
    detail: str = ""
    state: str = "not_met"  # not_met or not_checked


class ResultChange(BaseModel):
    id: str
    promise: str = ""
    old_text: str = ""
    new_text: str = ""
    why: str = ""
    dropped: bool = False


class ResultDecision(BaseModel):
    id: str
    ticket: int | None = None
    text: str = ""
    yours: bool = False


class ResultAside(BaseModel):
    ticket: int
    reason: str = ""


class ResultNotBuilt(BaseModel):
    """#1584: a ticket that was not built because the lane it waits for was set aside."""

    ticket: int
    reason: str = ""


class ResultTicket(BaseModel):
    number: int
    title: str = ""
    state: str = ""
    #: what it is doing now: running, merging, merge_failed, waiting, in_lane (a step of a lane) or ""
    doing: str = ""
    run_seq: int | None = None
    estimate_usd: float = 0.0
    spent_usd: float = 0.0


class ResultPromises(BaseModel):
    total: int
    met: int
    #: not met yet, but all its tickets are in the shared branch
    built: int = 0
    person: int = 0
    unchecked: int = 0
    checked_at: str | None = None


class ResultRemark(BaseModel):
    #: `remark:<8 hex>`, the row id for fix
    id: str
    text: str
    #: `file:line`, or the file alone
    places: list[str] = Field(default_factory=list)
    reviewers: list[str] = Field(default_factory=list)
    #: the full text and the other words of merged findings, or ""
    detail: str = ""
    #: the suggested fix, or ""
    fix: str = ""


class ResultLastCheck(BaseModel):
    usd: float | None = None
    minutes: int | None = None


class ResultFindings(BaseModel):
    """#1585: findings counted once each (by summary and file) over all rounds."""

    blocking: int = 0
    smaller: int = 0


class ResultLane(BaseModel):
    """#1585: the numbers for one lane. `review` is the lane's own review, `final` the final review in files of the lane (what the
    lane's review missed); None = no review finished."""

    key: str
    number: int
    title: str = ""
    run_seq: int | None = None
    steps: int = 0
    duration_ms: int = 0
    cost_usd: float = 0.0
    coder_rounds: int = 0
    review: ResultFindings | None = None
    final: ResultFindings | None = None


class UmbrellaResult(BaseModel):
    phase: str
    #: the one line: the phase and what is happening
    now: str = ""
    #: #1571: the umbrella is in Backlog and nothing new starts
    on_hold: bool = False
    promises: ResultPromises | None = None
    expected_usd: float | None = None
    started_at: str | None = None
    ended_at: str | None = None
    failure: str = ""
    pr: int | None = None
    pr_url: str | None = None
    reason: Literal["green", "no_progress", "rounds", "limit"] | None = None
    summary: str
    round: int
    commit: str | None = None
    can_approve: bool
    approve_blocked: str = ""
    spent_usd: float = 0.0
    limit_usd: float | None = None
    not_met: list[ResultPromise] = Field(default_factory=list)
    person: list[ResultPerson] = Field(default_factory=list)
    problems: list[ResultProblem] = Field(default_factory=list)
    contract_changes: list[ResultChange] = Field(default_factory=list)
    decided: list[ResultDecision] = Field(default_factory=list)
    set_aside: list[ResultAside] = Field(default_factory=list)
    not_built: list[ResultNotBuilt] = Field(default_factory=list)
    base_red: list[str] = Field(default_factory=list)
    tickets: list[ResultTicket] = Field(default_factory=list)
    remarks: list[ResultRemark] = Field(default_factory=list)
    remarks_nice: int = 0
    review_seq: int | None = None
    last_check: ResultLastCheck | None = None
    lanes: list[ResultLane] = Field(default_factory=list)
