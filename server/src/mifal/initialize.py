"""Seeding a repo's `.mifal/` and migrating phase-2 installs (docs/multirepo.md §5, §8).

Phase 3 has no `mifal init`: `hub.add` calls `seed_repo` (idempotent) and `migrate_legacy`.
"""

from __future__ import annotations

import os
import shutil
import stat
from importlib import resources
from pathlib import Path

import yaml
from sqlmodel import Session

from .checks import scan_checks
from .config import DEFAULT_DB_PATH, DEFAULT_HOST, DEFAULT_PORT, Project, load_project
from .db import create_tables, make_engine
from .home import Home, global_settings_saved, load_global_settings, save_global_settings
from .schemas import Factory
from .settings import strip_phase2_defaults
from .store import FactoryStore, load_template
from .util import atomic_write


def _seed_files(subdir: str) -> list[tuple[str, str]]:
    root = resources.files("mifal") / "seeds" / subdir
    return [
        (item.name, item.read_text(encoding="utf-8"))
        for item in sorted(root.iterdir(), key=lambda i: i.name)
        if item.is_file() and not item.name.startswith(("_", "."))
    ]


def _write_if_absent(path: Path, text: str, executable: bool = False) -> bool:
    if path.exists():
        return False
    atomic_write(path, text)
    if executable:
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return True


GITIGNORE = """\
# Runs, worktrees, traces and the engine lock: local state, never committed.
runtime/
# SQLite index/cache; the files are the source of truth.
mifal.db
mifal.db-*
# Unsaved editor drafts.
factories/*/.draft.yaml
"""

CONFIG_HEADER = "# mifal per-repo config. `runtime:` holds overrides of the global settings (see Settings).\n"


def seed_repo(project: Project) -> list[str]:
    """Idempotently create the `.mifal/` layout, DB tables and built-in agents/checks/default factory.
    Returns human notes for what was created (empty when everything was already there)."""
    notes: list[str] = []
    if not project.mifal_dir.exists():
        notes.append("Created .mifal/ with the default factory, agents and checks")
    for d in (
        project.mifal_dir,
        project.agents_dir,
        project.checks_dir,
        project.factories_dir,
        project.mifal_dir / "context",
    ):
        d.mkdir(parents=True, exist_ok=True)

    _write_if_absent(project.config_path, CONFIG_HEADER)
    _write_if_absent(project.mifal_dir / ".gitignore", GITIGNORE)

    for name, text in _seed_files("agents"):
        _write_if_absent(project.agents_dir / name, text)
    for name, text in _seed_files("checks"):
        _write_if_absent(project.checks_dir / name, text, executable=True)

    engine = make_engine(project.db_path)
    create_tables(engine)
    try:
        with Session(engine) as session:
            ids = {c.path: c.id for c in scan_checks(project, session) if c.id}
        store = FactoryStore(project)
        if not store.exists("default"):
            template = Factory.model_validate(load_template(ids))
            store.create("default", template)
            if not notes:
                notes.append("Created the default factory")
    finally:
        engine.dispose()
    return notes


def init_project(project_dir: str | os.PathLike[str] | None = None) -> Project:
    """Seed `project_dir` and return it (kept for tests/tools; `mifal init` itself is gone)."""
    project = load_project(project_dir)
    seed_repo(project)
    return load_project(project.root)


# ---- phase-2 migration ---------------------------------------------------------------------------


def is_legacy_install(project_root: Path) -> bool:
    mifal = project_root / ".mifal"
    return (mifal / ".core").exists() or (mifal / "mifal").exists() or (mifal / "mifal").is_symlink()


def migrate_legacy(project: Project, home: Home | Path) -> list[str]:
    """Convert a phase-2 per-repo install in place; returns one note per action (empty for a clean repo)."""
    notes: list[str] = []
    core = project.mifal_dir / ".core"
    if core.is_symlink() or core.is_file():
        core.unlink()
        notes.append("Removed the old .mifal/.core install")
    elif core.is_dir():
        shutil.rmtree(core, ignore_errors=True)
        notes.append("Removed the old .mifal/.core install")
    launcher = project.mifal_dir / "mifal"
    if launcher.is_symlink() or launcher.is_file():
        launcher.unlink()
        notes.append("Removed the old .mifal/mifal launcher")

    notes.extend(_migrate_config(project, home))

    gi = project.mifal_dir / ".gitignore"
    if gi.is_file():
        lines = gi.read_text(encoding="utf-8").splitlines()
        kept = [ln for ln in lines if ln.strip() != ".core/" and not ln.startswith("# Installed copy of mifal")]
        if kept != lines:
            atomic_write(gi, "\n".join(kept) + "\n")
            notes.append("Removed the .core/ entry from .mifal/.gitignore")
    return notes


def _migrate_config(project: Project, home: Home | Path) -> list[str]:
    path = project.config_path
    if not path.is_file():
        return []
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError:
        return []
    if not isinstance(data, dict):
        return []
    notes: list[str] = []
    changed = False

    if "db_path" in data and str(data["db_path"]) == DEFAULT_DB_PATH:
        del data["db_path"]
        changed = True
        notes.append("Dropped the default db_path from .mifal/config.yaml")

    if "server" in data:
        server = data.pop("server")
        changed = True
        host = port = None
        if isinstance(server, dict):
            host, port = server.get("host"), server.get("port")
        differs = (host not in (None, DEFAULT_HOST)) or (port not in (None, DEFAULT_PORT))
        if differs and not global_settings_saved(home):
            current = load_global_settings(home)
            try:
                save_global_settings(
                    home,
                    current.model_copy(update={"host": host or current.host, "port": int(port or current.port)}),
                )
                notes.append(f"Moved the server host/port ({host or DEFAULT_HOST}:{port or DEFAULT_PORT}) to the global settings")
            except (ValueError, TypeError):
                notes.append("Dropped the server section from .mifal/config.yaml (invalid host/port)")
        else:
            notes.append("Dropped the server section from .mifal/config.yaml (host/port are global settings now)")

    runtime = data.get("runtime")
    if isinstance(runtime, dict):
        stripped = strip_phase2_defaults(runtime)
        if stripped != runtime:
            changed = True
            if stripped:
                data["runtime"] = stripped
            else:
                del data["runtime"]
            notes.append("Dropped runtime settings equal to the old defaults (they now inherit the global settings)")

    if changed:
        atomic_write(path, yaml.safe_dump(data, sort_keys=False, allow_unicode=True) if data else CONFIG_HEADER)
    return notes
