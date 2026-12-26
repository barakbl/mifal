"""The board: tickets, their triage and what is waiting on them."""

from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from .clock import utcnow


class IssueRow(SQLModel, table=True):
    """Cache of open GitHub issues (and closed ones that have runs)."""

    __tablename__ = "issues"

    number: int = Field(primary_key=True)
    title: str = ""
    body: str = ""
    state: str = "open"  # open | closed
    url: str = ""
    author: str | None = None
    labels_json: str = "[]"
    assignees_json: str = "[]"
    comments_count: int = 0
    created_at: str = ""
    updated_at: str = ""
    synced_at: datetime = Field(default_factory=utcnow)
    #: Ready-column order (lower first); None = by ready_since
    queue_pos: float | None = None
    #: merge line (docs/merge-stage.md): the order of the PRs of one repo and base branch that wait for their turn to
    #: merge (lower first); None = not in the line. `merge_base` is the line's base branch.
    merge_pos: float | None = None
    merge_base: str | None = None
    #: first time mifal saw the trigger label on this issue
    ready_since: datetime | None = None
    #: phase 4: the workflow that claimed this issue (None = unclaimed); mirrored by the `mifal:wf:<id>` label
    workflow_id: str | None = Field(default=None, index=True)
    #: phase 4: bare trigger label but no workflow could be chosen (docs/workflows.md §4)
    needs_workflow: bool = False
    #: dependencies: the issues blocking this one as last seen (JSON list of {repo, number, state, url, title})
    blocked_by_json: str = "[]"
    #: how many of those are still open; > 0 holds the unstarted run back in the scheduler
    blocked_open: int = 0
    #: a low-priority ticket (a flaky-test fix, docs/flaky-tests.md) waits behind every other Ready task
    low_priority: bool = False
    #: umbrellas: this issue has sub-issues (or is a mifal checklist umbrella); it never runs itself
    umbrella: bool = False
    #: the umbrella this issue is a sub-issue of (None = none)
    parent: int | None = Field(default=None, index=True)
    #: the `mifal:no-stack` label is on it (read by the stacked-umbrella runs)
    no_stack: bool = False
    #: #1215: the merged ticket that caused this bug (0 = "not a regression", None = not decided) and who said so
    #: (`owner` | `auto`)
    caused_by: int | None = None
    caused_by_source: str | None = None
    #: an umbrella whose sub-tickets were queued by "Ready" (the board shows it in progress)
    tracking: bool = False
    #: umbrellas: how many sub-tickets are closed / how many there are, as of the last sync (the board's "2/5")
    sub_done: int = 0
    sub_total: int = 0
    #: signature of the last hand edit of a mifal label that sync reverted with a comment (so one change gets one
    #: comment); cleared when the labels are in line again. Added with `ensure_columns`
    label_revert_sig: str | None = None
    #: issue #622: the autonomy level of this ticket (1, 2 or 3); None = the board default. Added with `ensure_columns`
    autonomy: int | None = None
    #: issue #832: the owner's Coder model family (sonnet | opus) and effort for this ticket; None = Default
    model_override: str | None = None
    effort_override: str | None = None


class TriageRow(SQLModel, table=True):
    """Triage (docs/triage.md): a new GitHub issue waiting for the owner to pick a board, and what was decided.

    Mifal-only data: `IssueRow` stays the cache of GitHub."""

    __tablename__ = "triage"

    number: int = Field(primary_key=True)
    state: str = "untriaged"  # untriaged | triaged
    arrived_at: datetime = Field(default_factory=utcnow)
    #: the stored Haiku suggestion (JSON); None = none was stored (unavailable, slow or unsure)
    suggestion_json: str | None = None
    triaged_at: datetime | None = None
    #: the batch id of a bulk apply (a single triage has its own id too), for "undo the whole batch"
    batch: str | None = None
    board: str | None = None
    priority: str | None = None
    labels_json: str = "[]"
    #: what the triage changed, so undo can put it back (JSON)
    undo_json: str | None = None
    undone_at: datetime | None = None
    #: how a decision made outside the Triage page got here: board | run | github (None = decided on the Triage page).
    #: Added with `ensure_columns`
    via: str | None = None


class SuggestionRow(SQLModel, table=True):
    """The manager's suggestion ledger (docs/manager.md, "Scoring"): one row per decision that was shown in the Inbox or
    applied automatically, scored later on agreement (did the owner take it) and outcome (did it remove the cause)."""

    __tablename__ = "suggestions"

    id: int | None = Field(default=None, primary_key=True)
    at: str = ""
    role: str = "manager"
    kind: str = Field(default="", index=True)
    problem_key: str = Field(default="", index=True)
    ticket: int | None = Field(default=None, index=True)
    decision_event_id: int | None = Field(default=None, index=True)
    model: str | None = None
    effort: str | None = None
    prompt_sha: str | None = None
    escalated: bool = False
    first_opinion: str | None = None
    options_json: str = "[]"
    recommended: str | None = None
    confidence: float | None = None
    chosen: str | None = None
    source: str | None = None  # inbox | telegram | chat | auto
    person: str | None = None
    agreed: bool | None = None
    outcome: str = "pending"  # pending | worked | failed | undone | dismissed | resolved_alone | expired
    outcome_at: str | None = None
    outcome_reason: str = ""
    #: when an option was applied, which one, and for `wait` how many minutes (the outcome window comes from these)
    applied_at: str | None = None
    applied_action: str | None = None
    wait_minutes: int | None = None
    #: the recommended option's forecast (#1034): the window it asked for and the sign to look for; `on_time` is
    #: true when the cause was gone within it, false when late, null without a forecast
    expect_within_min: int | None = None
    expect_sign: str | None = None
    on_time: bool | None = None
    #: the ugly lines of the applied option, kept when the row ends `failed` or `undone` (JSON list)
    ugly_json: str = "[]"


class TicketOkRow(SQLModel, table=True):
    """The text of another author's ticket that the owner said OK to (docs/security.md). Every run reads this text, never the
    live one, until the owner answers a change. `refused_sha`: the owner chose to go on with the old text for that change."""

    __tablename__ = "ticket_ok"

    number: int = Field(primary_key=True)
    author: str | None = None
    title: str = ""
    body: str = ""
    sha: str = ""
    ok_at: datetime = Field(default_factory=utcnow)
    ok_by: str = "owner"
    refused_sha: str | None = None
