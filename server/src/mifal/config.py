"""Project resolution and `.mifal/config.yaml` handling."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
DEFAULT_DB_PATH = ".mifal/mifal.db"


def default_config() -> dict[str, Any]:
    return {
        "db_path": DEFAULT_DB_PATH,
        "server": {"host": DEFAULT_HOST, "port": DEFAULT_PORT},
    }


@dataclass(frozen=True)
class Project:
    """A directory containing `.mifal/`."""

    root: Path
    config: dict[str, Any]
    #: phase 3: the global mifal home (~/.mifal) this repo is registered in; global settings are read from its DB.
    #: None (unit tests, ad-hoc tools) = built-in GlobalSettings defaults.
    home: Path | None = None

    @property
    def mifal_dir(self) -> Path:
        return self.root / ".mifal"

    @property
    def config_path(self) -> Path:
        return self.mifal_dir / "config.yaml"

    @property
    def agents_dir(self) -> Path:
        return self.mifal_dir / "agents"

    @property
    def checks_dir(self) -> Path:
        return self.mifal_dir / "checks"

    @property
    def factories_dir(self) -> Path:
        return self.mifal_dir / "factories"

    # PHASE 3: core_web_dir, host and port are removed (no per-repo install; host/port are GlobalSettings).
    @property
    def core_web_dir(self) -> Path:
        return self.mifal_dir / ".core" / "web"

    @property
    def db_path(self) -> Path:
        p = Path(str(self.config.get("db_path") or DEFAULT_DB_PATH)).expanduser()
        return p if p.is_absolute() else self.root / p

    @property
    def host(self) -> str:
        return str((self.config.get("server") or {}).get("host") or DEFAULT_HOST)

    @property
    def port(self) -> int:
        return int((self.config.get("server") or {}).get("port") or DEFAULT_PORT)


def resolve_project_dir(path: str | os.PathLike[str] | None = None) -> Path:
    return Path(path if path is not None else os.getcwd()).expanduser().resolve()


def load_project(path: str | os.PathLike[str] | None = None, home: Path | None = None) -> Project:
    """Load a project, merging config.yaml over defaults (missing file is fine). `home`: see `Project.home`."""
    root = resolve_project_dir(path)
    cfg = default_config()
    cfg_path = root / ".mifal" / "config.yaml"
    if cfg_path.is_file():
        loaded = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        if isinstance(loaded, dict):
            server = {**cfg["server"], **(loaded.get("server") or {})}
            cfg = {**cfg, **loaded, "server": server}
    return Project(root=root, config=cfg, home=home)
