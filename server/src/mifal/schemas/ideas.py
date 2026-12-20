"""Schemas: ideas (the Ideas page, `mifal idea …`)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

IdeaMaturity = Literal["spark", "shaping", "ready", "in_work", "closed"]
IdeaStatus = Literal["active", "needs_you", "parked"]
IdeaSource = Literal["page", "header", "cli", "telegram", "run", "claude", "surprise"]

MAX_IDEA_TEXT = 2000


class IdeaNote(BaseModel):
    id: int
    text: str
    via: str = "page"
    created_at: str


class IdeaView(BaseModel):
    id: int
    title: str
    maturity: IdeaMaturity
    status: IdeaStatus
    tags: list[str] = []
    source_kind: IdeaSource
    source_detail: str = ""
    brief: str = ""
    brief_versions: int = 0
    notes: list[IdeaNote] = []
    ticket_number: int | None = None
    closed_reason: str | None = None
    ready_suggested: bool = False
    created_at: str
    updated_at: str


class IdeaList(BaseModel):
    ideas: list[IdeaView]
    starter_tags: list[str]


class NewIdea(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_IDEA_TEXT)
    tags: list[str] | None = None
    source_kind: IdeaSource = "page"
    source_detail: str = ""


class AddNote(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_IDEA_TEXT)
    via: IdeaSource = "page"


class IdeaPatch(BaseModel):
    maturity: IdeaMaturity | None = None
    status: IdeaStatus | None = None
    tags: list[str] | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    ticket_number: int | None = Field(default=None, ge=1)


class IdeaCreated(BaseModel):
    idea: IdeaView
    suggested_tags: list[str]
