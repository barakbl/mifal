"""SQLite (SQLModel) models and engine."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Engine
from sqlmodel import Field, SQLModel, create_engine


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Check(SQLModel, table=True):
    __tablename__ = "checks"

    id: int | None = Field(default=None, primary_key=True)
    path: str = Field(unique=True, index=True)
    created_at: datetime = Field(default_factory=utcnow)
    missing: bool = False


class CheckRun(SQLModel, table=True):
    """Created in phase 1, unused until the runtime phase."""

    __tablename__ = "check_runs"

    id: int | None = Field(default=None, primary_key=True)
    check_id: int = Field(foreign_key="checks.id", index=True)
    status: str = ""
    result_json: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


def make_engine(db_path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return create_engine(
        f"sqlite:///{db_path}", connect_args={"check_same_thread": False}
    )


def create_tables(engine: Engine) -> None:
    SQLModel.metadata.create_all(engine)
