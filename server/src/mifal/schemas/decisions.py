"""Schemas: decisions (issue #621): what the Planner decided, and where the Coder departed from it."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, PrivateAttr, model_validator

from .common import RiskLevel


class QuestionOption(BaseModel):
    """One answer the Planner offers to a question (issue #622)."""

    id: str = ""
    label: str = ""
    description: str = ""  # an old question: one line that says what the answer means
    #: #1474: what the answer gives and what it costs; empty in an old question
    you_get: str = ""
    catch: str = ""


MIN_OPTIONS, MAX_OPTIONS = 2, 4


class PickFact(BaseModel):
    """#1473: one fact of `recommended_why`, marked with the part of the question where the owner can read it."""

    claim: str = ""  # a piece of recommended_why
    part: str = ""  # where_we_are, what, why_matters, question, change_note or options
    quote: str = ""  # a piece of that part (of an option: its label, you_get or catch) that holds the fact


class PlannerQuestion(BaseModel):
    """A question of the Planner for the owner (issue #622): 2 to 4 options and a recommended one; free text is
    always allowed too. An old plain-string question loads with `options=[]` and renders as free text."""

    id: str = ""
    question: str = ""
    options: list[QuestionOption] = Field(default_factory=list)
    recommended: str | None = None  # an option id (or label)
    #: #1474: the shape of a question (docs/autonomy.md "Questions with options"); all empty in an old question
    where_we_are: str = ""
    what: str = ""
    why_matters: str = ""
    recommended_why: str = ""
    reversible: bool | None = None  # None = not known
    change_note: str = ""
    #: #1473: each fact the reason uses, with where the question holds it (checked in `question_shape.problems`)
    recommended_facts: list[PickFact] = Field(default_factory=list)
    about: str = ""  # set by mifal: the decision's title or the ticket's own words; matches a reply, never shown as the question

    @model_validator(mode="before")
    @classmethod
    def _from_string(cls, v: object) -> object:
        return {"question": v} if isinstance(v, str) else v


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
    #: #1474: the question to ask about this decision (autonomy 1 and 2). Read from the Planner's answer, never stored or served
    ask: PlannerQuestion | None = Field(default=None, exclude=True)
    #: #1580: the title was made from the question (the Planner sent none). Not a field: never stored, served or sent
    _title_from_question: bool = PrivateAttr(default=False)

    @property
    def title_from_question(self) -> bool:
        return self._title_from_question

    def with_title_from_question(self, title: str) -> Decision:
        """A copy with `title`, made from this decision's question."""
        copy = self.model_copy(update={"title": title})
        copy._title_from_question = True
        return copy


class DecisionChange(BaseModel):
    """The Coder's handoff entry: it departed from the decision `id`."""

    id: str
    new_choice: str
    why: str = ""


