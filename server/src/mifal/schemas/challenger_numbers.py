"""The five Challenger numbers of the dashboard (#1214, docs/dashboard.md "Challenger numbers")."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .challenge import ChallengerScoreRate


class ChallengerBrain(BaseModel):
    notes: int | None = None  # notes in the vault
    mean_bytes_per_prompt: float | None = None  # mean brain bytes of a step's prompt
    reasoned_share: float | None = None  # injected notes with reason `failure` or `paths` / injected notes


class ChallengerPeriod(BaseModel):
    """One period of one scope. `state` is `not_enough_data` under 10 merged tickets: the five values are then None."""

    state: Literal["ok", "not_enough_data"]
    merged_tickets: int = 0
    runs: int = 0  # finished runs in the period
    clean_pass_rate: float | None = None
    rework_share: float | None = None
    cost_per_ticket_usd: float | None = None
    brain: ChallengerBrain = Field(default_factory=ChallengerBrain)
    needed_help_share: float | None = None


class ChallengerPoint(ChallengerPeriod):
    start: str  # ISO start of the bucket (clipped to the window)


class ChallengerScope(BaseModel):
    repo: str  # "all" or a repo id
    current: ChallengerPeriod
    previous: ChallengerPeriod
    series: list[ChallengerPoint] = Field(default_factory=list)


class ChallengerNumbers(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: str = Field(alias="from")
    to: str
    bucket: Literal["week", "day"]
    min_tickets: int
    scopes: list[ChallengerScope] = Field(default_factory=list)


class ChallengerGains(BaseModel):
    """Dollars a week, kept apart on purpose: measured (a change that settled `worked`) and estimated (applied, not yet
    settled). Never one total."""

    measured_usd_week: float = 0.0
    estimated_usd_week: float = 0.0


class ChallengerOwn(BaseModel):
    """`GET /dashboard/challenger/own`: the Challenger's own record summed over the selected repos."""

    days: int
    opened: int
    proven: int
    not_proven: int
    accepted: int
    dismissed: int
    own_actions: int
    undone: int
    hit_rate: ChallengerScoreRate
    oldest_waiting_days: int | None = None  # age of the oldest card waiting for the owner's call
    gains: ChallengerGains = Field(default_factory=ChallengerGains)
