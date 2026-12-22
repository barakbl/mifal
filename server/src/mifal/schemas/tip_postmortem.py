"""The post-mortem of the Planner's Coder tips (issue #1309, docs/dashboard.md "Model tips"): a verdict per run, the
owner's corrections, the written post-mortem and the rules the owner accepted."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .dashboard_tips import DashEffortComparison

TipVerdictKey = Literal["too_low", "too_high", "right", "cant_tell"]
TipNext = Literal["keep", "off", "longer"]


class TipRound(BaseModel):
    """One Coder round and what caused it. `counts` is False for a flaky test, the environment, a usage limit, a merge
    conflict or the owner's own new wish."""

    n: int
    kind: str  # base | check | review | unknown | flaky | environment | limit | conflict | sendback
    text: str
    counts: bool = True


class TipCorrection(BaseModel):
    verdict: TipVerdictKey
    note: str = ""
    at: str = ""


class TipVerdictRow(BaseModel):
    ref: str  # "<ticket>/<seq>", what corrections and the post-mortem name a run by
    ticket: str
    seq: int
    title: str | None = None
    started_at: str | None = None
    tip: str
    why: str = ""
    hard: bool = False
    ran: str | None = None
    status: str = ""
    rounds: list[TipRound] = Field(default_factory=list)
    counted_rounds: int = 0
    rule_verdict: TipVerdictKey
    reason: str
    correction: TipCorrection | None = None
    verdict: TipVerdictKey  # the effective one: the correction when there is one
    rule_ids: list[str] = Field(default_factory=list)  # the rules the run's Planner had


class TipRule(BaseModel):
    id: str
    text: str
    pattern: str = ""
    accepted_at: str = ""
    postmortem: str | None = None


class TipRuleEffect(BaseModel):
    """The share of right tips before and after a rule. `status`: not_enough | helped | did_not_help."""

    rule_id: str
    status: str = "not_enough"
    before_runs: int = 0
    after_runs: int = 0
    before_share: float | None = None
    after_share: float | None = None


class PostmortemPattern(BaseModel):
    text: str
    verdict: TipVerdictKey
    tickets: list[str] = Field(default_factory=list)


class PostmortemRule(BaseModel):
    text: str
    pattern: str = ""
    wrong_tickets: list[str] = Field(default_factory=list)
    right_tickets: list[str] = Field(default_factory=list)
    covers_wrong: int = 0
    total_wrong: int = 0
    would_flip: int = 0  # right tips with the same trait that the rule would now call wrong
    state: Literal["proposed", "accepted", "rejected"] = "proposed"


class Postmortem(BaseModel):
    id: str
    from_: str = Field(alias="from")
    to: str
    created_at: str
    estimate_usd: float = 0.0
    cost_usd: float = 0.0
    answer_1: str  # did high effort help: written by code from the numbers
    enough: bool = False
    patterns: list[PostmortemPattern] = Field(default_factory=list)
    dropped_patterns: int = 0
    dropped_rules: int = 0
    rules: list[PostmortemRule] = Field(default_factory=list)
    next: TipNext = "longer"
    next_text: str = ""
    runs: int = 0

    model_config = {"populate_by_name": True, "serialize_by_alias": True}


class TipReport(BaseModel):
    from_: str = Field(alias="from")
    to: str
    rows: list[TipVerdictRow] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)
    comparison: DashEffortComparison = Field(default_factory=DashEffortComparison)
    estimate_usd: float = 0.0
    running: bool = False
    rules: list[TipRule] = Field(default_factory=list)
    rule_effects: list[TipRuleEffect] = Field(default_factory=list)
    postmortems: list[Postmortem] = Field(default_factory=list)  # newest first

    model_config = {"populate_by_name": True, "serialize_by_alias": True}


class TipCorrectionReq(BaseModel):
    verdict: TipVerdictKey
    note: str = Field("", max_length=300)


class PostmortemReq(BaseModel):
    from_: str | None = Field(None, alias="from")
    to: str | None = None
    tz: str | None = None

    model_config = {"populate_by_name": True}


class PostmortemRuleReq(BaseModel):
    action: Literal["accept", "reject"]
    text: str | None = Field(None, max_length=400)
