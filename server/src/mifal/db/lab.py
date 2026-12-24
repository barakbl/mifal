"""The Lab: experiments and what happened to them (#1385, docs/lab.md). Lists and objects are JSON columns."""

from __future__ import annotations

from sqlalchemy import Index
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
