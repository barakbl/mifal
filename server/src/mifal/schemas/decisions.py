"""Schemas: decisions (issue #621): what the Planner decided, and where the Coder departed from it."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from .common import RiskLevel


class Decision(BaseModel):
    """One decision of the plan. The Coder implements it as fixed; a departure goes in its handoff."""

    id: str = ""
    title: str = ""  # one line, e.g. "Retry of POST /issues/batch"
    choice: str = ""
    alternatives: list[str] = Field(default_factory=list)  # 1 to 3 short lines
    reason: str = ""
    risk: RiskLevel = "low"  # high = migration, data loss, security, breaking a public API, large blast radius
    reversible: bool = True
    kind: Literal["product", "technical"] = "technical"  # product = a decision the ticket should have made
    #: #1128: how it was made. All optional, so a run file written before still loads (and shows no label)
    source: Literal["ticket", "plan"] | None = None  # ticket = an open question of the ticket; plan = the Planner found it
    question: str = ""  # source ticket: the ticket's own text
    settled_by: Literal["owner", "coder_decides", "skipped", "planner"] | None = None
    settled_where: Literal["ticket", "mifal", "github", "manager"] | None = None  # only for `owner`
    settled_by_login: str | None = None  # the GitHub login of a GitHub answer
    settled_at: str | None = None
    constraint: str = ""  # coder_decides: the owner's constraint
    note: str = ""  # e.g. "this workflow cannot ask"


class DecisionChange(BaseModel):
    """The Coder's handoff entry: it departed from the decision `id`."""

    id: str
    new_choice: str
    why: str = ""


class QuestionOption(BaseModel):
    """One answer the Planner offers to a question (issue #622)."""

    id: str = ""
    label: str = ""
    description: str = ""


MIN_OPTIONS, MAX_OPTIONS = 2, 4


class PlannerQuestion(BaseModel):
    """A question of the Planner for the owner (issue #622): 2 to 4 options and a recommended one; free text is
    always allowed too. An old plain-string question loads with `options=[]` and renders as free text."""

    id: str = ""
    question: str = ""
    options: list[QuestionOption] = Field(default_factory=list)
    recommended: str | None = None  # an option id (or label)

    @model_validator(mode="before")
    @classmethod
    def _from_string(cls, v: object) -> object:
        return {"question": v} if isinstance(v, str) else v
