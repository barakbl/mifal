"""Runtime settings (`runtime:` in .mifal/config.yaml) and the SQLite key/value store."""

from __future__ import annotations

import json
import os
from typing import Any

import yaml
from sqlalchemy import Engine
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlmodel import Session

from .config import Project, load_project
from .db import SettingRow
from .schemas import RuntimeSettings
from .util import atomic_write

# keys of the `settings` table
ACTIVE_FACTORY = "active_factory"
RUNTIME_PAUSED = "runtime_paused"
LAST_SYNC_AT = "last_sync_at"

POLL_ENV = "MIFAL_POLL_INTERVAL_S"


def poll_interval_override() -> int | None:
    """`MIFAL_POLL_INTERVAL_S` (tests and e2e use 1), or None when unset."""
    env = os.environ.get(POLL_ENV)
    return max(1, int(env)) if env and env.isdigit() else None


def load_settings(project: Project, *, apply_env: bool = True) -> RuntimeSettings:
    """Read `runtime:` from config.yaml (fresh from disk). The engine applies env overrides; the settings API does
    not (`apply_env=False`), so what it returns can always be saved back."""
    raw = load_project(project.root).config.get("runtime") or {}
    try:
        s = RuntimeSettings.model_validate(raw if isinstance(raw, dict) else {})
    except Exception:  # invalid config: fall back to defaults rather than crash the runtime
        s = RuntimeSettings()
    override = poll_interval_override() if apply_env else None
    if override is not None:
        s = s.model_copy(update={"poll_interval_s": override})
    return s


def save_settings(project: Project, settings: RuntimeSettings) -> RuntimeSettings:
    """Write `runtime:` into config.yaml, preserving every other key."""
    path = project.config_path
    data: dict[str, Any] = {}
    if path.is_file():
        loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            data = loaded
    data["runtime"] = settings.model_dump(mode="json")
    atomic_write(path, yaml.safe_dump(data, sort_keys=False, allow_unicode=True))
    return load_settings(project, apply_env=False)


def get_setting(engine: Engine, key: str, default: Any = None) -> Any:
    with Session(engine) as s:
        row = s.get(SettingRow, key)
        if row is None:
            return default
        try:
            return json.loads(row.value_json)
        except ValueError:
            return default


def set_setting(engine: Engine, key: str, value: Any) -> None:
    """Upsert (concurrent first writes of the same key must not collide on the primary key)."""
    stmt = sqlite_insert(SettingRow).values(key=key, value_json=json.dumps(value))
    stmt = stmt.on_conflict_do_update(index_elements=["key"], set_={"value_json": stmt.excluded.value_json})
    with Session(engine) as s:
        s.exec(stmt)  # type: ignore[call-overload]
        s.commit()
