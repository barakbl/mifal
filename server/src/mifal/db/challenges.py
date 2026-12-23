"""The challenger: cards, their events, requests, rulings, fact checks and spending."""

from __future__ import annotations

from sqlalchemy import Index
from sqlmodel import Field, SQLModel


class ChallengeRow(SQLModel, table=True):
    """A challenge of the Challenger (docs/challenger.md): a question with its evidence, a test and a proposal."""

    __tablename__ = "challenges"
    __table_args__ = (Index("ix_challenges_kind_subject_state", "kind", "subject", "state"),)

    id: int | None = Field(default=None, primary_key=True)
    target: str = Field(default="", index=True)  # brain | run | setup | owner
    kind: str = ""  # an id of the catalogue (B1, R3, ...)
    subject: str = ""  # what the kind is about: a note id, a step, a reviewer, a pattern
    pattern_key: str = ""  # `kind:subject` unless the rule gave another; the key of a ruling
    title: str = ""  # always a question
    claim: str = ""
    evidence_json: str = "[]"  # [{type: run|step|finding|note, ref, fact}]
    evidence_level: int = 1
    proposal_kind: str = "none"  # ticket_draft | setting_change | own_action | none
    proposal_text: str = ""
    trade: str = ""
    ugly: str = ""
    cost_amount: float | None = None
    cost_unit: str = ""
    state: str = Field(default="new", index=True)  # new | testing | your_call | applied | closed
    outcome: str | None = None  # worked | did_not_work | dismissed | not_proven (when closed)
    linked_ticket: int | None = None
    linked_fact_checks_json: str = "[]"
    created_at: str = ""
    updated_at: str = ""
    #: who made the card (#1276): rule | look | owner ("" for a card of an older version); only `rule` cards wait in a queue
    source: str = ""
    #: an `own_action` proposal as fields, not only text: one of `challenger_actions.ACTIONS` and the note it is for
    action: str = ""
    action_note: str = ""
    #: what a measured rule (B5, B7, B10) saw when it made or last updated the card: text hash, share, bytes
    measure_json: str = "{}"
    #: #1281: the three plain texts a look wrote (summary, gain, risk); a rule card's texts are made by code when it is read
    plain_json: str = "{}"
    #: #1289: the estimate kept when the owner clicked the main button (median, low, high, n, at); "{}" = none
    estimate_json: str = "{}"
    #: #1289: the cost of all the runs of the linked ticket, stored when it merged
    real_cost_usd: float | None = None


class ChallengeEffectRow(SQLModel, table=True):
    """What an applied challenge should change (#1219, docs/challenger.md "Did it help?"): the number, the direction, the
    size and the window, with the baseline taken on apply. The sweep settles it when the window ends."""

    __tablename__ = "challenge_effects"

    id: int | None = Field(default=None, primary_key=True)
    challenge_id: int = Field(index=True, unique=True)
    metric: str = ""  # rework_share | cost_per_ticket_usd | cases
    direction: str = "down"  # down | up
    size: float = 0.0  # relative change, 0.15 = 15%
    window_days: int = 14
    baseline: float | None = None  # the number over the window before apply; None = not enough data then
    baseline_n: int = 0
    applied_at: str = ""
    due_at: str = ""
    status: str = Field(default="pending", index=True)  # pending | worked | did_not_work
    result: float | None = None
    result_n: int = 0
    checked_at: str | None = None
    text: str = ""  # the sentence on the card
    undo_offered_at: str | None = None
    undone_at: str | None = None
    undone_by: str | None = None


class ChallengeCaseRow(SQLModel, table=True):
    """One case the Challenger's rules saw. A case with no `challenge_id` did not reach the card rule: it is a note on
    the run's scorecard."""

    __tablename__ = "challenge_cases"

    id: int | None = Field(default=None, primary_key=True)
    kind: str = ""
    subject: str = ""
    target: str = ""
    run_ref: str = ""
    evidence_json: str = "[]"
    cost_usd: float | None = None
    at: str = ""
    challenge_id: int | None = Field(default=None, index=True)


class ChallengeEventRow(SQLModel, table=True):
    """Every change of a challenge: who did what and why."""

    __tablename__ = "challenge_events"

    id: int | None = Field(default=None, primary_key=True)
    challenge_id: int = Field(index=True)
    at: str = ""
    kind: str = ""  # opened | case_added | state | ruling | ruling_revoked
    from_state: str | None = None
    to_state: str | None = None
    who: str = ""  # owner | a login | challenger | rule
    why: str = ""
    data_json: str = "{}"


class ChallengeRequestRow(SQLModel, table=True):
    """#1264: something a look asks the owner for (a web page, more budget). `state` is open | allowed | denied | failed;
    `reason` is why a download failed. Every change is also a challenge event."""

    __tablename__ = "challenge_requests"

    id: int | None = Field(default=None, primary_key=True)
    challenge_id: int = Field(index=True)
    kind: str = ""  # web_page | budget
    url: str = ""  # the whole URL of a web_page
    amount_usd: float | None = None  # the maximum of a budget request
    why: str = ""
    state: str = "open"
    reason: str = ""
    answered_by: str | None = None
    answered_at: str | None = None
    created_at: str = ""


class RulingRow(SQLModel, table=True):
    """The owner's answer to an owner card (docs/challenger.md, "Owner cards"): do not raise this pattern again."""

    __tablename__ = "rulings"

    id: int | None = Field(default=None, primary_key=True)
    pattern_key: str = Field(default="", index=True)
    kind: str = ""
    subject: str = ""
    reason: str = ""
    created_at: str = ""
    case_count: int = 0  # the cases of the card when it was dismissed
    challenge_id: int | None = None
    revoked_at: str | None = None  # None = in force
    revoked_by: str | None = None


class ChallengeSpendRow(SQLModel, table=True):
    """The Challenger's ledger (#1212): one line per paid job. `reserved` holds the job's maximum, `booked` is the real
    cost, `released` is a dropped hold. `week` is the ISO week (UTC) of the reservation."""

    __tablename__ = "challenge_spend"

    id: int | None = Field(default=None, primary_key=True)
    at: str
    week: str = Field(index=True)
    amount: float = 0.0
    status: str = "reserved"  # reserved | booked | released
    kind: str = "other"  # look | fact_check | guess | other
    challenge_id: int | None = Field(default=None, index=True)
    job: str = Field(index=True)
    billing: str = "api"  # api | subscription (the amount is the measured cost, not a bill)


class ChallengeCounterRow(SQLModel, table=True):
    """Counters of the Challenger; `dropped_missing_evidence` counts challenges dropped for a reference that does not exist."""

    __tablename__ = "challenge_counters"

    key: str = Field(primary_key=True)
    value: int = 0


class ChallengeDropRow(SQLModel, table=True):
    """#1312 D25: a challenge dropped for a reference that does not exist, kept so "this week" can reset and the owner can see why."""

    __tablename__ = "challenge_drops"

    id: int | None = Field(default=None, primary_key=True)
    at: str = Field(default="", index=True)
    kind: str = ""
    subject: str = ""
    title: str = ""
    reason: str = ""


class FactCheckRow(SQLModel, table=True):
    """A fact check (docs/challenger.md, "Fact checks"): a script with an expected result that shows a claim is true."""

    __tablename__ = "fact_checks"

    id: int | None = Field(default=None, primary_key=True)
    subject_kind: str = Field(default="note", index=True)  # note | challenge
    subject: str = Field(default="", index=True)  # a note id or a challenge id
    script: str = ""
    expect_exit: int = 0
    expect_contains: str = ""  # a text the output must contain ("" = no demand)
    timeout_s: int = 30  # at most 60
    author: str = "challenger"  # challenger | owner
    last_result: str | None = None  # holds | flipped | error | timeout
    last_at: str | None = None
    last_output: str = ""  # the tail of the output
    files_json: str = "[]"  # the repo files the check names: a merge that changes one runs it again
    due_at: str | None = None  # set by a merge that changed a named file: the next upkeep pass runs it
    created_at: str = ""
    # #1265: the owner approves a script before its first run. None = stored before this: `author=challenger` waits, owner's runs
    approval: str | None = None  # approved | waiting | denied
    approved_hash: str | None = None  # sha256 of the script the answer was for: another script waits again
    answered_by: str | None = None
    answered_at: str | None = None
    proves: str = ""  # one sentence: what the script shows


class ChallengeFollowupRow(SQLModel, table=True):
    """A 'fix the cause' ticket linked to its note and its fact check (#1218, docs/challenger.md, "Follow-through")."""

    __tablename__ = "challenge_followups"

    ticket: int = Field(primary_key=True)
    note_id: str = Field(default="", index=True)
    challenge_id: int | None = Field(default=None, index=True)  # null for an environment or re-learning ticket with no card
    fact_check_id: int | None = None  # null: the newest check of the note, else the card's own
    source: str = "card"  # card | env | relearn
    linked_at: str = ""
    merged_at: str | None = None  # the ticket's PR merged
    settled_at: str | None = None  # the check ran after the merge and the outcome was applied: never again
    result: str | None = None  # retired | already_retired | not_fixed | over_limit | error
    tries: int = 0  # runs of the check that ended in an error or a timeout (a run counts once)
    tried_at: str | None = None  # `last_at` of the check run that was counted last


class FactCheckRunRow(SQLModel, table=True):
    """One run of a fact check."""

    __tablename__ = "fact_check_runs"

    id: int | None = Field(default=None, primary_key=True)
    fact_check_id: int = Field(index=True)
    at: str = ""
    result: str = ""  # holds | flipped | error | timeout
    exit_code: int | None = None
    duration_ms: int = 0
    output_tail: str = ""
    commit: str = ""  # origin/<base> when it ran
