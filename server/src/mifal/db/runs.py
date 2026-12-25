"""Runs and what they left behind. Files under .mifal/runtime/ are the source of truth for runs; these rows are rebuilt from
them (`runindex.reindex`) and exist so the board is one cheap query."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

from .clock import utcnow


class RunRow(SQLModel, table=True):
    """Index of run.json files."""

    __tablename__ = "runs"
    __table_args__ = (UniqueConstraint("ticket", "seq"),)

    id: int | None = Field(default=None, primary_key=True)
    ticket: str = Field(index=True)
    seq: int
    kind: str  # issue | feedback | explore
    status: str = Field(index=True)
    issue_number: int | None = Field(default=None, index=True)
    #: phase 4: the workflow that ran it (None = explore runs and runs from before workflows)
    workflow_id: str | None = None
    created_at: str = ""
    started_at: str | None = None
    finished_at: str | None = None
    duration_ms: int | None = None
    cost_usd: float = 0.0
    error_reason: str | None = None
    pr_number: int | None = None
    pr_url: str | None = None
    branch: str | None = None
    current_json: str = "[]"  # node ids running now
    #: phase 5: the run's latest planner risk (Risk JSON) so finished cards show it without reading run.json
    risk_json: str | None = None
    #: risk from the diff (DiffRisk JSON, with the per-file facts so a rule edit re-scores without git or GitHub)
    risk_diff_json: str | None = None
    #: dashboard columns (backfilled from run.json by `RunIndex.reindex`)
    tokens_input: int = 0
    tokens_output: int = 0
    tokens_cache_read: int = 0
    tokens_cache_write: int = 0
    billing: str | None = None
    workflow_version: int | None = None
    pr_state: str | None = None  # open | closed | merged
    pr_merged_at: str | None = None
    feedback_kind: str | None = None  # review | conflict | verify | checks | sendback | stub
    waited_ms: int = 0
    #: stacked umbrellas: the sub-ticket this run is stacked on, and whether the stack is paused
    stack_on: int | None = None
    stack_held: bool = False
    #: #398: `usage_limit` for a run paused by the Claude usage limit
    wait_reason: str | None = None
    updated_at: datetime = Field(default_factory=utcnow)


class HandledReview(SQLModel, table=True):
    """PR reviews that already produced (or were deliberately skipped for) a feedback run."""

    __tablename__ = "pr_reviews"

    review_id: int = Field(primary_key=True)
    pr_number: int
    issue_number: int
    run_ticket: str | None = None
    run_seq: int | None = None
    handled_at: datetime = Field(default_factory=utcnow)


class StubRow(SQLModel, table=True):
    """A stand-in a Coder declared because it waits on another ticket (issue #532)."""

    __tablename__ = "stubs"

    id: int | None = Field(default=None, primary_key=True)
    run_ticket: str = Field(index=True)
    run_seq: int
    step_id: str = ""
    file: str = ""
    line: int | None = None
    waits_on: int = Field(index=True)
    what: str = ""
    requirement: str = ""  # #1243: the requirement of the ticket the stand-in leaves unmet ("R11")
    status: str = "open"  # open | resolving | resolved | orphaned | dropped
    #: why it is orphaned, then how it was resolved: "feedback run <ticket>/<seq>" or "follow-up #N", and the issue number of a follow-up
    resolution: str = ""
    resolved_ticket: int | None = None
    created_at: datetime = Field(default_factory=utcnow)
    resolved_at: datetime | None = None


class FollowUp(SQLModel, table=True):
    """A reviewer's non-blocking "nice to fix" finding, kept until closed or turned into a ticket."""

    __tablename__ = "follow_ups"

    id: int | None = Field(default=None, primary_key=True)
    summary: str
    detail: str = ""  # the suggested fix as text (rows before the rank fields also hold "Where: file:line")
    reviewer: str = ""
    run_ticket: str = Field(index=True)
    run_seq: int
    step_id: str = ""
    status: str = "pending"  # pending | closed | ticket
    ticket_number: int | None = None
    ticket_url: str | None = None
    created_at: datetime = Field(default_factory=utcnow)
    impact: str | None = None  # high | medium | low
    effort: str | None = None  # S | M | L
    category: str | None = None
    file: str | None = None
    line: int | None = None
    pr_number: int | None = None
    workflow_id: str | None = None  # the source run's workflow
    ranked_by: str | None = None  # reviewer | backfill
    group_ticket: int | None = Field(default=None, index=True)  # issue number shared by rows grouped into one ticket
    #: triage (docs/phase2.md "Follow-up triage"): how many times the same finding was reported, and by which runs
    seen: int = 1
    seen_runs: str = ""  # JSON list of "ticket/seq" of the later reports
    closed_reason: str | None = None  # why triage closed it
    closed_by: str | None = None  # "triage" when triage closed it
    closed_at: datetime | None = None
    triage_sha: str | None = None  # the base head triage last judged the row at (or it was reopened at)


class FindingRow(SQLModel, table=True):
    """One reviewer finding of a run and what happened to it (docs/phase2.md "Findings and their outcomes").
    Rebuilt from the run folder by `runtime/finding_outcomes.py`; `outcome` is None while the run may still act on it."""

    __tablename__ = "findings"
    __table_args__ = (UniqueConstraint("run_ticket", "run_seq", "step_id", "ordinal", name="uq_findings_step_ordinal"),)

    id: int | None = Field(default=None, primary_key=True)
    run_ticket: str = Field(index=True)
    run_seq: int
    round: int = 1  # the reviewer node's 1-based review round in the run
    step_id: str = ""
    node_id: str = ""
    reviewer: str = ""  # node name
    ordinal: int = 0  # position in the step's verdict
    severity: str = ""  # blocking | should_fix | nice_to_have
    summary: str = ""
    file: str | None = None
    line: int | None = None
    #: fixed | raised_again | withdrawn | open_at_delivery | not_reached | follow_up | ticket | closed | duplicate_of | not_confirmed
    outcome: str | None = None
    outcome_at: datetime | None = None
    #: "step_id:ordinal" of the finding this one was merged into at a failed join (outcome `duplicate_of`)
    duplicate_of: str | None = None
    follow_up_id: int | None = Field(default=None, index=True)
    workflow_id: str | None = None
    created_at: datetime = Field(default_factory=utcnow)


class PremortemRiskRow(SQLModel, table=True):
    """A risk of the Premortem skill saved with the issue it was written for (docs/skills.md). The scoring ticket reads it."""

    __tablename__ = "premortem_risks"

    id: int | None = Field(default=None, primary_key=True)
    issue: int = Field(index=True)
    created_at: datetime = Field(default_factory=utcnow)
    model: str = ""
    prompt_sha: str = ""
    risk: str
    why_here: str = ""
    likelihood: str  # low | medium | high
    sign: str  # one of schemas.PREMORTEM_SIGNS
    prevention: str = ""


class ScorecardRow(SQLModel, table=True):
    """The scorecard of one finished run (#1207, docs/challenger.md): built by `runtime/scorecard.py`, rebuilt when the
    row is missing or `version` differs from the builder's. The run files stay the truth."""

    __tablename__ = "scorecards"
    __table_args__ = (UniqueConstraint("ticket", "seq", name="uq_scorecards_run"),)

    id: int | None = Field(default=None, primary_key=True)
    ticket: str = Field(index=True)
    seq: int
    version: int = 1
    data_json: str = "{}"
    built_at: datetime = Field(default_factory=utcnow)
