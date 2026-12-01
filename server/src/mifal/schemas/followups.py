"""Schemas: followups."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field

from .common import FollowUpEffort, FollowUpImpact, MAX_NEW_ISSUE_BODY, MAX_NEW_ISSUE_TITLE, WorkflowId


FollowUpStatus = Literal["pending", "closed", "ticket"]


class FollowUpView(BaseModel):
    """A saved reviewer "nice to fix" item; the run link is `/r/<repo>/runs/<run_ticket>/<run_seq>`."""

    id: int
    summary: str
    detail: str = ""
    reviewer: str = ""
    run_ticket: str
    run_seq: int
    step_id: str = ""
    status: FollowUpStatus
    ticket_number: int | None = None
    ticket_url: str | None = None
    created_at: str
    impact: FollowUpImpact | None = None
    effort: FollowUpEffort | None = None
    category: str | None = None
    file: str | None = None
    line: int | None = None
    pr_number: int | None = None
    workflow_id: str | None = None  # the workflow of the run that found it
    ranked_by: Literal["reviewer", "backfill"] | None = None
    group_ticket: int | None = None  # the issue number rows linked to one ticket share
    ticket_title: str | None = None  # the source issue's title (run_ticket), when the cache has it
    pr_url: str | None = None  # the PR page, when the repo's URL is known from the source issue
    file_url: str | None = None  # `file:line` on GitHub at the PR's head commit; None when the head is unknown


class CreateFollowUpTicketRequest(BaseModel):
    workflow: WorkflowId | None = None  # default: the row's workflow, else the repo's default
    start: bool = False  # True: the issue lands in Ready instead of Backlog


class LinkFollowUpsRequest(BaseModel):
    ids: list[int] = Field(..., min_length=1, max_length=200)
    issue_number: int = Field(..., ge=1)
    issue_url: str | None = Field(default=None, max_length=500, pattern=r"^https?://")


class FollowUpIds(BaseModel):
    ids: list[int] = Field(..., min_length=1, max_length=200)


class FollowUpsTicketRequest(BaseModel):
    """One issue from several follow-ups: the dialog's edited title and body, on a board's Backlog."""

    ids: list[int] = Field(..., min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=MAX_NEW_ISSUE_TITLE)
    body: str = Field("", max_length=MAX_NEW_ISSUE_BODY)
    workflow: WorkflowId | None = None


class FixedFollowUp(BaseModel):
    id: int
    reason: str


class FlakyOccurrence(BaseModel):
    pr: int | None = None
    head: str = ""
    run_url: str = ""
    date: str = ""
    source: str = ""  # retry | rerun | quarantine-job (CI) | check (a local check) | repair (a Repair step's flake verdict)
    run: str = ""  # local sources: "<ticket>/<seq>"
    step: str = ""
    both_attempts_failed: bool = False


class FlakyTestView(BaseModel):
    """One row of the flaky-test registry (docs/flaky-tests.md)."""

    test_id: str
    state: Literal["active", "quarantined", "fixed"]
    count: int
    first_seen: str
    last_seen: str
    quarantined_at: str | None = None
    days_quarantined: int | None = None  # whole days in quarantine; None unless quarantined
    overdue: bool = False  # quarantined for over 7 days
    fix_ticket: int | None = None
    quarantine_passes: int = 0  # quarantine runs in a row that passed
    occurrences: list[FlakyOccurrence] = Field(default_factory=list)  # the last 10
