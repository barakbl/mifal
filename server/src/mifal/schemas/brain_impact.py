"""The brain impact measure (docs/brain.md §12): per note, how the failure it warns about went with and without it."""

from __future__ import annotations

from pydantic import BaseModel, Field


class FixedAfter(BaseModel):
    n: int = 0  # the fix round had the note and the next try of the check passed
    m: int = 0  # fix rounds that had the note


class BrainImpactSummary(BaseModel):
    """The last 7 days."""

    steps: int = 0
    avg_brain_bytes: int = 0
    filler_share: float = 0.0
    warned: int = 0
    with_note: int = 0
    missed: int = 0


class BrainImpactBaseline(BaseModel):
    """The fix rate of failed checks that no note warns about."""

    fixed: int = 0
    total: int = 0


class BrainImpactNote(BaseModel):
    id: str
    title: str = ""
    delivered: int = 0
    relevant: int = 0
    with_note: int = 0
    missed: int = 0
    fixed_after: FixedAfter = Field(default_factory=FixedAfter)
    last_delivered: str | None = None
    #: the day the note stopped being used as filler
    filler_off_since: str | None = None
    #: only_filler | failure_with_it | missed | code_changed
    flags: list[str] = Field(default_factory=list)


class BrainImpact(BaseModel):
    summary: BrainImpactSummary = Field(default_factory=BrainImpactSummary)
    baseline: BrainImpactBaseline = Field(default_factory=BrainImpactBaseline)
    notes: list[BrainImpactNote] = Field(default_factory=list)


class BrainFillerRequest(BaseModel):
    on: bool


class BrainFillerResult(BaseModel):
    filler_off_since: str | None = None
