"""Schemas: the umbrella run, the flight inspector (docs/workflows.md, "Umbrellas")."""

from __future__ import annotations

from typing import Any, Literal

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


class InspectorActionOut(BaseModel):
    """A pause or a re-plan the inspector suggests for a sibling (the owner approves): only when the sibling would build
    on something that is no longer true. Its evidence is checked like a note's."""

    kind: Literal["pause", "replan", "run_as_one"]
    #: the sibling ticket; for `run_as_one` the umbrella itself (0 = the umbrella)
    sibling: int = 0
    source: int | None = None
    #: the cause (one per sibling and kind: a dismissed cause is not suggested again)
    cause: str = Field(min_length=1, max_length=200)
    #: why a note is not enough: which ticket changed what, and why the sibling's plan no longer holds
    reason: str = Field(min_length=1, max_length=1200)
    #: for `replan`: what the Planner should read
    note: str = Field(default="", max_length=1500)
    evidence: InspectorEvidence = Field(default_factory=InspectorEvidence)


class InspectorNotActed(BaseModel):
    what: str = Field(max_length=300)
    why: str = Field(default="", max_length=600)


class ContractDecision(BaseModel):
    """#1527: the answer to one request of a Coder to change a promise of the contract."""

    request: str
    accept: bool
    why: str = Field(default="", max_length=1200)


class InspectorOutput(BaseModel):
    """The structured answer of one inspector call."""

    analysis: str = Field(default="", max_length=3000)
    journal: str = Field(default="", max_length=3000)
    #: the whole new map (the first call writes it, a wake-up only when something changed)
    map_md: str = ""
    notes: list[InspectorNoteOut] = Field(default_factory=list, max_length=10)
    #: pause or re-plan suggestions (rare: a note is the gentle way)
    actions: list[InspectorActionOut] = Field(default_factory=list, max_length=5)
    not_acted: list[InspectorNotActed] = Field(default_factory=list, max_length=20)
    #: #1527: answers to the contract change requests of the prompt (a request left out is refused)
    contract_decisions: list[ContractDecision] = Field(default_factory=list, max_length=20)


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


class CardSuggestion(BaseModel):
    """What a sub-ticket's board card shows while the inspector's pause or re-plan waits for the owner: "Inspector
    suggests pause" / "Inspector suggests re-plan", linking to the umbrella run."""

    kind: Literal["pause", "replan", "run_as_one"]
    umbrella: int
    key: str
    #: the app path of the umbrella run page
    link: str = ""


class InspectorSuggestion(BaseModel):
    """A pause or re-plan the inspector suggested, with where the owner's choice stands (the run page's waiting card)."""

    key: str
    kind: Literal["pause", "replan", "run_as_one"]
    sibling: int
    source: int | None = None
    cause: str = ""
    reason: str = ""
    evidence: list[str] = Field(default_factory=list)
    #: waiting (Approve / Dismiss), approved (with its result), dismissed
    state: Literal["waiting", "approved", "dismissed"] = "waiting"
    at: str = ""
    result: str = ""
    #: the manager event of the approval, for Undo
    event_id: int | None = None
    undone: bool = False
    #: run as one: the repo's CI would not run on PRs into the integration branch (#954)
    ci_warning: str | None = None


class InspectorView(BaseModel):
    """`GET /api/r/{repo}/umbrella/{n}/inspector`: what the run page shows."""

    run: int | None = None
    parked: bool = False
    pending_events: int = 0
    map_md: str = ""
    journal_md: str = ""
    notes: list[InspectorNote] = Field(default_factory=list)
    suggestions: list[InspectorSuggestion] = Field(default_factory=list)
    #: run as one: "separate" or "integrated", the phase of an integrated umbrella and its branch
    mode: str = "separate"
    phase: str | None = None
    branch: str | None = None
    skipped: list[InspectorSkipped] = Field(default_factory=list)
    #: the manager action events (`note_sibling`) with their Undo state
    actions: list[dict[str, Any]] = Field(default_factory=list)
