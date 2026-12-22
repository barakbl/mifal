"""Schemas: the repo's design profile card (docs/design-studio.md, "Design profile and fake data")."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ProfileScreenshot(BaseModel):
    """An image of the real app the person uploaded for the design profile."""

    id: str
    name: str = ""
    bytes: int = 0


class DesignProfileState(BaseModel):
    """`GET /design/profile`: the repo's design profile as the settings card shows it."""

    exists: bool
    #: `missing` | `ok` | `neutral`
    status: str = "missing"
    made_at: str | None = None
    #: the styling files (or the screenshots) changed since the profile was made: offer a refresh
    stale: bool = False
    changed_files: list[str] = Field(default_factory=list)
    note: str = ""
    summary: str = ""
    css_bytes: int = 0
    screenshots: list[ProfileScreenshot] = Field(default_factory=list)
    running: bool = False
    error: str | None = None
    #: false: the repo has no styling mifal recognises (the profile is neutral)
    recognisable: bool = True
    cost_usd: float = 0.0
