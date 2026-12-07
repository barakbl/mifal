"""Schemas: design studio jobs and budget (docs/design-studio.md)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

#: a studio job's lifecycle (docs/design-studio.md)
StudioJobStatus = Literal["running", "succeeded", "failed"]

#: default run budget of a design run, in USD; raisable from the studio
STUDIO_DEFAULT_BUDGET_USD = 10.0


class StudioJob(BaseModel):
    """One short one-shot agent job of a parked design run: a step-like entry with its cost and files."""

    id: str  # "j1"
    kind: str  # what the job is for (set by the studio action that starts it)
    status: StudioJobStatus = "running"
    model: str | None = None
    started_at: str
    ended_at: str | None = None
    duration_ms: int | None = None
    #: while running: the most the job may still cost (reserved against the run budget); then the real cost
    cost_usd: float = 0.0
    cap_usd: float = 0.0
    num_turns: int | None = None
    #: files under `design/jobs/<id>/`
    prompt_file: str | None = None
    output_file: str | None = None
    error: str | None = None


class StudioState(BaseModel):
    """`GET /issues/{n}/design`: what the studio page shows."""

    ticket: str
    seq: int
    status: str
    stage: str  # the node the run is parked at
    budget_usd: float
    spent_usd: float
    remaining_usd: float
    #: the budget is used up: the studio is paused until it is raised
    paused: bool
    jobs: list[StudioJob] = Field(default_factory=list)
    options: list[dict[str, object]] = Field(default_factory=list)
    #: the design issue's title (the feature grill's starting name)
    title: str = ""


class RaiseBudgetRequest(BaseModel):
    #: the new run budget; it can only go up
    budget_usd: float = Field(gt=0, le=1000)


class StartStudioJobRequest(BaseModel):
    kind: str = Field("job", min_length=1, max_length=40, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    prompt: str = Field(min_length=1, max_length=20000)
    system_prompt: str = Field("", max_length=20000)
    model: str | None = None
    #: per-job caps; the budget cap still applies on top
    max_turns: int = Field(8, ge=1, le=40)
    timeout_s: int = Field(300, ge=10, le=1800)
    max_budget_usd: float = Field(1.0, gt=0, le=50)


class BriefState(BaseModel):
    """`GET/PUT /issues/{n}/design/brief` and the answer of approve."""

    markdown: str = ""
    has_ui: bool = True
    #: the saved brief is the one posted on the issue
    approved: bool = False
    comment_url: str | None = None
    #: demos exist: an edit is a change request for the editing stage (ticket 3)
    demos_exist: bool = False


class SaveBriefRequest(BaseModel):
    markdown: str = Field(max_length=40_000)
    has_ui: bool = True


class ApproveBriefRequest(BaseModel):
    markdown: str = Field(max_length=40_000)
    has_ui: bool = True
