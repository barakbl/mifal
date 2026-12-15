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
