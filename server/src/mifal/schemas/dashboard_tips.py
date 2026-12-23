"""The Model tips section of the dashboard (issue #827): the Planner's Coder tip against what ran."""

from __future__ import annotations

from pydantic import BaseModel, Field


class DashTipRun(BaseModel):
    repo: str  # the repo id (the run link)
    repo_name: str = ""
    ticket: str
    seq: int
    title: str | None = None
    tip: str  # "opus · high"
    why: str = ""
    ran: str | None = None  # "sonnet · medium"; None = no Coder step with a model yet
    coder_rounds: int = 0
    ci_failures: int = 0
    review_rounds: int = 0
    cost_usd: float = 0.0
    followed_tip: bool | None = None  # issue #832: an owner change that equals the tip
    owner_change: str | None = None  # issue #832: "sonnet · medium → opus · high"
    outcome: str = ""  # the run status, "merged" once its PR is


class DashTipGroup(BaseModel):
    """`key`: tip_opus_ran_sonnet | tip_sonnet_ran_sonnet | matched | other. The groups are exclusive."""

    key: str
    label: str
    count: int = 0
    avg_coder_rounds: float | None = None
    avg_ci_failures: float | None = None
    avg_review_rounds: float | None = None
    avg_cost_usd: float | None = None
    runs: list[DashTipRun] = Field(default_factory=list)


class DashEffortGroup(BaseModel):
    """One group of the effort comparison (issue #1308). `key`: hard_high | hard_medium | easy."""

    key: str
    label: str
    runs: int = 0
    default_effort_runs: int = 0  # older runs with no recorded effort, counted as medium
    enough: bool = False  # at least 20 runs: fewer is "not enough runs yet"
    one_round_share: float | None = None
    avg_coder_rounds: float | None = None
    median_coder_cost_usd: float | None = None
    median_run_cost_usd: float | None = None
    median_coder_ms: int | None = None
    median_run_ms: int | None = None
    failed_share: float | None = None  # failed or cancelled


class DashModelGroup(BaseModel):
    """One group of the model comparison (issue #1350). `key`: opus | sonnet."""

    key: str
    label: str
    runs: int = 0
    enough: bool = False  # at least 10 runs: fewer is "too few runs to tell"
    one_round_share: float | None = None
    avg_coder_rounds: float | None = None
    median_coder_cost_usd: float | None = None
    median_run_cost_usd: float | None = None
    median_run_ms: int | None = None


class DashModelComparison(BaseModel):
    """Tickets whose tip says Opus: those the Compare setting ran on Opus against those that stayed on Sonnet."""

    groups: list[DashModelGroup] = Field(default_factory=list)
    owner_excluded: int = 0  # runs left out because the ticket had its own model or effort
    enough: bool = False  # both groups have at least 10 runs


class DashEffortComparison(BaseModel):
    """Hard on high against hard on medium against easy, counted by code (no model runs)."""

    groups: list[DashEffortGroup] = Field(default_factory=list)
    owner_excluded: int = 0  # runs left out because the owner changed the model or effort
    #: the one-round share of the two hard groups: not_enough | more_than_chance | could_be_chance
    difference: str = "not_enough"
    difference_points: float | None = None  # hard on high minus hard on medium, in percentage points
    #: #1349: the Coder model id the numbers belong to (the latest run's; None: runs that did not record one). Runs on
    #: another model are never mixed in: each has its own comparison in `other_models`.
    model: str | None = None
    other_models: list[DashEffortComparison] = Field(default_factory=list)


class DashPlannerGroup(BaseModel):
    """One group of the Planner comparison (issue #1382). `key`: boosted | stays."""

    key: str
    label: str
    runs: int = 0
    enough: bool = False  # at least 20 runs: fewer is "not enough runs yet"
    one_round_share: float | None = None  # finished in one Coder round
    avg_coder_rounds: float | None = None
    failed_share: float | None = None  # failed or cancelled
    avg_planner_cost_usd: float | None = None
    median_planner_cost_usd: float | None = None
    avg_rework_cost_usd: float | None = None  # every step from the 2nd Coder step on
    median_rework_cost_usd: float | None = None
    avg_run_cost_usd: float | None = None
    median_run_cost_usd: float | None = None
    median_run_ms: int | None = None
    drift_runs: int = 0  # runs whose drift is known (a first diff with code files and a plan with `files`)
    median_drift: float | None = None  # share of the first diff's code files that the plan did not name
    drift_over_share: float | None = None  # share of the drift runs with more than 25% outside the plan


class DashPlannerSize(BaseModel):
    """The same two groups for runs whose first Coder diff has 1-3, 4-8 or 9+ code files."""

    key: str  # 1-3 | 4-8 | 9+
    groups: list[DashPlannerGroup] = Field(default_factory=list)


class DashPlannerComparison(BaseModel):
    """The stronger Planner against the one that stays, counted by code (no model runs)."""

    groups: list[DashPlannerGroup] = Field(default_factory=list)
    sizes: list[DashPlannerSize] = Field(default_factory=list)
    own_excluded: int = 0  # runs left out because the Planner's own model or effort was already Opus or high
    #: the one-round share: not_enough | more_than_chance | could_be_chance
    difference: str = "not_enough"
    difference_points: float | None = None  # stronger Planner minus stays, in percentage points
    extra_plan_cost_usd: float | None = None  # mean Planner cost, stronger minus stays (both groups enough)
    rework_saved_usd: float | None = None  # mean rework cost, stays minus stronger (both groups enough)
