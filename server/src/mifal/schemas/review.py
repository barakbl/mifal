"""Schemas: review."""

from __future__ import annotations

from pydantic import BaseModel, Field, field_validator

from .agents import MAX_PLANNER_QUESTIONS
from .common import Effort
from .model_override import ModelFamily
from .web import WebChoice


SEND_BACK_NOTE_MAX = 5000


class OneMoreRound(BaseModel):
    """`GET /issues/{n}/one-more-round`: a failed `retries_exhausted` run with an open PR can be sent back once more;
    `note` is the findings it left (what the Send back dialog starts with)."""

    available: bool
    pr: int | None = None
    note: str = ""


class SendBackRequest(BaseModel):
    note: str
    model: ModelFamily | None = None  # #1066: the Coder's model for the next round (the ticket's override, by the owner)
    effort: Effort | None = None

    @field_validator("note")
    @classmethod
    def _note_length(cls, v: str) -> str:
        v = v.strip()
        if not 1 <= len(v) <= SEND_BACK_NOTE_MAX:
            raise ValueError(f"The note must be 1 to {SEND_BACK_NOTE_MAX} characters")
        return v


class AnswerReviewRequest(BaseModel):
    answers: list[str] = Field(default_factory=list, max_length=MAX_PLANNER_QUESTIONS)
    note: str = Field("", max_length=8000)
    web_choices: list[WebChoice] = Field(default_factory=list, max_length=50)  # #713: hosts on the plan screen
    #: #1066: only the `coder` choice of a "not done" review reads these (the ticket's override, by the owner)
    model: ModelFamily | None = None
    effort: Effort | None = None


class CloseReviewRequest(BaseModel):
    note: str = Field("", max_length=8000)


class FinishDesignRequest(BaseModel):
    """End a parked design run: with a docs PR (the issue stays open until it merges) or, with none, close the issue."""

    pr_number: int | None = None
    pr_url: str = ""
    branch: str = ""
    base_branch: str = ""
    docs_path: str = ""  # the design folder (`docs/design/<ref>/`): files outside it make the docs PR medium risk
    note: str = Field("", max_length=8000)


class CloseFailedRequest(BaseModel):
    """Close a failed task: the optional reason goes to the repo's log history only."""

    reason: str = Field("", max_length=2000)


class AcceptDesignRequest(BaseModel):
    """Accept a design umbrella as it is, without the design acceptance passing: the reason is required."""

    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("a reason is required")
        return v.strip()
