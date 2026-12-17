"""The global mifal home (`~/.mifal`, or `$MIFAL_HOME`): repo registry + global settings (docs/multirepo.md §2)."""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine
from sqlmodel import Session, select

from .db import WorkflowTypeRow, create_home_tables, make_engine
from .schemas import (
    BUILTIN_TYPES,
    TYPE_ID_PATTERN,
    CreateWorkflowTypeRequest,
    GlobalSettings,
    UpdateWorkflowTypeRequest,
    WorkflowType,
)
from .templates import template_count

HOME_ENV = "MIFAL_HOME"
GLOBAL_SETTINGS_KEY = "global_settings"
LAST_REPO_KEY = "last_repo"


def home_dir(explicit: str | os.PathLike[str] | None = None) -> Path:
    """`explicit`, else `$MIFAL_HOME`, else `~/.mifal` (expanded and resolved; not created)."""
    raw = explicit if explicit is not None else os.environ.get(HOME_ENV) or "~/.mifal"
    return Path(raw).expanduser().resolve()


@dataclass(frozen=True)
class Home:
    root: Path

    @property
    def db_path(self) -> Path:
        return self.root / "mifal.db"


def open_home(explicit: str | os.PathLike[str] | None = None) -> Home:
    """Resolve the home, create the directory and the global tables."""
    home = Home(home_dir(explicit))
    home.root.mkdir(parents=True, exist_ok=True)
    home_engine(home)
    return home


_engines: dict[Path, Engine] = {}
_engines_lock = threading.Lock()


def home_engine(home: Home | Path) -> Engine:
    """One cached engine per home DB (settings are read on every scheduler tick)."""
    root = home.root if isinstance(home, Home) else home
    with _engines_lock:
        engine = _engines.get(root)
        if engine is None:
            engine = make_engine(Home(root).db_path)
            create_home_tables(engine)
            _seed_builtin_types(engine)
            from .skills import seed_builtin_skills  # skills imports this module

            seed_builtin_skills(engine)
            from . import features  # features imports this module

            features.startup(engine)
            _engines[root] = engine
        return engine


def dispose_home_engines() -> None:
    """Tests: drop cached engines (tmp homes are deleted between tests)."""
    with _engines_lock:
        for engine in _engines.values():
            engine.dispose()
        _engines.clear()
    from . import features

    features.clear_cache()


def load_global_settings(home: Home | Path | None) -> GlobalSettings:
    """Saved global settings, or defaults (no home, nothing saved, or invalid JSON)."""
    if home is None:
        return GlobalSettings()
    from .settings import get_setting  # settings imports this module

    raw = get_setting(home_engine(home), GLOBAL_SETTINGS_KEY)
    if not isinstance(raw, dict):
        return GlobalSettings()
    try:
        return GlobalSettings.model_validate(raw)
    except ValueError:
        return GlobalSettings()


def global_settings_saved(home: Home | Path) -> bool:
    from .settings import get_setting

    return get_setting(home_engine(home), GLOBAL_SETTINGS_KEY) is not None


def save_global_settings(home: Home | Path, settings: GlobalSettings) -> GlobalSettings:
    from .settings import set_setting

    set_setting(home_engine(home), GLOBAL_SETTINGS_KEY, settings.model_dump(mode="json"))
    return load_global_settings(home)


def remember_add_repo(home: Home | Path, owner: str, visibility: str, parent: str) -> GlobalSettings:
    """Store what the "Add repo" dialog offers next time: GitHub owner, visibility and parent folder."""
    current = load_global_settings(home)
    updated = current.model_copy(
        update={"add_repo_owner": owner, "add_repo_visibility": visibility, "add_repo_parent": parent}
    )
    return save_global_settings(home, GlobalSettings.model_validate(updated.model_dump()))


def get_last_repo(home: Home | Path) -> str | None:
    from .settings import get_setting

    value = get_setting(home_engine(home), LAST_REPO_KEY)
    return value if isinstance(value, str) else None


def set_last_repo(home: Home | Path, repo_id: str | None) -> None:
    from .settings import set_setting

    set_setting(home_engine(home), LAST_REPO_KEY, repo_id)


# ---- workflow types (docs/workflows.md §3) -------------------------------------------------------


class TypeNotFound(LookupError):
    def __init__(self, type_id: str) -> None:
        super().__init__(f"workflow type {type_id!r} not found")
        self.type_id = type_id


class TypeExists(FileExistsError):
    def __init__(self, type_id: str) -> None:
        super().__init__(f"workflow type {type_id!r} already exists")
        self.type_id = type_id


class TypeBuiltin(PermissionError):
    """Built-in types cannot be deleted."""

    def __init__(self, type_id: str) -> None:
        super().__init__(f"workflow type {type_id!r} is built in and cannot be deleted")
        self.type_id = type_id


def _seed_builtin_types(engine: Engine) -> None:
    """Insert the built-ins that are missing (never overwrites an edited name/icon/color)."""
    with Session(engine) as s:
        have = {r.id for r in s.exec(select(WorkflowTypeRow)).all()}
        added = False
        for t in BUILTIN_TYPES:
            if t.id not in have:
                s.add(WorkflowTypeRow(id=t.id, name=t.name, icon=t.icon, color=t.color, builtin=True))
                added = True
        if added:
            s.commit()


def _to_type(row: WorkflowTypeRow) -> WorkflowType:
    return WorkflowType(
        id=row.id, name=row.name, icon=row.icon, color=row.color,  # type: ignore[arg-type]
        builtin=row.builtin, has_template=template_count(row.id) > 0, template_count=template_count(row.id),
    )


def list_types(home: Home | Path) -> list[WorkflowType]:
    """Built-ins first (in `BUILTIN_TYPES` order), then custom types by creation time."""
    with Session(home_engine(home)) as s:
        rows = list(s.exec(select(WorkflowTypeRow)).all())
    order = {t.id: i for i, t in enumerate(BUILTIN_TYPES)}
    rows.sort(key=lambda r: (order.get(r.id, len(order)), r.created_at, r.id))
    return [_to_type(r) for r in rows]


def get_type(home: Home | Path, type_id: str) -> WorkflowType:
    with Session(home_engine(home)) as s:
        row = s.get(WorkflowTypeRow, type_id)
        if row is None:
            raise TypeNotFound(type_id)
        return _to_type(row)


def slug_type_id(name: str) -> str:
    import re

    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-") or "type"


def create_type(home: Home | Path, req: CreateWorkflowTypeRequest) -> WorkflowType:
    import re

    type_id = req.id or slug_type_id(req.name)
    if not re.match(TYPE_ID_PATTERN, type_id):
        raise ValueError(f"'{type_id}' is not a valid type id")
    with Session(home_engine(home)) as s:
        if s.get(WorkflowTypeRow, type_id) is not None:
            raise TypeExists(type_id)
        row = WorkflowTypeRow(id=type_id, name=req.name, icon=req.icon, color=req.color, builtin=False)
        s.add(row)
        s.commit()
        s.refresh(row)
        return _to_type(row)


def update_type(home: Home | Path, type_id: str, req: UpdateWorkflowTypeRequest) -> WorkflowType:
    with Session(home_engine(home)) as s:
        row = s.get(WorkflowTypeRow, type_id)
        if row is None:
            raise TypeNotFound(type_id)
        if req.name is not None:
            row.name = req.name
        if req.icon is not None:
            row.icon = req.icon
        if req.color is not None:
            row.color = req.color
        s.add(row)
        s.commit()
        s.refresh(row)
        return _to_type(row)


def delete_type(home: Home | Path, type_id: str) -> None:
    """TypeNotFound / TypeBuiltin. The caller checks `hub.type_usage` first (409 type_in_use)."""
    with Session(home_engine(home)) as s:
        row = s.get(WorkflowTypeRow, type_id)
        if row is None:
            raise TypeNotFound(type_id)
        if row.builtin:
            raise TypeBuiltin(type_id)
        s.delete(row)
        s.commit()
