"""The board manager: problems and events."""

from __future__ import annotations

from sqlmodel import Field, SQLModel


class ManagerProblemRow(SQLModel, table=True):
    """A problem the board manager found (docs/manager.md); one row per cause key."""

    __tablename__ = "manager_problems"

    key: str = Field(primary_key=True)
    kind: str
    ticket: int | None = Field(default=None, index=True)
    first_seen: str = ""
    last_seen: str = ""
    state: str = "open"  # open | handling | waiting_owner | resolved | ignored
    auto_actions: int = 0
    last_decision_id: int | None = None
    summary: str = ""
    link: str = ""
    detail_json: str = "{}"


class ManagerEventRow(SQLModel, table=True):
    """The board manager's activity log: detections, decisions, actions, owner choices, undos."""

    __tablename__ = "manager_events"

    id: int | None = Field(default=None, primary_key=True)
    at: str = ""
    kind: str  # detected | decision | action | owner_choice | undo | resolved | error
    problem_key: str | None = Field(default=None, index=True)
    ticket: int | None = None
    text: str = ""
    link: str = ""
    data_json: str = "{}"
