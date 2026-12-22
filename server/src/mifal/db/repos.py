"""The home database (~/.mifal/mifal.db, docs/multirepo.md §2): the registered repos."""

from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from .clock import utcnow


class RepoRow(SQLModel, table=True):
    """A registered repo. The GitHub slug is unique case-insensitively (enforced by the hub, not the schema)."""

    __tablename__ = "repos"

    id: str = Field(primary_key=True)  # REPO_ID_PATTERN slug, used in URLs
    name: str
    path: str = Field(unique=True, index=True)  # absolute, resolved
    github: str | None = None  # owner/repo
    position: int = 0
    added_at: datetime = Field(default_factory=utcnow)
