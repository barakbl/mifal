"""The daily stand-up."""

from __future__ import annotations

from sqlmodel import Field, SQLModel


class DailyRow(SQLModel, table=True):
    """One daily stand-up of a repo (docs/daily.md): its state, summary and action items."""

    __tablename__ = "dailies"

    id: int | None = Field(default=None, primary_key=True)
    started_at: str = ""
    ended_at: str | None = None
    #: starting | running | summarizing | summary_failed | done | interrupted
    status: str = "starting"
    ended_by: str | None = None
    started_by: str = ""
    summary: str = ""
    error: str | None = None
    participants_json: str = "[]"
    items_json: str = "[]"
    #: users who joined: [{user_id, name}]
    users_json: str = "[]"
    cost_usd: float = 0.0
    #: the window of the "Since last daily" recap, and the recap itself (JSON). Added with `ensure_columns`
    since: str | None = None
    until: str | None = None
    window_capped: bool = False
    recap_json: str | None = None


class DailyEntryRow(SQLModel, table=True):
    """One line of a daily's transcript. `id` is the cursor of the event stream."""

    __tablename__ = "daily_entries"

    id: int | None = Field(default=None, primary_key=True)
    daily_id: int = Field(index=True)
    at: str = ""
    #: scrum_master | agent_report | agent_failed | user | system
    kind: str = "system"
    speaker: str = ""
    agent: str | None = None
    ticket: int | None = None
    in_progress: bool = False
    text: str = ""
    data_json: str = "{}"
