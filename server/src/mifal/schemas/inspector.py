"""Schemas: the umbrella run, the flight inspector (docs/workflows.md, "Umbrellas")."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class InspectorEvidence(BaseModel):
    """What a note rests on: the sibling's planned files it touches, a contract or decision it names, or a line of its plan."""

    files: list[str] = Field(default_factory=list)
    contract: str = ""
    plan_ref: str = ""


class InspectorNoteOut(BaseModel):
    """One note the inspector proposes (the agent's output)."""

    sibling: int
    cause: str = Field(min_length=1, max_length=200)
    source: int | None = None
    what_changed: str = Field(default="", max_length=1200)
    how_it_affects: str = Field(default="", max_length=1200)
    what_to_do: str = Field(default="", max_length=1200)
    evidence: InspectorEvidence = Field(default_factory=InspectorEvidence)


class InspectorNotActed(BaseModel):
    what: str = Field(max_length=300)
    why: str = Field(default="", max_length=600)


class InspectorOutput(BaseModel):
    """The structured answer of one inspector call."""

    analysis: str = Field(default="", max_length=3000)
    journal: str = Field(default="", max_length=3000)
    #: the whole new map (the first call writes it, a wake-up only when something changed)
    map_md: str = ""
    notes: list[InspectorNoteOut] = Field(default_factory=list, max_length=10)
    not_acted: list[InspectorNotActed] = Field(default_factory=list, max_length=20)


class InspectorNote(BaseModel):
    """A stored note (`inspector/notes.jsonl` of the umbrella run)."""

    id: str
    at: str
    sibling: int
    source: int | None = None
    cause: str
    text: str
    why: str = ""
    evidence: InspectorEvidence = Field(default_factory=InspectorEvidence)
    #: delivery: comment id on the sibling issue, how it reached the sibling's run
    comment_id: int | None = None
    delivered: str = ""
    #: `suggest` level: shown on the run page, not delivered yet
    state: str = "delivered"  # delivered | pending | hidden
    event_id: int | None = None


class InspectorSkipped(BaseModel):
    at: str
    what: str
    why: str


class InspectorView(BaseModel):
    """`GET /api/r/{repo}/umbrella/{n}/inspector`: what the run page shows."""

    run: int | None = None
    parked: bool = False
    pending_events: int = 0
    map_md: str = ""
    journal_md: str = ""
    notes: list[InspectorNote] = Field(default_factory=list)
    skipped: list[InspectorSkipped] = Field(default_factory=list)
    #: the manager action events (`note_sibling`) with their Undo state
    actions: list[dict[str, Any]] = Field(default_factory=list)
