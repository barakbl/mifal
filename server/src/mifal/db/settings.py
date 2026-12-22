"""Settings, by key, of a repo or of the home database (keys there: global_settings, last_repo)."""

from __future__ import annotations

from sqlmodel import Field, SQLModel


class SettingRow(SQLModel, table=True):
    """Small key/value store: runtime_paused, last_sync_at, …"""

    __tablename__ = "settings"

    key: str = Field(primary_key=True)
    value_json: str = "null"
