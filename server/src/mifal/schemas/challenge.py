"""Schemas: the Challenger's challenges, their events and rulings (#1208, docs/challenger.md)."""

from __future__ import annotations

import logging

from pydantic import BaseModel, Field, field_validator, model_validator

from .challenge_request import ChallengeRequestOut


class ChallengeEvidence(BaseModel):
    type: str  # run | step | finding | note
    ref: str
    fact: str = ""


class ChallengeFollowup(BaseModel):
    """#1218: the ticket that fixes the cause, and where its follow-through stands."""

    ticket: int
    merged_at: str | None = None
    result: str | None = None  # retired | already_retired | not_fixed | over_limit | error


class ChallengeEffect(BaseModel):
    """#1219: what an applied change should improve, by when, and how it ended."""

    text: str
    metric: str
    direction: str  # down | up
    size: float
    window_days: int
    applied_at: str
    due_at: str
    status: str  # pending | worked | did_not_work
    baseline: float | None = None
    baseline_n: int = 0
    result: float | None = None
    result_n: int = 0
    checked_at: str | None = None
    undo_offered_at: str | None = None
    undone_at: str | None = None


class ChallengePlain(BaseModel):
    """#1281: the three plain texts of a card, always filled, at most 2 short sentences each (docs/challenger.md "Plain texts")."""

    summary: str  # In short: what was found and what is proposed
    gain: str = ""  # What you get: what is better after the change; empty for a look card without its own text (#1288)
    risk: str  # The risk: what can go wrong, and how sure this is


class ChallengeEstimateStored(BaseModel):
    """#1289: the estimate kept when the owner clicked the main button."""

    median: float
    low: float  # 25%
    high: float  # 75%
    n: int  # finished tickets it was made from
    at: str


class ChallengeCostEstimate(BaseModel):
    """#1289: the cost of what the main button does, a typical one and not this one. Not the cost chip, not "What it costs"."""

    text: str | None = None  # the line of an open card with a proposal; null for a card about the owner
    stored: ChallengeEstimateStored | None = None
    real_usd: float | None = None  # all the runs of the linked ticket, stored when it merged
    summary: str | None = None  # "Estimated about $3 ($2 to $5), it cost $4.10." on an applied or closed card


class ChallengeCardFactCheck(BaseModel):
    """#1312 D8: the newest fact check linked to a card; `result` is holds | flipped | error | timeout | running."""

    id: int
    result: str
    at: str | None = None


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
    action: str = ""  # #1276: the own action of an `own_action` proposal (retire_note, filler_off, filler_on, queue_rewrite)
    action_note: str = ""  # ... and the note it is for
    trade: str = ""
    ugly: str = ""
    plain: ChallengePlain
    cost_estimate: ChallengeCostEstimate = Field(default_factory=ChallengeCostEstimate)
    cost_amount: float | None = None
    cost_unit: str = ""
    state: str
    outcome: str | None = None
    linked_ticket: int | None = None
    linked_fact_checks: list[str] = Field(default_factory=list)
    linked_note: str | None = None
    followup: ChallengeFollowup | None = None
    created_at: str
    updated_at: str
    effect: ChallengeEffect | None = None
    fact_check: ChallengeCardFactCheck | None = None
    waiting_since: str | None = None  # #1312 D10: when a Your call card came to Your call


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


class ChallengeStanding(BaseModel):
    """#1312 D17: where a pending effect stands now, measured for the open drawer only. `value` is None with no data."""

    value: float | None = None
    n: int = 0  # how many runs (merged tickets, or cases) the number rests on
    since: str  # when the measuring window began (the apply)


class ChallengeDetail(Challenge):
    standing: ChallengeStanding | None = None
    events: list[ChallengeEvent] = Field(default_factory=list)
    cases: list[ChallengeCase] = Field(default_factory=list)
    requests: list[ChallengeRequestOut] = Field(default_factory=list)  # #1264: what the look asked the owner for
    second_look_pending: bool = False  # #1264: all answered, something allowed, no second look made a card: it can be run again


class ChallengeTicketRequest(BaseModel):
    ticket: int  # the ticket the owner created from the card (the store refuses a number below 1 with `error: ... next: ...`)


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
    cases_now: int | None = None  # #1312 D19: the cases of the newest other card of the pattern; null when there is none
    challenge_id: int | None = None
    revoked_at: str | None = None
    revoked_by: str | None = None


class ChallengeDroppedItem(BaseModel):
    at: str
    title: str
    reason: str


class ChallengeDropped(BaseModel):
    dropped: int  # this week's drops (resets on Monday, #1312 D25)
    items: list[ChallengeDroppedItem] = Field(default_factory=list)


class ChallengeLastLook(BaseModel):
    """The newest saved look at a run; `reason` is set for a failed look."""
    run: str
    at: str
    outcome: str
    reason: str = ""
    cost_usd: float = 0.0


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


class ChallengeBudgetLedgerRow(BaseModel):
    at: str
    kind: str
    status: str  # reserved | booked
    billing: str  # api | subscription
    amount_usd: float
    challenge_id: int | None = None
    title: str = ""
    model: str = ""  # #1312 D20: the model paid work runs on (the setting); empty for free work


class ChallengeBudgetKind(BaseModel):
    """#1312 D20: one line of the By kind table; `free` work (fact check runs, scorecards) has no cost."""

    kind: str
    count: int
    spent_usd: float
    share: float  # of this week's spend, 0 to 1
    free: bool = False


class ChallengeCostEstimates(BaseModel):
    """#1289: how good the estimates were, once at least 5 cards have an estimate and a real cost."""

    cards: int
    inside_range: int
    median_ratio: float | None = None  # real cost / estimate, the median
    text: str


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
    kinds: list[ChallengeBudgetKind] = Field(default_factory=list)
    blocked: ChallengeBudgetBlocked | None = None
    weeks: list[ChallengeBudgetWeek]  # 8, oldest first, this week last
    ledger: list[ChallengeBudgetLedgerRow] = Field(default_factory=list)  # this week's lines, newest first
    cost_estimates: ChallengeCostEstimates | None = None


class ChallengeMarker(BaseModel):
    """`GET /challenges/markers` (#1219): one dashboard line per applied challenge."""

    challenge_id: int
    kind: str
    title: str
    applied_at: str
    status: str  # the effect: pending | worked | did_not_work
    outcome: str | None = None  # the challenge's own outcome once closed
    metric: str
    direction: str
    undone: bool = False


class ChallengerScoreRate(BaseModel):
    n: int
    k: int
    rate: float | None = None
    few: bool  # n under 5: show the counts


class ChallengerScore(BaseModel):
    """`GET /challenges/score` and `GET /manager/scoreboard?role=challenger` (#1219): the Challenger's own record."""

    days: int
    opened: int
    proven: int  # reached the owner's call
    not_proven: int
    accepted: int
    dismissed: int
    own_actions: int  # accepted proposals that were own actions
    undone: int
    hit_rate: ChallengerScoreRate  # applied changes that worked, of those settled


class RegressionCandidate(BaseModel):
    """#1215: a merged ticket that may have caused a bug, with the reason."""

    ticket: int
    pr: int | None = None
    sha: str = ""
    files: list[str] = Field(default_factory=list)
    reason: str = ""
    merged_at: str | None = None  # #1312 D25: when the commit landed; missing on a candidate stored before


class RegressionGuess(BaseModel):
    ticket: int
    why: str = ""
    cost_usd: float = 0.0


class RegressionEvent(BaseModel):
    id: int
    at: str
    kind: str  # guessed | confirmed | changed | not_regression | auto
    who: str
    caused_by: int | None = None
    source: str | None = None
    why: str = ""


class Regression(BaseModel):
    """`GET /challenges/regressions/{number}`: the cause of a bug. `caused_by` 0 = "not a regression", None = not decided."""

    number: int
    caused_by: int | None = None
    source: str | None = None  # owner | auto
    candidates: list[RegressionCandidate] = Field(default_factory=list)
    guess: RegressionGuess | None = None
    blocked: str | None = None  # the `error: ... next: ...` line when the weekly cap refused the guess
    computed_at: str = ""
    events: list[RegressionEvent] = Field(default_factory=list)


class RegressionAnswer(BaseModel):
    number: int
    caused_by: int
    source: str


class RegressionChangeRequest(BaseModel):
    ticket: int


# ---- the Challenger's looks (#1213) ----------------------------------------------------------------------------


class LookEvidence(BaseModel):
    type: str  # run | step | finding | note
    ref: str
    fact: str = ""


class LookFactCheck(BaseModel):
    """#1265: a script that shows whether the claim is true. The owner reads it and allows it before it first runs; it runs
    with no network, in a clean copy with no installed packages. `fact_checks.create` refuses a bad one: it is dropped."""

    script: str
    expect_exit: int = 0
    expect_contains: str = ""
    timeout_s: int = 30
    files: list[str] = Field(default_factory=list)
    proves: str = ""  # one sentence: what the script shows


class ChallengerLook(BaseModel):
    """The structured answer of one look. Code checks every evidence reference before a card opens."""

    what_happened: str = Field(min_length=1)
    title: str  # a question
    claim: str = ""
    kind: str = "R1"  # a catalogue id (docs/challenger.md)
    evidence: list[LookEvidence] = Field(min_length=1)
    proposal_kind: str = "none"  # ticket_draft | setting_change | own_action | none
    proposal_text: str = ""
    own_action: str = ""  # #1276: with proposal_kind own_action, one of retire_note, filler_off, filler_on, queue_rewrite
    own_action_note: str = ""  # ... and the id of the note it is for
    trade: str = ""
    ugly: str = ""
    summary: str = ""  # #1281: In short, in plain words (at most 2 short sentences); a missing or too long one never drops the card
    gain: str = ""  # What you get
    risk: str = ""  # The risk, and how sure this is
    fact_check: LookFactCheck | None = None  # at most one, and none is normal

    @field_validator("summary", "gain", "risk", mode="before")
    @classmethod
    def _lenient_plain(cls, v: object) -> object:
        """A plain text that is not a string is empty: the card shows its claim, trade or ugly line instead."""
        return v.strip() if isinstance(v, str) else ""

    @field_validator("fact_check", mode="before")
    @classmethod
    def _lenient_fact_check(cls, v: object) -> object:
        """A fact check that does not fit the shape is dropped (with a log line), never the card."""
        if v is None or isinstance(v, LookFactCheck):
            return v
        try:
            return LookFactCheck.model_validate(v)
        except ValueError as exc:
            logging.getLogger("mifal.challenger_look").warning("challenger: dropped a fact check that does not fit: %s", exc)
            return None

    @field_validator("title")
    @classmethod
    def _question(cls, v: str) -> str:
        v = v.strip()
        if not v.endswith("?"):
            raise ValueError("the title must be a question")
        return v


class ChallengeLookRequest(BaseModel):
    """Exactly one of `run` ("ticket/seq") or `challenge_id`."""

    run: str | None = None
    challenge_id: int | None = None
    question: str = Field("", max_length=2000)  # #1202 "Challenge this": the owner's doubt, in their words
    subject: str = Field("", max_length=200)  # what it is about (a note, a reviewer, a setting)

    @model_validator(mode="after")
    def _one(self):
        if (self.run is None) == (self.challenge_id is None):
            raise ValueError("error: give either run or challenge_id. next: send {\"run\": \"12/1\"} or {\"challenge_id\": 4}")
        return self


class ChallengeLookResult(BaseModel):
    outcome: str  # card | joined | note | dropped | failed
    challenge_id: int | None = None
    reason: str = ""
    cost_usd: float = 0.0
    what_happened: str = ""
    requests: int = 0  # #1264: how many requests the look stored as open on its card


class ChallengeRequestAnswered(BaseModel):
    """#1264: the answered request, how many are still open, and the second look it started (when it was the last one)."""

    request: ChallengeRequestOut
    open_requests: int = 0
    second_look: ChallengeLookResult | None = None


class ChallengeActionRequest(BaseModel):
    """#1217: one own action of the Challenger. `note` is a note id (`repos/<owner>/<repo>/gotchas/x`)."""

    action: str  # retire_note | filler_off | filler_on | queue_rewrite
    note: str
    why: str
    challenge_id: int | None = None


class ChallengeActionResult(BaseModel):
    taken: bool  # false: past the weekly limit, `card` carries the action instead
    event: int | None = None
    card: int | None = None
    action: str
    note: str
    message: str = ""
    moved: bool | None = None  # over the limit: whether the card reached your_call


class ChallengeAction(BaseModel):
    id: int
    at: str
    action: str
    note: str
    title: str = ""
    why: str = ""
    challenge_id: int | None = None
    undone: bool = False
    undoable: bool = True
    undo_until: str | None = None  # when the Inbox notice of the action ends (7 days after it)


class ChallengeActions(BaseModel):
    count: int  # taken this week
    limit: int  # own_actions_per_week
    actions: list[ChallengeAction] = Field(default_factory=list)


class ChallengeUndoResult(BaseModel):
    undone: bool
    event: int
    action: str
    note: str
