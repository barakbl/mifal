"""Schemas: a ticket's Coder model and effort override (issue #832, docs/workflows.md)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .common import Effort

#: the model families the owner can pick; None = Default (the workflow node, the agent file, then `default_model`)
ModelFamily = Literal["sonnet", "opus"]


class ModelEffort(BaseModel):
    model: str | None = None
    effort: str | None = None


class ModelChange(BaseModel):
    """One owner change, kept in `run.json` (`model_changes`) for the Model tips report."""

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    at: str
    by: str = "owner"
    from_: ModelEffort = Field(default_factory=ModelEffort, alias="from")
    to: ModelEffort = Field(default_factory=ModelEffort)
    first_step: str | None = None  # the Coder step the change first applied to
    followed_tip: bool | None = None  # the new setting equals the Planner's tip (None: no tip)


class TipEffortRecord(BaseModel):
    """Issue #1308: what the Planner's effort tip decided for the run's Coder, kept in `run.json` (`tip_effort`)."""

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    mode: Literal["on", "compare"]
    hard: bool
    # the effort that ran: high = hard on high, medium = hard on medium, low = hard below medium (left out)
    group: Literal["high", "medium", "easy", "low"]
    own_setting: bool | None = None  # the ticket's own model or effort was in force (None: stored before #1326)
    from_: str | None = Field(None, alias="from")  # the effort without the tip
    to: str | None = None  # the effort the Coder started with
    reason: str = ""


class TipModelRecord(BaseModel):
    """Issue #1350: what the Planner's model tip decided for the run's Coder, kept in `run.json` (`tip_model`)."""

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    mode: Literal["off", "on", "compare"]  # off: only pins the decision, so a run that started keeps its model
    hard: bool  # the tip says opus
    # the model that ran: opus = a hard ticket on Opus, sonnet = a hard ticket that stayed (compare), easy = no opus tip
    group: Literal["opus", "sonnet", "easy"]
    own_setting: bool = False  # the ticket's own model or effort was in force
    from_: str | None = Field(None, alias="from")  # the model id without the tip
    to: str | None = None  # the model id the Coder started with
    reason: str = ""


class PlannerBoostRecord(BaseModel):
    """Issue #1382: what the stronger Planner setting decided for the run's Planner, kept in `run.json` (`planner_boost`)."""

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    mode: Literal["on", "compare"]
    # boosted = raised (or already there), stays = the comparison's other half, own_setting = the configured model or
    # effort was already Opus or high (left out of the comparison)
    group: Literal["boosted", "stays", "own_setting"]
    from_: ModelEffort = Field(default_factory=ModelEffort, alias="from")  # model id and effort without the boost
    to: ModelEffort = Field(default_factory=ModelEffort)  # what the Planner started with
    reason: str = ""


class IssueModelBody(BaseModel):
    """`PUT /issues/{n}/model`: null = Default."""

    model: ModelFamily | None = None
    effort: Effort | None = None


class IssueModel(BaseModel):
    model: ModelFamily | None = None  # the ticket's own value
    effort: Effort | None = None
    effective_model: str = ""  # what the next Coder step uses (family name when it is one, else the raw id)
    effective_effort: str | None = None
    default_model: str = ""  # what Default resolves to
    default_effort: str | None = None


class ModelEstimate(BaseModel):
    """`GET /issues/{n}/model/estimate`: the Coder's cost per round, from this repo's history."""

    from_usd: float | None = None
    to_usd: float | None = None
    basis: Literal["history", "price_ratio"] = "history"
    from_samples: int = 0
    to_samples: int = 0
    cheaper: bool = False
    from_model: str | None = None  # the model id each number belongs to: 5.5 and 5.6 runs are not mixed (#1349)
    to_model: str | None = None


class CoderModelPreset(BaseModel):
    """`GET /issues/{n}/review/coder-model`: the model and effort a "send back to the Coder" is preset with (#1066)."""

    preset: ModelEffort
    why: str
    current: ModelEffort
    estimate: ModelEstimate
