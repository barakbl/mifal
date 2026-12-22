"""The home database: skills, their versions, rules and use."""

from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from .clock import utcnow


class SkillRow(SQLModel, table=True):
    """A skill of the global library (docs/skills.md). `source` is JSON text, `does`/`risks`/`allowed_tools` JSON lists."""

    __tablename__ = "skills"

    id: str = Field(primary_key=True)  # SKILL_ID_PATTERN slug, also the folder name under ~/.mifal/skills/
    name: str
    source_kind: str  # github | local | builtin
    source: str = "{}"
    label: str
    icon: str = "sparkles"
    purpose: str = ""
    when_to_use: str = ""
    does: str = "[]"
    risks: str = "[]"
    model: str | None = None
    effort: str | None = None
    budget_usd: float = 0.5
    allowed_tools: str = "[]"
    priority: int = 0
    current_version: int = 0
    builtin: bool = False
    #: the enable review (docs/skills.md): when and for which version the person approved `allowed_tools`
    approved_at: datetime | None = None
    approved_version: int | None = None
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class SkillVersionRow(SQLModel, table=True):
    """One pinned snapshot of a skill: `~/.mifal/skills/<skill_id>/<version>/`."""

    __tablename__ = "skill_versions"

    id: int | None = Field(default=None, primary_key=True)
    skill_id: str = Field(index=True)
    version: int
    pin: str  # the source commit sha (github) or the content hash (local)
    path: str  # the snapshot folder
    imported_at: datetime = Field(default_factory=utcnow)


class SkillRuleRow(SQLModel, table=True):
    """Where a skill is on or off. No row = inherit. A null repo / chat type is stored as "" so the key is unique."""

    __tablename__ = "skill_rules"

    skill_id: str = Field(primary_key=True)
    scope: str = Field(primary_key=True)  # global | repo | chat
    repo: str = Field(default="", primary_key=True)
    chat_type: str = Field(default="", primary_key=True)  # run | ticket | workflow | telegram
    state: str  # on | off
    updated_at: datetime = Field(default_factory=utcnow)


class SkillUsageRow(SQLModel, table=True):
    """One skill turn in a chat (docs/skills.md): what ran, where, and what it cost."""

    __tablename__ = "skill_usage"

    id: int | None = Field(default=None, primary_key=True)
    skill_id: str = Field(index=True)
    version: int = 0
    repo: str = ""
    chat_type: str = ""  # run | ticket | workflow | telegram
    cost_usd: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    cache_read: int = 0
    cache_write: int = 0
    status: str = "ok"
    created_at: datetime = Field(default_factory=utcnow)
