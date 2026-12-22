"""The home database: feature toggles and their history."""

from __future__ import annotations

from sqlmodel import Field, SQLModel


class ToggleRow(SQLModel, table=True):
    __tablename__ = "mifal_toggles"

    name: str = Field(primary_key=True)
    description: str = ""
    state: str = "off"
    ticket: int | None = None
    pr: int | None = None
    created_at: str = ""
    changed_at: str = ""
    changed_by: str = ""


class ToggleHistoryRow(SQLModel, table=True):
    __tablename__ = "mifal_toggle_history"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True)
    at: str = ""
    by: str = ""
    from_state: str | None = None
    to_state: str = "off"
    description: str = ""
