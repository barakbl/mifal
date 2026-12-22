"""The home database: workflow types."""

from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from .clock import utcnow


class WorkflowTypeRow(SQLModel, table=True):
    """Phase 4: a user-defined workflow type (built-ins `dev`/`input` are rows too, seeded, `builtin=True`)."""

    __tablename__ = "workflow_types"

    id: str = Field(primary_key=True)
    name: str
    icon: str
    color: str
    builtin: bool = False
    created_at: datetime = Field(default_factory=utcnow)
