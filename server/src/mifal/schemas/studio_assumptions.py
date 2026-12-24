"""Schemas: what the designer assumed about the product's rules, and the owner's answers (#1414)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

AssumptionStatus = Literal["open", "right", "corrected"]
RulesStatus = Literal["", "checked", "unread", "no_documents"]


class Assumption(BaseModel):
    """One guess of the designer. `design/assumptions.json` keeps them per option."""

    id: str  # "s1"
    #: what the designer assumed
    text: str
    #: the screen of the brief it is about; "" when it is about none
    screen: str = ""
    #: what would settle it
    settles: str = ""
    status: AssumptionStatus = "open"
    #: the version whose job raised it
    version: str = ""
    #: the owner's correction (status `corrected`) and the approved change it made
    correction: str = ""
    pin: str | None = None
    answered_at: str = ""


class AssumptionAnswerRequest(BaseModel):
    """`POST .../assumptions/{id}/answer`: `right` confirms it, `correct` says what is right instead (it becomes an
    approved change), `reopen` takes a confirmation back."""

    answer: Literal["right", "correct", "reopen"]
    correction: str = Field("", max_length=1000)


class LeftOutDocument(BaseModel):
    path: str
    reason: str
