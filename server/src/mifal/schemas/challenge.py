"""Schemas: the Challenger's challenges, their events and rulings (#1208, docs/challenger.md)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ChallengeEvidence(BaseModel):
    type: str  # run | step | finding | note
    ref: str
    fact: str = ""


class Challenge(BaseModel):
    id: int
    target: str
    kind: str
    subject: str = ""
    pattern_key: str = ""
    title: str
    claim: str = ""
    evidence: list[ChallengeEvidence] = Field(default_factory=list)
    evidence_level: int = 1
    proposal_kind: str = "none"
    proposal_text: str = ""
    trade: str = ""
    ugly: str = ""
    cost_amount: float | None = None
    cost_unit: str = ""
    state: str
    outcome: str | None = None
    linked_ticket: int | None = None
    linked_fact_checks: list[str] = Field(default_factory=list)
    created_at: str
    updated_at: str


class ChallengeEvent(BaseModel):
    id: int
    at: str
    kind: str
    from_state: str | None = None
    to_state: str | None = None
    who: str
    why: str = ""
    data: dict[str, object] = Field(default_factory=dict)


class ChallengeCase(BaseModel):
    id: int
    run_ref: str = ""
    cost_usd: float | None = None
    at: str


class ChallengeDetail(Challenge):
    events: list[ChallengeEvent] = Field(default_factory=list)
    cases: list[ChallengeCase] = Field(default_factory=list)


class ChallengeDismissRequest(BaseModel):
    reason: str = ""  # empty is refused by the store with `error: ... next: ...`


class Ruling(BaseModel):
    id: int
    pattern_key: str
    kind: str
    subject: str = ""
    reason: str
    created_at: str
    case_count: int = 0
    challenge_id: int | None = None
    revoked_at: str | None = None
    revoked_by: str | None = None


class ChallengeDropped(BaseModel):
    dropped: int


class ChallengeBudgetBlocked(BaseModel):
    reason: str  # budget_cap
    message: str  # the `error: ... next: ...` line


class ChallengeBudgetChallenge(BaseModel):
    challenge_id: int | None = None
    title: str = ""
    spent_usd: float


class ChallengeBudgetWeek(BaseModel):
    week: str
    starts_at: str
    spent_usd: float


class ChallengeBudget(BaseModel):
    """`GET /challenges/budget` (#1212): this week's meter and the past weeks."""

    week: str
    week_starts_at: str
    resets_at: str
    cap_usd: float
    spent_usd: float  # booked + held, this week
    reserved_usd: float  # of which still held by running jobs
    remaining_usd: float
    by_kind: dict[str, float]
    by_challenge: list[ChallengeBudgetChallenge]
    by_billing: dict[str, float]
    blocked: ChallengeBudgetBlocked | None = None
    weeks: list[ChallengeBudgetWeek]  # 8, oldest first, this week last
