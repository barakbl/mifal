"""Schemas: screenshots, the review and the finish gate of a design run."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from .studio import MissingShot
from .studio_assumptions import Assumption, LeftOutDocument, RulesStatus
from .studio_pins import Pin


ShotsStatus = Literal["none", "running", "ok", "unavailable", "failed"]
ReviewStatus = Literal["running", "done", "failed"]


class Shot(BaseModel):
    screen: str  # the brief's name
    state: str = ""
    viewport: str  # "360" | "desktop"
    theme: str  # "light" | "dark"
    #: `<screen>--<state>.png` under `shots/<option>/<version>/<viewport>-<theme>/`
    file: str
    #: the demo showed that screen and state (the hash convention); false: the shot is the page as it opened
    reached: bool = True
    #: why the state was not reached: the URL used, the data-screen / data-state found, console errors
    why: str = ""


class ShotsState(BaseModel):
    """`GET .../versions/{v}/screenshots`."""

    status: ShotsStatus = "none"
    error: str = ""
    shots: list[Shot] = Field(default_factory=list)
    made_at: str = ""
    #: screens / states whose shots did not reach them (a build defect: retake, not a finding)
    unreached: list[dict[str, str]] = Field(default_factory=list)


class ReviewerRef(BaseModel):
    agent: str  # "ui" | "ux"
    job: str | None = None
    status: Literal["running", "succeeded", "failed"] = "running"
    error: str = ""


class ReviewInfo(BaseModel):
    id: str  # "r1"
    version: str
    status: ReviewStatus = "running"
    reviewers: list[ReviewerRef] = Field(default_factory=list)
    started_at: str = ""
    error: str = ""
    #: what each reviewer said about the demo as a whole ({"ui": "..."})
    summaries: dict[str, str] = Field(default_factory=dict)
    #: the shots each reviewer opened, as `<screen> · <viewport>` (a review that opened no desktop shot is run again)
    opened: dict[str, list[str]] = Field(default_factory=dict)
    #: the round's counts: new changes it added, repeats that bumped an existing one, duplicates of a rejected change that
    #: were dropped, applied changes it reopened; and the review before it
    findings: int = 0
    repeats: int = 0
    bumped: int = 0
    dropped: int = 0
    reopened: int = 0
    previous: str | None = None
    #: how the findings were merged with the list: `ai` (the merge job), `fallback` (word overlap: the job failed), ""
    merge: str = ""
    #: mifal's own notes about the demo build (an unreachable screen or state): never findings
    warnings: list[str] = Field(default_factory=list)
    #: #612: the screens this round covered (round 1: all), the earlier round when nothing changed since it, nice-to-haves
    #: dropped after round 1 and findings dropped for naming no shot
    scope: list[str] = Field(default_factory=list)
    nothing_changed: bool = False
    skipped_nice: int = 0
    no_shot: int = 0
    #: #1414: whether the review compared the demo with the product's documents: `checked`, `unread` (given, but no
    #: reviewer opened or quoted one), `no_documents`; "" for a review from before this, or one that did not end
    rules: RulesStatus = ""
    documents: list[str] = Field(default_factory=list)
    documents_unread: list[str] = Field(default_factory=list)
    documents_left_out: list[LeftOutDocument] = Field(default_factory=list)


class ShotOverrideRequest(BaseModel):
    """`PUT/DELETE .../options/{option}/shot-overrides`: the owner says a state needs no screenshot."""

    screen: str = Field(min_length=1, max_length=200)
    state: str = Field(default="", max_length=200)
    reason: str = Field(default="", max_length=200)


GateBlockerKind = Literal[
    "not_built", "unapproved", "apply", "review_running", "missing_shots", "docs_too_big", "too_many_states",
    "requirement_shots", "shots_gone", "shots_running", "job_running", "surface", "questions",
]


class GateItem(BaseModel):
    """#1501: one thing that blocks Finish, with its kind: the page maps every kind to a fix or a button."""

    kind: GateBlockerKind
    message: str


class FinishGate(BaseModel):
    """Whether the design may be finished: every screen approved or not needed, nothing approved waiting, no job running."""

    can_finish: bool = False
    review_version: str | None = None
    blockers: list[str] = Field(default_factory=list)
    #: #1501: the same blockers with their kind (same order)
    items: list[GateItem] = Field(default_factory=list)
    #: findings that need no decision and that Finish carries into the tickets
    carried: int = 0
    #: open questions of the brief with no answer (each blocks Finish until answered or set to "Coder decides")
    open_questions: int = 0
    #: states with no screenshot and no override (each is also named in a blocker)
    missing_shots: list[MissingShot] = Field(default_factory=list)
    #: the owner's overrides: "<screen> · <state>" → reason
    overrides: dict[str, str] = Field(default_factory=dict)
    #: #612: screens that are neither approved nor not needed
    unapproved: list[str] = Field(default_factory=list)
    #: #1135: the docs PR as it would be written (WebP), in bytes; None until it is worked out
    docs_bytes: int | None = None
    #: the dark screenshots are left out of the docs PR (the design is too big) and what the dialog says about it
    dark_left_out: bool = False
    docs_notice: str = ""
    #: #1414: assumptions of the designer nobody answered: listed before Finish, never a blocker
    open_assumptions: list[Assumption] = Field(default_factory=list)


class ReviewState(BaseModel):
    """`GET .../versions/{v}/review`: the newest review of that version, its findings and the gate."""

    review: ReviewInfo | None = None
    findings: list[Pin] = Field(default_factory=list)
    gate: FinishGate = Field(default_factory=FinishGate)
    shots: ShotsState = Field(default_factory=ShotsState)
    #: the design's setting: a review starts by itself after each Apply
    auto: bool = True


_ACTIONS = {"accept": "approve", "dismiss": "reject", "defer": "carry"}


class DecisionRequest(BaseModel):
    #: the old names (accept / dismiss / defer) are still read
    action: Literal["approve", "reject", "carry", "reopen"]
    #: reject: one line, written into the brief as "Decided: ..."; carry: optional note
    reason: str = Field("", max_length=200)

    @field_validator("action", mode="before")
    @classmethod
    def _old_names(cls, v: Any) -> Any:
        return _ACTIONS.get(v, v)


class BulkDecisionRequest(BaseModel):
    action: Literal["approve", "reject", "carry", "reopen"]
    pin_ids: list[str] = Field(min_length=1, max_length=100)
    reason: str = Field("", max_length=200)

    @field_validator("action", mode="before")
    @classmethod
    def _old_names(cls, v: Any) -> Any:
        return _ACTIONS.get(v, v)


class BulkDecisionResult(BaseModel):
    decided: list[Pin] = Field(default_factory=list)
    #: `{"id": "p3", "error": "..."}` for each finding that could not be decided
    skipped: list[dict[str, str]] = Field(default_factory=list)
