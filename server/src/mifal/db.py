"""SQLite (SQLModel) models and engine."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Engine, UniqueConstraint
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
    """One execution of a check script (written by the runtime's check runner)."""

    __tablename__ = "check_runs"

    id: int | None = Field(default=None, primary_key=True)
    check_id: int = Field(foreign_key="checks.id", index=True)
    status: str = ""
    result_json: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


# ---- phase 2: index/cache tables. Files under .mifal/runtime/ are the source of truth for runs;
# these rows are rebuilt from them (runindex.reindex) and exist so the board is one cheap query.


class IssueRow(SQLModel, table=True):
    """Cache of open GitHub issues (and closed ones that have runs)."""

    __tablename__ = "issues"

    number: int = Field(primary_key=True)
    title: str = ""
    body: str = ""
    state: str = "open"  # open | closed
    url: str = ""
    author: str | None = None
    labels_json: str = "[]"
    assignees_json: str = "[]"
    comments_count: int = 0
    created_at: str = ""
    updated_at: str = ""
    synced_at: datetime = Field(default_factory=utcnow)
    #: Ready-column order (lower first); None = by ready_since
    queue_pos: float | None = None
    #: first time mifal saw the trigger label on this issue
    ready_since: datetime | None = None


class RunRow(SQLModel, table=True):
    """Index of run.json files."""

    __tablename__ = "runs"
    __table_args__ = (UniqueConstraint("ticket", "seq"),)

    id: int | None = Field(default=None, primary_key=True)
    ticket: str = Field(index=True)
    seq: int
    kind: str  # issue | feedback | explore
    status: str = Field(index=True)
    issue_number: int | None = Field(default=None, index=True)
    factory_name: str | None = None
    created_at: str = ""
    started_at: str | None = None
    finished_at: str | None = None
    duration_ms: int | None = None
    cost_usd: float = 0.0
    error_reason: str | None = None
    pr_number: int | None = None
    pr_url: str | None = None
    branch: str | None = None
    current_json: str = "[]"  # node ids running now
    updated_at: datetime = Field(default_factory=utcnow)


class SettingRow(SQLModel, table=True):
    """Small key/value store: active_factory, runtime_paused, last_sync_at, …"""

    __tablename__ = "settings"

    key: str = Field(primary_key=True)
    value_json: str = "null"


class HandledReview(SQLModel, table=True):
    """PR reviews that already produced (or were deliberately skipped for) a feedback run."""

    __tablename__ = "pr_reviews"

    review_id: int = Field(primary_key=True)
    pr_number: int
    issue_number: int
    run_ticket: str | None = None
    run_seq: int | None = None
    handled_at: datetime = Field(default_factory=utcnow)


# ---- phase 3: the global database (~/.mifal/mifal.db, docs/multirepo.md §2) ------------------


class RepoRow(SQLModel, table=True):
    """A registered repo. The GitHub slug is unique case-insensitively (enforced by the hub, not the schema)."""

    __tablename__ = "repos"

    id: str = Field(primary_key=True)  # REPO_ID_PATTERN slug, used in URLs
    name: str
    path: str = Field(unique=True, index=True)  # absolute, resolved
    github: str | None = None  # owner/repo
    position: int = 0
    added_at: datetime = Field(default_factory=utcnow)


#: tables of a repo's .mifal/mifal.db
REPO_TABLES = [
    Check.__table__, CheckRun.__table__, IssueRow.__table__, RunRow.__table__, SettingRow.__table__,
    HandledReview.__table__,
]
#: tables of ~/.mifal/mifal.db (`settings` keys there: global_settings, last_repo)
HOME_TABLES = [RepoRow.__table__, SettingRow.__table__]


def make_engine(db_path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return create_engine(
        f"sqlite:///{db_path}", connect_args={"check_same_thread": False}
    )


def create_tables(engine: Engine) -> None:
    """Per-repo tables (the repo's .mifal/mifal.db)."""
    SQLModel.metadata.create_all(engine, tables=REPO_TABLES)


def create_home_tables(engine: Engine) -> None:
    """Global tables (~/.mifal/mifal.db)."""
    SQLModel.metadata.create_all(engine, tables=HOME_TABLES)
