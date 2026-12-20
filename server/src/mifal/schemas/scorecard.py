"""Schemas: the run scorecard API (#1207, docs/challenger.md "Scorecard rules")."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ScorecardOut(BaseModel):
    """The stored scorecard of one finished run; `scorecard` is the builder's JSON (`runtime/scorecard.py`)."""

    ticket: str
    seq: int
    version: int
    built_at: str
    scorecard: dict[str, Any] = Field(default_factory=dict)


class ScorecardList(BaseModel):
    """The scorecards of the finished runs in a time range, newest run first."""

    since: str
    until: str
    scorecards: list[ScorecardOut] = Field(default_factory=list)
