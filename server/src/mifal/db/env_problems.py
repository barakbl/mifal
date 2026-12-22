"""Repeated environment problems of the runs."""

from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from .clock import utcnow


class EnvOccurrence(SQLModel, table=True):
    """One environment problem of a run (docs/repo-knowledge.md §6, "Repeated environment problems")."""

    __tablename__ = "env_occurrences"

    id: int | None = Field(default=None, primary_key=True)
    signature: str = Field(index=True)
    target: str = ""  # the check's kind, or `setup`
    cause: str = ""  # the Repair step's cause
    line: str = ""  # the normalised first error line
    sample: str = ""  # the first error lines, as they were
    ticket: int = 0  # the run's issue
    run_seq: int = 0
    step_id: str = ""
    at: datetime = Field(default_factory=utcnow, index=True)
    repair: str = ""  # what the repair did
    diagnosis: str = ""  # the repair's diagnosis, capped


class EnvProblemTicket(SQLModel, table=True):
    """The fix ticket of one environment-problem signature. `number` 0 = the ticket was closed: occurrences at or
    before `since` no longer count, so three new ones open a new ticket."""

    __tablename__ = "env_problem_tickets"

    signature: str = Field(primary_key=True)
    number: int = 0
    opened_at: datetime = Field(default_factory=utcnow)
    last_comment_at: datetime | None = None
    since: datetime | None = None
