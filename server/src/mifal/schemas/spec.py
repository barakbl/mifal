"""Schemas: the requirement list of a design (`spec.json`, docs/design-studio.md, "Spec and requirement IDs")."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

RequirementKind = Literal["screen", "state", "constraint", "data", "flow", "carry", "layout"]
Verify = Literal["screenshot", "e2e", "unit", "manual"]


class Requirement(BaseModel):
    """One checkable item of the brief. Every requirement belongs to exactly one ticket (`ticket` once finished)."""

    id: str = Field(min_length=1, max_length=32)
    text: str = Field(max_length=4000)
    kind: RequirementKind
    screen: str | None = None
    state: str | None = None
    #: where in the brief it came from, e.g. `brief: Constraints #4`
    source: str = ""
    ticket: str | None = None
    #: the planned evidence
    verify: Verify = "screenshot"
    #: about the build order or the split itself: no build ticket owns it, Finish checks it against the split it made
    split_check: bool = False


class AnswerItem(BaseModel):
    """The answer to one open question of the brief: text, or "Coder decides" with an optional constraint."""

    question: str = Field(min_length=1, max_length=2000)
    answer: str = Field("", max_length=2000)
    coder_decides: bool = False
    #: #1501: the designer answers it (after a build or an Apply); with an optional constraint
    designer_decides: bool = False
    constraint: str = Field("", max_length=1000)


class SaveAnswersRequest(BaseModel):
    answers: list[AnswerItem] = Field(min_length=1, max_length=50)
