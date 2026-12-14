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
