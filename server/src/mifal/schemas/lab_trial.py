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
    """One side of a Trial of the Planner with the defaults filled in (#1419). A change of the catalog adds its own setting
    (#1460), for example a number; the planner's three changes add none."""

    model_config = ConfigDict(extra="allow")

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
    #: #1460: what the main measure says for this side, only when the measure is not file match (which has `file_match` above)
    value: float | None = None
    #: #1465, a bring-your-own test: what one command did in one case. `files` is the list of its output files; `error` the reason of a
    #: side that did not give a score
    exit_code: int | None = None
    score: float | None = None
    stdout: str | None = None
    stderr: str | None = None
    seconds: float | None = None


class LabTicketPlans(BaseModel):
    """Both plans of one ticket, after the Trial has ended."""

    ticket: int
    #: #1465: the name of the case of a bring-your-own test
    case: str | None = None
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
    mean_file_match: float | None = None
    mean_cost_usd: float | None = None
    mean_minutes: float | None = None
    cost_usd: float | None = None
    #: #1465, a bring-your-own test: the average time of the command in seconds
    mean_seconds: float | None = None
    #: #1460: the average of the main measure, only when it is not file match
    mean_measure: float | None = None


class LabOwnCheckSide(BaseModel):
    """One command of `POST .../check` (#1465): what it did, its score or why it has none."""

    exit_code: int | None = None
    score: float | None = None
    error: str = ""
    stdout: str = ""
    stderr: str = ""
    seconds: float | None = None
    files: list[str] = []


class LabOwnCheck(BaseModel):
    """`POST .../check` (#1465): one case of a draft on both sides, in random order, with no verdict."""

    id: int
    case: str
    first: Literal["a", "b"]
    #: the case is not used in the Trial (a case of a list); false for an extra case of "repeat N times"
    excluded: bool
    a: LabOwnCheckSide
    b: LabOwnCheckSide


class LabStoppedSides(BaseModel):
    """The averages of a stopped Trial over its counted tickets (#1422): it has no result to read them from."""

    a: LabSideAverages
    b: LabSideAverages


class LabMeasureRef(BaseModel):
    """The unit and the direction of a measure (#1460): `higher` means a bigger number is better, `lower` a smaller one."""

    id: str
    name: str
    unit: str
    direction: Literal["higher", "lower"]


class LabBlockStep(BaseModel):
    id: str
    name: str
    sentence: str


class LabBlockValue(BaseModel):
    value: str
    label: str


class LabBlockChange(BaseModel):
    """What can be different between side A and side B (#1460)."""

    id: str
    step: str
    name: str
    sentence: str
    type: Literal["choice", "number", "text", "on_off"]
    values: list[LabBlockValue]
    #: other values than the listed ones are accepted too (a model id)
    open: bool
    #: the changes this one makes at once
    combines: list[str]


class LabBlockMeasure(LabMeasureRef):
    """What is counted (#1460), with the usual spread when it is known and what it does not say."""

    step: str
    sentence: str
    spread: float | None
    limit_note: str


class LabNumber(BaseModel):
    """A number the Trial stores for each side, which a measure can divide by another (#1461)."""

    id: str
    name: str
    unit: str
    direction: Literal["higher", "lower"]


class LabFileMatchCheck(BaseModel):
    """#1461: the mean file match of both sides next to a verdict about cost, minutes or turns; `text` says when the cheaper side was worse."""

    a: float
    b: float
    cheaper: Literal["a", "b"] | None = None
    text: str | None = None


class LabBlocks(BaseModel):
    """The catalog of what can be replayed, changed and counted: `GET /api/repos/{repo}/lab/blocks`."""

    steps: list[LabBlockStep]
    changes: list[LabBlockChange]
    measures: list[LabBlockMeasure]
    numbers: list[LabNumber]
