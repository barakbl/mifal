"""Seeding a repo's state folder (docs/multirepo.md section 5).

There is no `mifal init`: `hub.add` calls `seed_repo` (idempotent).
"""

from __future__ import annotations

import logging
import stat
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path

from sqlmodel import Session

from .checks import scan_checks
from .config import Project
from .db import create_tables, make_engine
from .schemas import WorkflowMeta
from .profile import has_pr_ci
from . import merge_tests_default
from .templates import add_ci_node, ensure_template_files, load_template
from .util import atomic_write, iso
from .workflows import WorkflowStore

log = logging.getLogger("mifal.initialize")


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
workflows/*/.draft.yaml
# Backups kept by older versions of mifal.
.backup/
"""

GITIGNORE_LINES = ("workflows/*/.draft.yaml", ".backup/")

CONFIG_HEADER = "# mifal per-repo config. `runtime:` holds overrides of the global settings (see Settings).\n"


def seed_repo(project: Project) -> list[str]:
    """Idempotently create the `.mifal/` layout, DB tables and built-in agents/checks/default workflow.
    Returns human notes for what was created (empty when everything was already there)."""
    notes: list[str] = []
    if not project.mifal_dir.exists():
        notes.append("Created .mifal/ with the default workflow, agents and checks")
    for d in (
        project.mifal_dir,
        project.agents_dir,
        project.checks_dir,
        WorkflowStore(project).root,
        project.mifal_dir / "context",
    ):
        d.mkdir(parents=True, exist_ok=True)

    _write_if_absent(project.config_path, CONFIG_HEADER)
    _write_if_absent(project.mifal_dir / ".gitignore", GITIGNORE)
    ensure_gitignore(project)

    for name, text in _seed_files("agents"):
        _write_if_absent(project.agents_dir / name, text)
    for name, text in _seed_files("checks"):
        _write_if_absent(project.checks_dir / name, text, executable=True)

    engine = make_engine(project.db_path)
    create_tables(engine)
    try:
        with Session(engine) as session:
            ids = {c.path: c.id for c in scan_checks(project, session) if c.id}
        store = WorkflowStore(project)
        if not store.exists("default") and not store.ids():
            template = load_template("dev", ids)
            assert template is not None
            if has_pr_ci(project.root):  # #393: a repo with CI on pull requests waits for it before Done
                template = add_ci_node(template) or template
            meta = WorkflowMeta(
                id="default", name="Development", description="Plan, code, check and review GitHub issues",
                type="dev", created_at=iso(datetime.now(timezone.utc)),
            )
            store.create(meta, template, note="Created from the dev template")
            ensure_template_files(project, template)
            if not notes:
                notes.append("Created the default workflow")
        from .settings import get_setting

        before = get_setting(engine, merge_tests_default.SETTING_KEY)
        default = merge_tests_default.refresh(project, engine)
        if before != default.model_dump():  # only say it when it was chosen or changed: a re-seed stays quiet
            notes.append(f"Tests after a rebase: {merge_tests_default.describe(default)}")
    finally:
        engine.dispose()
    return notes


def ensure_gitignore(project: Project) -> bool:
    """Make sure `.mifal/.gitignore` has the phase-4 lines (the old `factories/*/.draft.yaml` stays harmless)."""
    gi = project.mifal_dir / ".gitignore"
    if not gi.is_file():
        return False
    text = gi.read_text(encoding="utf-8")
    present = {ln.strip() for ln in text.splitlines()}
    missing = [ln for ln in GITIGNORE_LINES if ln not in present]
    if not missing:
        return False
    atomic_write(gi, text.rstrip("\n") + "\n" + "\n".join(missing) + "\n")
    return True
