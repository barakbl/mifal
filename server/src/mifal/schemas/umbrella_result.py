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


class ResultTicket(BaseModel):
    number: int
    title: str = ""
    state: str = ""
    estimate_usd: float = 0.0
    spent_usd: float = 0.0


class UmbrellaResult(BaseModel):
    phase: str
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
    base_red: list[str] = Field(default_factory=list)
    tickets: list[ResultTicket] = Field(default_factory=list)
