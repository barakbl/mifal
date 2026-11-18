"""`mifal init`: create `.mifal/` and seed built-ins (only when absent)."""

from __future__ import annotations

import os
import stat
from importlib import resources

import yaml

from .checks import scan_checks
from .config import Project, default_config, load_project
from .db import create_tables, make_engine
from .store import FactoryStore, load_template
from .schemas import Factory
from .util import atomic_write

from sqlmodel import Session


def _seed_files(subdir: str) -> list[tuple[str, str]]:
    root = resources.files("mifal") / "seeds" / subdir
    return [
        (item.name, item.read_text(encoding="utf-8"))
        for item in sorted(root.iterdir(), key=lambda i: i.name)
        if item.is_file() and not item.name.startswith(("_", "."))
    ]


def _write_if_absent(path, text: str, executable: bool = False) -> bool:
    if path.exists():
        return False
    atomic_write(path, text)
    if executable:
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return True


GITIGNORE = """\
# Runs, worktrees, traces and the engine lock: local state, never committed.
runtime/
# Installed copy of mifal itself (web build + server source).
.core/
# SQLite index/cache; the files are the source of truth.
mifal.db
mifal.db-*
# Unsaved editor drafts.
factories/*/.draft.yaml
"""


def init_project(project_dir: str | os.PathLike[str] | None = None) -> Project:
    """Idempotently create `.mifal/` layout, DB tables and seeds."""
    project = load_project(project_dir)
    for d in (
        project.mifal_dir,
        project.agents_dir,
        project.checks_dir,
        project.factories_dir,
        project.mifal_dir / "context",
    ):
        d.mkdir(parents=True, exist_ok=True)

    if not project.config_path.exists():
        atomic_write(
            project.config_path,
            yaml.safe_dump(default_config(), sort_keys=False),
        )
        project = load_project(project.root)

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
    finally:
        engine.dispose()
    return project

