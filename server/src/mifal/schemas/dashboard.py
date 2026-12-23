"""Schemas: dashboard."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

from .common import RunKind, RunStatus, StepStatus, TokenUsage
from .dashboard_tips import DashEffortComparison, DashModelComparison, DashPlannerComparison, DashTipGroup
from .merge import MergeStageRecord
from .workflow import StepNodeType


class DashStep(BaseModel):
    """One step segment of a run (the dashboard's timeline bar)."""

    id: str
    role: str | None = None
    node_type: StepNodeType
    status: StepStatus
    started_at: str | None = None
    finished_at: str | None = None  # None while the step runs


class DashPr(BaseModel):
    number: int
    url: str
    state: Literal["open", "closed", "merged"] | None = None
    merged_at: str | None = None


class DashRun(BaseModel):
    seq: int
    kind: RunKind
    feedback_kind: Literal["review", "conflict", "verify", "checks", "sendback", "stub"] | None = None
    status: RunStatus
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    duration_ms: int | None = None
    waited_ms: int = 0
    cost_usd: float = 0.0
    tokens: TokenUsage = Field(default_factory=TokenUsage)
    billing: Literal["api", "subscription"] | None = None
    error_reason: str | None = None
    pr: DashPr | None = None
    #: `verify` runs: the release that was deployed
    release: str | None = None
    steps: list[DashStep] = Field(default_factory=list)


class DashWorkflow(BaseModel):
    id: str | None = None
    name: str = ""
    color: str = ""


class DashLane(BaseModel):
    """One ticket, or one "Repo exploration" lane per repo for its explore runs."""

    key: str
    repo: str
    repo_name: str
    workflow: DashWorkflow = Field(default_factory=DashWorkflow)
    explore: bool = False
    issue_number: int | None = None
    title: str = ""
    url: str | None = None
    running: bool = False
    last_activity: str = ""
    runs: list[DashRun] = Field(default_factory=list)
    stages: list[MergeStageRecord] = Field(default_factory=list)  # merge stages, after the runs


class DashLive(BaseModel):
    """Counts right now: not windowed (they follow the repo and workflow filters only)."""

    running: int = 0
    queued: int = 0
    waiting: int = 0


class DashKpiWindow(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: str = Field(alias="from")
    to: str
    finished: int = 0
    succeeded: int = 0
    failed: int = 0
    cancelled: int = 0
    success_pct: float | None = None  # succeeded / (succeeded + failed) * 100; None with no succeeded or failed run
    cost_usd: float = 0.0
    tokens: TokenUsage = Field(default_factory=TokenUsage)
    billing_api: int = 0
    billing_subscription: int = 0
    prs_merged: int = 0
    prs_closed: int = 0
    merge_rate_pct: float | None = None  # merged / (merged + closed unmerged) * 100
    median_lead_time_ms: int | None = None  # ticket's first run start -> PR merged_at


class DashKpis(BaseModel):
    live: DashLive = Field(default_factory=DashLive)
    current: DashKpiWindow
    previous: DashKpiWindow


class DashDay(BaseModel):
    date: str  # local day (the request's `tz`), YYYY-MM-DD
    succeeded: int = 0
    failed: int = 0
    cancelled: int = 0
    other: int = 0  # still running, waiting, queued or interrupted
    cost_usd: float = 0.0


class DashBreakdownRow(BaseModel):
    key: str
    label: str
    count: int = 0  # steps (by role) or runs (by repo / board)
    cost_usd: float = 0.0
    duration_ms: int = 0


class DashFailureReason(BaseModel):
    reason: str
    count: int


class DashAttention(BaseModel):
    repo: str
    repo_name: str
    ticket: str
    seq: int
    issue_number: int | None = None
    title: str = ""
    status: RunStatus
    reason: str | None = None
    at: str
    #: #238: the attention item this row is built from
    kind: str | None = None
    link: str | None = None


class DashReviewer(BaseModel):
    """One row of the Reviewers table: a reviewer (its node name) over the runs of the filters."""

    node_name: str
    sessions: int = 0  # succeeded review steps
    cost_usd: float = 0.0
    blocking: int = 0
    should_fix: int = 0
    nice_to_have: int = 0
    accepted: int = 0  # `fixed` findings plus follow-ups that became a ticket
    raised: int = 0
    resolution_rate: float | None = None  # accepted / raised; None with nothing raised
    cost_per_accepted: float | None = None  # None when nothing was accepted
    rounds: int = 0  # review rounds (sessions that produced a verdict)
    rounds_changes: int = 0  # ... in which the reviewer asked for changes
    changes_share: float | None = None


class DashBreakdowns(BaseModel):
    by_role: list[DashBreakdownRow] = Field(default_factory=list)  # step data of the runs in the returned lanes
    by_repo: list[DashBreakdownRow] = Field(default_factory=list)
    by_board: list[DashBreakdownRow] = Field(default_factory=list)
    failure_reasons: list[DashFailureReason] = Field(default_factory=list)
    attention: list[DashAttention] = Field(default_factory=list)
    model_tips: list[DashTipGroup] = Field(default_factory=list)  # issue #827: Coder tip against what ran
    effort_comparison: DashEffortComparison = Field(default_factory=DashEffortComparison)  # issue #1308
    model_comparison: DashModelComparison = Field(default_factory=DashModelComparison)  # issue #1350
    planner_comparison: DashPlannerComparison = Field(default_factory=DashPlannerComparison)  # issue #1382
    reviewers: list[DashReviewer] = Field(default_factory=list)  # the runs of the filters, not only the returned lanes


class DashboardResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: str = Field(alias="from")
    to: str
    tz: str
    lanes: list[DashLane] = Field(default_factory=list)
    total_lanes: int = 0
    truncated: bool = False
    kpis: DashKpis
    series: list[DashDay] = Field(default_factory=list)
    breakdowns: DashBreakdowns = Field(default_factory=DashBreakdowns)
