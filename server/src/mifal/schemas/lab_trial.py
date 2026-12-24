"""Schemas: what a Trial of the Planner adds to the Lab's API (#1388, docs/api/1388-lab-trial)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class LabEstimateSide(BaseModel):
    basis: Literal["history", "price_ratio", "none"]
    usd: float | None = None
    minutes: float | None = None
    samples: int = 0


class LabEstimateSides(BaseModel):
    a: LabEstimateSide
    b: LabEstimateSide


class LabEstimate(BaseModel):
    """What the Trial will cost and how long it takes, and which basis it comes from."""

    usd: float | None = None
    hours: float | None = None
    sides: LabEstimateSides
    text: str


class LabSide(BaseModel):
    """One side of a Trial of the Planner with the defaults filled in (#1419)."""

    model: str | None = None
    effort: str | None = None


class LabSides(BaseModel):
    a: LabSide
    b: LabSide


class LabProgress(BaseModel):
    """Counts only: never a number of the measure before the Trial ends."""

    tickets: int
    counted: int
    left_out: int
    #: the tickets that still count and are not done (a reserve ticket replaces a left-out one)
    to_come: int


class LabTicketSide(BaseModel):
    model_config = ConfigDict(extra="ignore")

    model: str | None = None
    effort: str | None = None
    plan_md: str = ""
    files: list[str] = []
    #: #1422: the planned files that the merged change touched
    hit: list[str] = []
    file_match: float = 0.0
    recall: float = 0.0
    precision: float = 0.0
    cost_usd: float = 0.0
    minutes: float = 0.0
    turns: int | None = None
    questions: int = 0
    refused_calls: int | None = None
    error: str = ""


class LabTicketPlans(BaseModel):
    """Both plans of one ticket, after the Trial has ended."""

    ticket: int
    first: Literal["a", "b"]
    left_out: str | None = None
    merged_files: list[str] = []
    a: LabTicketSide | None = None
    b: LabTicketSide | None = None


class LabTicketRow(BaseModel):
    """One ticket of an ended Trial (#1422): the file match of both sides and how B stands against A, or why it was left out."""

    ticket: int
    title: str = ""
    a: float | None = None
    b: float | None = None
    outcome: Literal["better", "worse", "equal"] | None = None
    left_out: str | None = None


class LabSideAverages(BaseModel):
    model_config = ConfigDict(extra="ignore")

    tickets: int
    mean_file_match: float
    mean_cost_usd: float
    mean_minutes: float
    cost_usd: float


class LabStoppedSides(BaseModel):
    """The averages of a stopped Trial over its counted tickets (#1422): it has no result to read them from."""

    a: LabSideAverages
    b: LabSideAverages
