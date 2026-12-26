"""Schemas: an answer round (issue #1473). The owner answers first; the picks of mifal and of the owner's assistant come after.

Stored as `StepReview.picks` (run.json and review.json). Every field is optional with a default, so a review written before
loads as it always did. `blind_pick.py` owns what is done with these."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

PickReason = Literal["unclear", "cant_choose", "dont_care"]
NotCounted = Literal["not_in_question", "missing_fact"]
#: what the owner had seen before a pick: nothing, mifal's pick (after "not sure"), or it cannot be known (a GitHub reply)
Seen = Literal["nothing", "mifal_pick", "not_known"]


class Pick(BaseModel):
    """One pick of the owner: an option id, or own words (`text`, option None)."""

    question: str
    option: str | None = None
    text: str | None = None
    skipped: bool = False  # a question of the ticket (#1128) left empty on purpose: done, with no answer, counted nowhere


class Voice(BaseModel):
    """The assistant's pick, locked before the questions are shown to the owner."""

    option: str | None = None
    why: str = ""
    catches: dict[str, str] = Field(default_factory=dict)  # option id -> the catch of that option, locked with the pick
    locked_at: str | None = None
    late: bool = False  # came after the owner's first pick: shown, never counted


class QuestionPicks(BaseModel):
    id: str
    order: list[str] = Field(default_factory=list)  # the option ids in the order shown, the same on every device
    assistant: Voice | None = None
    first: Pick | None = None
    first_at: str | None = None
    final: Pick | None = None
    final_at: str | None = None
    not_sure: bool = False
    reason: PickReason | None = None
    revealed_at: str | None = None
    seen_first: Seen = "nothing"  # what the owner had seen when the first pick was made
    seen_assistant: Seen = "nothing"  # what the assistant had seen when it locked: nothing, or not known
    not_counted: NotCounted | None = None
    #: asked again after a missing fact (the assistant may lock once more for it) and the owner had seen mifal's pick before
    reasked: bool = False
    saw_mifal: bool = False
    changed_by: Literal["mifal", "assistant"] | None = None  # whose pick the owner switched to
    #: the question as shown: "old" (before #1474) or "new"; counted apart on the Dashboard
    shape: Literal["old", "new"] = "new"


class AnswerRound(BaseModel):
    round: int = 1
    state: Literal["first", "compare", "sent"] = "first"
    started_at: str | None = None
    #: the assistant: "open" (has not said yet), "locked" (picks stored), "none" (says it gives none)
    assistant_state: Literal["open", "locked", "none"] = "open"
    measured: bool = True  # False: answered in one step (a script, a GitHub reply, the manager)
    source: Literal["ui", "github", "manager", "telegram", "cli"] | None = None
    questions: list[QuestionPicks] = Field(default_factory=list)
    earlier: list[QuestionPicks] = Field(default_factory=list)  # questions asked again: kept, not counted


class PickIn(BaseModel):
    question: str
    option: str | None = None
    text: str | None = Field(None, max_length=8000)


class PicksRequest(BaseModel):
    """`POST /issues/{n}/review/picks/first` and `/final`."""

    round: int
    picks: list[PickIn] = Field(default_factory=list, max_length=20)
    note: str = Field("", max_length=8000)


class RevealRequest(BaseModel):
    round: int
    question: str
    reason: PickReason | None = None


class AssistantPickIn(BaseModel):
    question: str
    option: str
    why: str = Field(max_length=2000)
    catches: dict[str, str] = Field(default_factory=dict)


class AssistantRequest(BaseModel):
    round: int
    no_pick: bool = False
    picks: list[AssistantPickIn] = Field(default_factory=list, max_length=20)


class QuestionMark(BaseModel):
    round: int
    question: str


class AskAgainRequest(BaseModel):
    round: int
    question: str
    fact: str = Field(max_length=2000)
