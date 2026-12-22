"""Regressions and the runs that caused them."""

from __future__ import annotations

from sqlmodel import Field, SQLModel


class RegressionRow(SQLModel, table=True):
    """#1215: the free candidates and the paid guess for the ticket that caused a bug (docs/triage.md)."""

    __tablename__ = "regressions"

    number: int = Field(primary_key=True)
    candidates_json: str = "[]"
    guess_json: str | None = None  # {ticket, why, cost_usd}
    blocked: str | None = None  # the `error: ... next: ...` line when the cap refused the guess
    computed_at: str = ""


class CausedByEventRow(SQLModel, table=True):
    """#1215: every change of an issue's `caused_by`."""

    __tablename__ = "caused_by_events"

    id: int | None = Field(default=None, primary_key=True)
    issue: int = Field(index=True)
    at: str = ""
    kind: str = ""  # guessed | confirmed | changed | not_regression | auto
    who: str = ""
    caused_by: int | None = None
    source: str | None = None
    why: str = ""
