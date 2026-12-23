"""Schemas: the run scorecard API (#1207, docs/challenger.md "Scorecard rules")."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class SeenRun(BaseModel):
    ticket: str
    seq: int
    finished_at: str


class SeenBefore(BaseModel):
    """#1312 D22: other failed runs of the last `days` days with the same reason; `runs` are the newest few."""

    count: int
    days: int
    runs: list[SeenRun] = Field(default_factory=list)


class ScorecardOut(BaseModel):
    """The stored scorecard of one finished run; `scorecard` is the builder's JSON (`runtime/scorecard.py`)."""

    ticket: str
    seq: int
    version: int
    built_at: str
    scorecard: dict[str, Any] = Field(default_factory=dict)
    seen_before: SeenBefore | None = None  # only on the card of a failed run, from `GET /scorecards/{ticket}/{seq}`


class ScorecardList(BaseModel):
    """The scorecards of the finished runs in a time range, newest run first."""

    since: str
    until: str
    scorecards: list[ScorecardOut] = Field(default_factory=list)
