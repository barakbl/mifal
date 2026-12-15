"""The brain map (docs/brain.md, Map): one repo's notes, their links and the saved box positions."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .brain import BrainNote

_COORD_MAX = 1_000_000.0
_POSITIONS_MAX = 2000


class BrainMapNote(BrainNote):
    """A note as a box: the note plus the cluster it sits in (its type folder)."""

    #: hub | how-to-run | gotcha | convention | decision | topic | note
    cluster: str = "note"
    is_hub: bool = False
    is_topic: bool = False
    #: what needs attention: stale | pending | broken | never | new (docs/brain.md, Map health); empty when healthy
    health: list[str] = Field(default_factory=list)
    #: the code files the note's evidence cites (a line number stripped): notes sharing one are "same code paths"
    paths: list[str] = Field(default_factory=list)
    #: the note has a change waiting in the pending diff
    pending: bool = False


class BrainMapLink(BaseModel):
    src: str  # the linking note
    dst: str  # the target note id, or `?target` when the link is broken or ambiguous
    broken: bool = False


class BrainMapTogether(BaseModel):
    """Two notes opened in the same step, `weight` times (the number of steps)."""

    a: str
    b: str
    weight: int = 1


class BrainMapPosition(BaseModel):
    x: float = Field(allow_inf_nan=False, ge=-_COORD_MAX, le=_COORD_MAX)
    y: float = Field(allow_inf_nan=False, ge=-_COORD_MAX, le=_COORD_MAX)


class BrainMap(BaseModel):
    repo: str
    #: `repo` (one repo and the topics it links to) or `whole` (every repo, no saved positions)
    scope: Literal["repo", "whole"] = "repo"
    notes: list[BrainMapNote] = Field(default_factory=list)
    links: list[BrainMapLink] = Field(default_factory=list)
    positions: dict[str, BrainMapPosition] = Field(default_factory=dict)
    together: list[BrainMapTogether] = Field(default_factory=list)


class BrainMapPositionsRequest(BaseModel):
    """Note id → position to save, or null to forget it (reset the layout)."""

    positions: dict[str, BrainMapPosition | None] = Field(max_length=_POSITIONS_MAX)


class BrainNoteUse(BaseModel):
    """One agent step that was shown, inlined, opened or cited the note."""

    ticket: str = ""
    run: str = ""
    step: str = ""
    role: str = ""
    how: str = "opened"  # shown | inlined | opened | cited
    at: str | None = None


class BrainNoteVersion(BaseModel):
    commit: str
    date: str = ""
    msg: str = ""
    diff: str = ""


class BrainNoteRecheck(BaseModel):
    date: str = ""
    result: str = ""  # confirmed | rewrite | retire
    reason: str = ""  # paths | evidence | command | no-evidence | manual
    commit: str | None = None


class BrainNoteRelated(BaseModel):
    id: str
    title: str = ""
    weight: int = 1
    label: str = ""


class BrainNoteDetail(BaseModel):
    """Everything the map's side panel shows for one note (docs/brain.md, Map side panel)."""

    note: BrainMapNote
    body_md: str = ""
    why: str = ""
    solves: str = ""
    trigger: str = ""
    evidence: list[str] = Field(default_factory=list)
    runs: int = 0
    paths: list[str] = Field(default_factory=list)
    pending: str | None = None  # added | modified | deleted
    uses: list[BrainNoteUse] = Field(default_factory=list)
    history: list[BrainNoteVersion] = Field(default_factory=list)
    log: list[str] = Field(default_factory=list)
    rechecks: list[BrainNoteRecheck] = Field(default_factory=list)
    links_out: list[BrainMapLink] = Field(default_factory=list)
    links_in: list[BrainMapLink] = Field(default_factory=list)
    broken: list[str] = Field(default_factory=list)
    together: list[BrainNoteRelated] = Field(default_factory=list)
    same_source: list[BrainNoteRelated] = Field(default_factory=list)
    same_paths: list[BrainNoteRelated] = Field(default_factory=list)
