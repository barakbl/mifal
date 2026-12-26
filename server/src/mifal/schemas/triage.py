"""Schemas: triage of new GitHub issues (docs/triage.md)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .ticket_ok import WrittenBy

TriagePriority = Literal["low", "normal", "high"]
#: where a decision made outside the Triage page came from
TriageVia = Literal["board", "run", "github", "closed"]
CloseReason = Literal["not_planned", "completed", "duplicate"]


class TriageRunnerUp(BaseModel):
    board: str
    confidence: float


class TriageSuggestion(BaseModel):
    """What Haiku suggested for a ticket. Stored only when it is sure enough (docs/triage.md)."""

    board: str
    reason: str = ""
    confidence: float = Field(ge=0, le=1)
    runner_ups: list[TriageRunnerUp] = Field(default_factory=list)
    #: issue #622: the autonomy level Haiku suggests (a vague or product-heavy ticket: 2) and why; None = unsure
    autonomy: Literal[1, 2, 3] | None = None
    autonomy_reason: str = ""


class TriageTicket(BaseModel):
    """An untriaged ticket. `suggestion` is None when none was stored: the ticket is listed all the same."""

    repo: str
    number: int
    title: str
    url: str = ""
    author: str | None = None
    written_by: WrittenBy | None = None  # another author than the owner wrote it (docs/security.md)
    labels: list[str] = Field(default_factory=list)
    arrived_at: datetime
    suggestion: TriageSuggestion | None = None


class RecentTriage(BaseModel):
    """A ticket triaged lately. `undo_available` is true while the window is open and the ticket has not moved on."""

    repo: str
    number: int
    title: str
    board: str | None = None
    priority: str | None = None
    labels: list[str] = Field(default_factory=list)
    triaged_at: datetime
    batch: str | None = None
    undo_available: bool
    seconds_left: int
    #: why undo is not available (None while it is)
    undo_blocked: str | None = None
    #: issue #581: saved with "Save & Ready": it is in Ready and cannot be undone
    ready: bool = False
    #: set when the ticket was decided on the board, by a run or on GitHub (never undoable); None = Triage page
    via: TriageVia | None = None


class TriageList(BaseModel):
    untriaged_count: int
    items: list[TriageTicket] = Field(default_factory=list)
    recent: list[RecentTriage] = Field(default_factory=list)


class TriageRequest(BaseModel):
    board: str = Field(min_length=1, max_length=100)
    priority: TriagePriority = "normal"
    labels: list[str] = Field(default_factory=list, max_length=20)
    autonomy: Literal[1, 2, 3] | None = None  # issue #622: the ticket's own level (None = leave as it is)
    ready: bool = False  # issue #581: also move the ticket to Ready on the board ("Save & Ready")
    ok_texts: dict[str, str] = Field(default_factory=dict)  # the `text_sha` shown for another author's ticket (409 `author_confirm`)


class CloseRequest(BaseModel):
    """Close an untriaged ticket on GitHub. `duplicate_of` only goes with the reason `duplicate`."""

    reason: CloseReason = "not_planned"
    comment: str | None = Field(default=None, max_length=2000)
    duplicate_of: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _duplicate_only_with_duplicate(self) -> CloseRequest:
        if self.duplicate_of is not None and self.reason != "duplicate":
            raise ValueError("duplicate_of needs the reason 'duplicate'")
        return self


class BulkApplyRequest(BaseModel):
    """Apply the stored suggestion of each ticket (priority normal, no labels)."""

    numbers: list[int] = Field(min_length=1, max_length=200)
    autonomy: Literal[1, 2, 3] | None = None  # issue #623: one level for every ticket (None = each one's suggestion)
    ready: bool = False  # issue #581: also move each ticket to Ready
    ok_texts: dict[str, str] = Field(default_factory=dict)  # as in TriageRequest


class TriageSkipped(BaseModel):
    number: int
    reason: str


class BulkApplyResult(BaseModel):
    batch: str
    applied: list[int] = Field(default_factory=list)
    skipped: list[TriageSkipped] = Field(default_factory=list)


class UndoBatchRequest(BaseModel):
    batch: str = Field(min_length=1, max_length=64)


class TriageResult(BaseModel):
    """One ticket triaged or undone."""

    number: int
    state: Literal["untriaged", "triaged"]
    board: str | None = None
    priority: str | None = None
    labels: list[str] = Field(default_factory=list)
    batch: str | None = None
    undo_available: bool = False
    seconds_left: int = 0
    via: TriageVia | None = None
    #: issue #581: the ticket was also moved to Ready (it cannot be undone); `ready_error` = the move failed, the ticket is in Backlog
    ready: bool = False
    ready_error: str | None = None


class RepoLabel(BaseModel):
    name: str
    color: str = "ededed"


class RepoLabels(BaseModel):
    """The repo's existing GitHub labels, without the `mifal:` ones (issue #581)."""

    labels: list[RepoLabel] = Field(default_factory=list)


class UndoBatchResult(BaseModel):
    batch: str
    undone: list[int] = Field(default_factory=list)
    skipped: list[TriageSkipped] = Field(default_factory=list)
