"""The global mifal home (`~/.mifal`, or `$MIFAL_HOME`): repo registry + global settings (docs/multirepo.md §2)."""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine

from .db import create_home_tables, make_engine
from .schemas import GlobalSettings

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
            _engines[root] = engine
        return engine


def dispose_home_engines() -> None:
    """Tests: drop cached engines (tmp homes are deleted between tests)."""
    with _engines_lock:
        for engine in _engines.values():
            engine.dispose()
        _engines.clear()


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


def get_last_repo(home: Home | Path) -> str | None:
    from .settings import get_setting

    value = get_setting(home_engine(home), LAST_REPO_KEY)
    return value if isinstance(value, str) else None


def set_last_repo(home: Home | Path, repo_id: str | None) -> None:
    from .settings import set_setting

    set_setting(home_engine(home), LAST_REPO_KEY, repo_id)
