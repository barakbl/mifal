"""The home database: chat sessions."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

from .clock import utcnow


class ChatSessionRow(SQLModel, table=True):
    """A Telegram skill session (docs/skills.md, "Telegram"): one per user, expires after 24 hours idle."""

    __tablename__ = "chat_sessions"
    __table_args__ = (UniqueConstraint("service", "user_id"),)

    id: int | None = Field(default=None, primary_key=True)
    service: str = ""
    user_id: str = ""
    skill_id: str = ""
    skill_version: int = 0
    repo: str = ""
    issue: int | None = None
    run_seq: int | None = None
    messages: str = "[]"  # JSON: the last 30 {role, content}, redacted
    questions: str = "[]"  # JSON: the question cards of the last reply
    draft: str = ""  # JSON: the pending ticket draft {title, body}
    created_at: datetime = Field(default_factory=utcnow)
    last_active_at: datetime = Field(default_factory=utcnow)
