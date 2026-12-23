"""The Brain section of the dashboard (#1357, docs/dashboard.md "Brain"): what entered and left the brain, what was
refused, what waits, whether the notes help and whether the judge is right."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

BrainStatKey = Literal[
    "notes.start", "notes.end",
    "entered.total", "entered.owner", "entered.judge", "entered.evidence", "entered.not_recorded",
    "left.total", "left.recheck", "left.use", "left.challenger", "left.owner", "left.not_recorded",
    "not_let_in.owner", "not_let_in.judge", "not_let_in.evidence", "not_let_in.expired",
    "waiting.owner", "waiting.second_run",
    "help.reached", "help.unused", "help.failures", "help.with_note", "help.missed",
    "judge.let_in", "judge.let_in_wrong", "judge.dropped", "judge.dropped_overruled",
]


class BrainReason(BaseModel):
    code: str
    count: int


class BrainNumber(BaseModel):
    key: BrainStatKey
    count: int | None = None  # None: not recorded (the source did not exist yet for the whole window)
    recorded_since: str | None = None
    reasons: list[BrainReason] = Field(default_factory=list)


class BrainTotals(BaseModel):
    start: int = 0
    entered: int = 0
    left: int = 0
    end: int = 0


class BrainWeek(BaseModel):
    week: str  # the Monday of the week, `YYYY-MM-DD`, in the chosen time zone
    entered: int = 0
    left: int = 0
    notes: int = 0  # notes at the end of the week (clipped to the window)


class BrainItem(BaseModel):
    repo: str | None = None
    id: str
    title: str
    at: str | None = None
    reason: str | None = None
    exists: bool = False  # the note is in the merged vault now (so the Knowledge page can open it)


class BrainStats(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: str = Field(alias="from")
    to: str
    empty: bool = True
    totals: BrainTotals = Field(default_factory=BrainTotals)
    numbers: list[BrainNumber] = Field(default_factory=list)
    weeks: list[BrainWeek] = Field(default_factory=list)
    too_few_failures: bool = True
    judge_shown: bool = False
    items: list[BrainItem] | None = None  # only with `list=<key>`
