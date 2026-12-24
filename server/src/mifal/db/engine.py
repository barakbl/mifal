"""The tables of each database, and the engine that opens it."""

from __future__ import annotations

from types import ModuleType

from sqlalchemy import Engine, Table, event
from sqlmodel import SQLModel, create_engine

from . import (
    brain,
    challenges,
    chat,
    checks,
    dailies,
    deployments,
    env_problems,
    ideas,
    issues,
    lab,
    manager,
    merge,
    regressions,
    repos,
    runs,
    settings,
    skills,
    toggles,
    workflow_types,
)
from .settings import SettingRow


def _tables(*modules: ModuleType) -> list[Table]:
    """Every table these modules define: a new table is a new class in its feature's module, and no list to extend."""
    return [c.__table__ for m in modules for c in vars(m).values()
            if isinstance(c, type) and issubclass(c, SQLModel) and c.__module__ == m.__name__ and hasattr(c, "__table__")]


#: tables of a repo's .mifal/mifal.db
REPO_TABLES = _tables(
    brain,
    challenges,
    checks,
    dailies,
    deployments,
    env_problems,
    ideas,
    issues,
    lab,
    manager,
    merge,
    regressions,
    runs,
    settings,
)
#: tables of ~/.mifal/mifal.db (`settings` keys there: global_settings, last_repo)
HOME_TABLES = _tables(
    chat,
    repos,
    settings,
    skills,
    toggles,
    workflow_types,
)

#: how long a connection waits for another writer's lock before "database is locked" (seconds). The default of 5 s
#: was too short with several runs, the sync and the merge loop writing at once (4 Dec 2026).
#: The rule: no git, network or agent call while a session has unsaved changes. The first flushed row takes the one
#: write lock, and it is held until the commit (#1307).
BUSY_TIMEOUT_S = 30


def _on_connect(dbapi_connection, _record) -> None:
    """Every connection: write-ahead logging, so readers never block the writer and the writer never blocks readers
    (the mode is stored in the file; setting it again is cheap), and the same lock wait as `timeout`."""
    cur = dbapi_connection.cursor()
    try:
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_S * 1000}")
    finally:
        cur.close()


def make_engine(db_path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{db_path}", connect_args={"check_same_thread": False, "timeout": BUSY_TIMEOUT_S}
    )
    event.listen(engine, "connect", _on_connect)
    return engine


def ensure_columns(engine: Engine, tables: list) -> list[str]:
    """Add columns that exist in the models but not in an older DB file (SQLite `ALTER TABLE … ADD COLUMN`; new
    columns must be nullable or have a server-side-free default). Returns "table.column" names added."""
    added: list[str] = []
    with engine.begin() as conn:
        for table in tables:
            have = {row[1] for row in conn.exec_driver_sql(f'PRAGMA table_info("{table.name}")')}
            if not have:
                continue  # table is new: create_all made it complete
            for col in table.columns:
                if col.name in have:
                    continue
                ddl = col.type.compile(dialect=engine.dialect)
                default = ""
                if col.default is not None and getattr(col.default, "is_scalar", False):
                    value = col.default.arg
                    default = f" DEFAULT {int(value) if isinstance(value, bool) else repr(value)}"
                elif not col.nullable:
                    default = " DEFAULT 0" if ddl.upper() in ("BOOLEAN", "INTEGER", "FLOAT") else " DEFAULT ''"
                conn.exec_driver_sql(f'ALTER TABLE "{table.name}" ADD COLUMN "{col.name}" {ddl}{default}')
                added.append(f"{table.name}.{col.name}")
            for idx in table.indexes:  # create_all skips indexes of tables that already exist
                idx.create(conn, checkfirst=True)
    return added


def create_tables(engine: Engine) -> None:
    """Per-repo tables (the repo's .mifal/mifal.db), upgrading older files in place."""
    SQLModel.metadata.create_all(engine, tables=REPO_TABLES)
    ensure_columns(engine, REPO_TABLES)
    _drop_legacy_settings(engine)


# Settings keys of the removed merge-manager conflict runs. Nothing reads them; start-up deletes them.
_LEGACY_SETTING_KEYS = ("merge_conflict", "merge_conflict_tries")


def _drop_legacy_settings(engine: Engine) -> None:
    table = SettingRow.__table__  # type: ignore[attr-defined]
    with engine.begin() as conn:
        conn.execute(table.delete().where(table.c.key.in_(_LEGACY_SETTING_KEYS)))


def create_home_tables(engine: Engine) -> None:
    """Global tables (~/.mifal/mifal.db), upgrading older files in place."""
    SQLModel.metadata.create_all(engine, tables=HOME_TABLES)
    ensure_columns(engine, HOME_TABLES)
