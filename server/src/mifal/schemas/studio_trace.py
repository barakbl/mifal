"""Schemas: the summarised steps of a studio job (#663). Tool and file names only: never prompt text or tool output."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

JobStepKind = Literal["edit", "read", "command", "other"]


class JobStep(BaseModel):
    seq: int  # the combined index (main trace, then the self-check's)
    ts: str
    tool: str
    kind: JobStepKind
    #: a file's base name or a short target; None for a command (its text is not shown)
    target: str | None = None
    #: "Editing app.js", "Running a check"
    label: str
    selfcheck: bool = False


class JobTraceCounts(BaseModel):
    edits: int = 0
    reads: int = 0
    commands: int = 0
    other: int = 0


class JobTracePage(BaseModel):
    steps: list[JobStep] = Field(default_factory=list)
    next_offset: int = 0
    #: the job is finished and there is nothing more to read
    done: bool = False
    #: totals over the whole trace (not only this page)
    counts: JobTraceCounts = Field(default_factory=JobTraceCounts)
    latest: JobStep | None = None
