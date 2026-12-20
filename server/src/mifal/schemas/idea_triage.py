"""Schemas: Move to Triage (an idea becomes one or several GitHub issues)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .common import MAX_BATCH_TASKS, MAX_NEW_ISSUE_BODY, MAX_NEW_ISSUE_TITLE

#: Answer: written under `## Answers`; ask: stays under `## Open questions` (the run asks it); coder: `Coder decides`
#: (with an optional constraint); drop: left out of the issue (the brief keeps it)
IdeaQuestionChoice = Literal["answer", "ask", "coder", "drop"]
IdeaTriageMode = Literal["one", "several"]


class IdeaTriageTicket(BaseModel):
    title: str = Field(min_length=1, max_length=MAX_NEW_ISSUE_TITLE)
    body: str = Field("", max_length=MAX_NEW_ISSUE_BODY)
    tags: list[str] = Field(default_factory=list, max_length=12)
    #: positions (0-based) of the tickets of the same request that must finish first
    blocked_by: list[int] = Field(default_factory=list, max_length=MAX_BATCH_TASKS)


class IdeaTriageQuestion(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    choice: IdeaQuestionChoice = "ask"
    answer: str = Field("", max_length=2000)  # choice answer
    constraint: str = Field("", max_length=1000)  # choice coder: optional
    ticket: int = Field(0, ge=0)  # the ticket (position) that carries it


class IdeaTriageImage(BaseModel):
    file_id: int
    name: str


class IdeaTriagePreview(BaseModel):
    """What the dialog shows before anything is sent. `several` is empty until asked for (an AI split costs money)."""

    one: IdeaTriageTicket
    several: list[IdeaTriageTicket] = []
    split_error: str = ""  # the split fell back to one ticket
    questions: list[IdeaTriageQuestion] = []
    images: list[IdeaTriageImage] = []
    cost_usd: float = 0.0


class IdeaTriageRequest(BaseModel):
    mode: IdeaTriageMode = "one"
    tickets: list[IdeaTriageTicket] = Field(min_length=1, max_length=MAX_BATCH_TASKS)
    questions: list[IdeaTriageQuestion] = Field(default_factory=list, max_length=60)
    idea_url: str = Field("", max_length=500)  # where the idea lives in mifal, for the link back
    umbrella_title: str = Field("", max_length=MAX_NEW_ISSUE_TITLE)


class IdeaTriagedTicket(BaseModel):
    number: int
    title: str
    url: str = ""
    tags: list[str] = []


class IdeaTriageResult(BaseModel):
    tickets: list[IdeaTriagedTicket]
    umbrella: int | None = None
    warnings: list[str] = []
