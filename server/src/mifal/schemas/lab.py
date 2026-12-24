"""Schemas: the Lab's experiments as the API answers them (#1385, docs/lab.md)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict


class LabExperiment(BaseModel):
    """One experiment: its plan, state and result. The same fields as `LabExperimentRow`, with lists and objects as JSON."""

    model_config = ConfigDict(extra="ignore")

    id: int
    repo: str
    mode: Literal["trial", "explore"]
    state: str
    version: int
    previous_id: int | None = None
    replicates: int | None = None
    stop_reason: str = ""
    verdict: str | None = None
    result: dict[str, Any] | None = None
    decision: str | None = None
    decision_note: str = ""
    locked_at: str | None = None
    plan_hash: str = ""
    replication: Literal["not_repeated", "confirmed", "not_confirmed"] | None = None
    created: str
    updated: str
    question: str = ""
    source: str = "owner"
    background: str = ""
    background_refs: list[str] = []
    h1: str = ""
    h0: str = ""
    other_explanations: str = ""
    change: dict[str, Any] | None = None
    step: str = ""
    main_measure: str = ""
    side_measures: list[str] = []
    min_difference: float | None = None
    tickets: int | None = None
    looks: list[int] = []
    budget_usd: float | None = None


class LabEvent(BaseModel):
    at: str
    kind: str
    from_state: str = ""
    to_state: str = ""
    who: str = ""
    note: str = ""


class LabExperimentDetail(LabExperiment):
    events: list[LabEvent]
    earlier: list[LabExperiment]
    replications: list[LabExperiment]


class LabDecided(LabExperimentDetail):
    warnings: list[str] = []


class LabCount(BaseModel):
    counted: int
    with_difference: int
    expected_false: float
    text: str


class LabList(BaseModel):
    items: list[LabExperiment]
    count: LabCount
