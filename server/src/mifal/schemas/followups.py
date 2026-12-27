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
    seen: int = 1  # how many runs reported this same finding
    closed_reason: str | None = None  # triage: "file removed" | "code changed since"
    closed_at: str | None = None  # triage: when it closed it (ISO)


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


class TriageSummary(BaseModel):
    """What follow-up triage did in the last 7 days, and the high-impact items still pending."""

    duplicates_merged: int = 0
    closed_removed: int = 0
    closed_changed: int = 0
    cleanup_tickets: int = 0
    high_pending: int = 0


class FixedFollowUp(BaseModel):
    id: int
    reason: str


class FlakyOccurrence(BaseModel):
    pr: int | None = None
    head: str = ""
    run_url: str = ""
    date: str = ""
    source: str = ""  # retry | rerun | quarantine-job (CI) | check (a local check) | repair (a Repair step's flake verdict) | nightly (the nightly flake hunt) | base (a base-commit run) | stability (the PR's stability job)
    run: str = ""  # local sources: "<ticket>/<seq>"
    step: str = ""
    both_attempts_failed: bool = False
    excerpt: str = ""  # the failure text of the failed attempt (at most 4,000 characters)
    load: bool = False  # a timeout recorded while 3 or more runs executed checks: shown, not counted (#726)
    seed: int | None = None  # the MIFAL_TEST_SEED the test failed with, when it is known (`MIFAL_TEST_SEED=N` replays it)


class FlakyTestView(BaseModel):
    """One row of the flaky-test registry (docs/flaky-tests.md)."""

    test_id: str
    state: Literal["active", "quarantined", "unproven", "dormant", "fixed"]
    count: int
    runs: int = 0  # distinct runs (CI: heads) within 7 days that count towards a fix ticket
    load_runs: int = 0  # distinct runs within 7 days seen only under load (not counted)
    first_seen: str
    last_seen: str
    quarantined_at: str | None = None
    days_quarantined: int | None = None  # whole days in quarantine; None unless quarantined
    overdue: bool = False  # quarantined for over 7 days
    fix_ticket: int | None = None
    prior_ticket: int | None = None  # the older fix ticket whose fix was not proven, when the test failed again
    fixed_at: str | None = None  # when the fix merged; an unproven row becomes fixed 14 quiet days later
    quarantine_passes: int = 0  # quarantine runs in a row that passed
    cause: str = ""  # #1518: what made the test flaky, from the last merged fix ("" = none given)
    occurrences: list[FlakyOccurrence] = Field(default_factory=list)  # the last 10


class TestTimePoint(BaseModel):
    __test__ = False  # not a pytest class

    sha: str
    short_sha: str
    at: str
    seconds: float


class TestTimeFile(BaseModel):
    __test__ = False  # not a pytest class

    file: str
    seconds: float
    delta_s: float | None = None  # growth against the commit a week earlier (only in `growth`)


class TestTimeCheck(BaseModel):
    """The "Run tests" check's last real duration next to its timeout (#256)."""

    __test__ = False  # not a pytest class

    name: str
    duration_s: float
    timeout_s: int


class TestTimeView(BaseModel):
    """The Test time panel of the Logs page (docs/ci.md): empty lists mean no CI data yet."""

    __test__ = False  # not a pytest class

    totals: list[TestTimePoint] = Field(default_factory=list)  # oldest first, 90 days
    slowest: list[TestTimeFile] = Field(default_factory=list)  # ten, newest commit
    growth: list[TestTimeFile] = Field(default_factory=list)  # ten, grew most in 7 days
    check: TestTimeCheck | None = None
