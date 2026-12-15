"""Schemas: the verdict table of the Spec review (docs/workflows.md, "Spec review")."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

SpecVerdict = Literal["met", "partial", "missing", "cant_verify"]


class SpecRow(BaseModel):
    """One requirement (or acceptance criterion) of the ticket and whether the result meets it."""

    requirement: str = Field(min_length=1, max_length=400)
    verdict: SpecVerdict
    #: `path:line`, a test name or a screenshot path
    evidence: list[str] = Field(default_factory=list)
    #: one line of why
    why: str = ""
    #: #953: the plan declares this requirement a stub: the issue it waits for (`#950`), or "" when it names none.
    #: None = not a stub. A stub row is never `missing` or `partial` and never blocks.
    stub: str | None = None
