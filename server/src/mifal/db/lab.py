"""The Lab: experiments and what happened to them (#1385, docs/lab.md). Lists and objects are JSON columns."""

from __future__ import annotations

from sqlalchemy import Index, UniqueConstraint
from sqlmodel import Field, SQLModel


class LabExperimentRow(SQLModel, table=True):
    """One experiment of the Lab: the plan (locked on approval), its state and its result."""

    __tablename__ = "lab_experiments"
    __table_args__ = (Index("ix_lab_experiments_repo_state", "repo", "state"),)

    id: int | None = Field(default=None, primary_key=True)
    repo: str = Field(default="", index=True)
    mode: str = "trial"  # trial | explore
    question: str = ""
    source: str = "owner"  # owner | a challenge id | explore:ID (the Explore a Trial came from, #1387)
    background: str = ""
    background_refs_json: str = "[]"
    h1: str = ""
    h0: str = ""
    replicates: int | None = None  # the experiment this one repeats
    other_explanations: str = ""
    change_json: str = "null"  # {field, a, b}
    step: str = "planner"
    main_measure: str = ""
    side_measures_json: str = "[]"
    min_difference: float | None = None
    tickets: int | None = None
    looks_json: str = "[]"
    budget_usd: float | None = None
    state: str = "draft"  # draft | waiting | running | paused | counted | decided | stopped
    stop_reason: str = ""
    verdict: str | None = None  # clear | leaning | no_difference_seen | worse | not_proven
    result_json: str = "null"
    decision: str | None = None  # adopted | rejected | new_experiment
    decision_note: str = ""
    version: int = 1
    previous_id: int | None = None  # the record this version replaces
    locked_at: str | None = None
    plan_hash: str = ""
    self_check: str = ""  # "" for a real Trial; a self-check (same against same, good against bad) names its kind
    ticket_list_json: str = "[]"  # {"seed", "tickets": [{ticket, run, use}]} code picked (not a plan field); a plain list is read too
    #: why a paused experiment waits (#1386): the gate's code and its plain words; empty in every other state. Added with
    #: `ensure_columns`
    pause_code: str = ""
    pause_reason: str = ""
    #: run the next jobs without waiting for tickets (#1409, docs/lab.md "The gate"); not a plan field, so `plan_hash` ignores
    #: it. Added with `ensure_columns`
    no_wait: bool = False
    #: #1465: the plan of a bring-your-own test (`step: own`): {commit, cases, score, unit, better, time_limit_s, checked}; "null" for
    #: every other experiment. A plan field (locked by `plan_hash`) that is left out of the hash while it is null. Added with `ensure_columns`
    own_json: str = "null"
    created: str = ""
    updated: str = ""


class LabEventRow(SQLModel, table=True):
    """Who did what to an experiment."""

    __tablename__ = "lab_events"

    id: int | None = Field(default=None, primary_key=True)
    experiment_id: int = Field(index=True)
    at: str = ""
    kind: str = ""  # created | edited | state | decided | ...
    from_state: str = ""
    to_state: str = ""
    who: str = ""
    note: str = ""


class LabSpendRow(SQLModel, table=True):
    """The Lab's money ledger (#1386, docs/lab.md "Budget"): one line per reservation. `reserved` holds a job's maximum,
    `booked` is its real cost, `released` is a hold that was given back. With `billing` `subscription` the amount is a
    measure, not a bill."""

    __tablename__ = "lab_spend"

    id: int | None = Field(default=None, primary_key=True)
    at: str = ""
    experiment_id: int = Field(index=True)
    job_id: int = Field(index=True)
    status: str = "reserved"  # reserved | booked | released
    amount: float = 0.0
    billing: str = "api"  # api | subscription


class LabJobRow(SQLModel, table=True):
    """One job of an experiment's runner (#1386). A job and its ledger row change in one transaction."""

    __tablename__ = "lab_jobs"
    __table_args__ = (UniqueConstraint("experiment_id", "key", name="uq_lab_jobs_experiment_key"),)

    id: int | None = Field(default=None, primary_key=True)
    experiment_id: int = Field(index=True)
    key: str = ""  # the runner's own name for the job; a key is planned once per experiment
    title: str = ""
    payload_json: str = "{}"
    max_usd: float = 0.0
    status: str = "open"  # open | running | done | failed
    cost_usd: float | None = None
    billing: str | None = None  # api | subscription
    result_json: str = "null"
    error: str = ""
    attempts: int = 0
    created: str = ""
    started: str | None = None
    finished: str | None = None
