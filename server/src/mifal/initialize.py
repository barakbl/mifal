"""Seeding a repo's `.mifal/` and migrating phase-2 installs (docs/multirepo.md §5, §8).

Phase 3 has no `mifal init`: `hub.add` calls `seed_repo` (idempotent) and `migrate_legacy`.
"""

from __future__ import annotations

import fcntl
import json
import logging
import re
import shutil
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path
from typing import Any

import yaml
from mifal import yamlio
from pydantic import ValidationError
from sqlalchemy import Engine
from sqlmodel import Session, col, select

from .checks import scan_checks
from .config import DEFAULT_DB_PATH, DEFAULT_HOST, DEFAULT_PORT, Project
from .db import IssueRow, SettingRow, create_tables, make_engine
from .home import (
    Home,
    global_settings_saved,
    load_global_settings,
    save_global_settings,
)
from .schemas import WorkflowGraph, WorkflowMeta
from .settings import strip_phase2_defaults
from .templates import ensure_template_files, load_template
from .util import atomic_write, iso
from .workflows import WorkflowStore

log = logging.getLogger("mifal.initialize")

#: phase-3 repo DB setting holding the active factory's name (deleted by the migration)
LEGACY_ACTIVE_FACTORY = "active_factory"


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
# Backups of migrated data (e.g. the phase-3 factories folder).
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
            meta = WorkflowMeta(
                id="default", name="Development", description="Plan, code, check and review GitHub issues",
                type="dev", created_at=iso(datetime.now(timezone.utc)),
            )
            store.create(meta, template, note="Created from the dev template")
            ensure_template_files(project, template)
            if not notes:
                notes.append("Created the default workflow")
    finally:
        engine.dispose()
    return notes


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
        data = yamlio.load(path.read_text(encoding="utf-8")) or {}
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
            if "poll_interval_s" in stripped:
                notes.append(
                    f"poll_interval_s ({stripped['poll_interval_s']}) is a global setting now; this repo's value is not used"
                )

    if changed:
        atomic_write(path, yamlio.dump(data, sort_keys=False, allow_unicode=True) if data else CONFIG_HEADER)
    return notes


# ---- phase-4 migration: factories -> workflows ---------------------------------------------------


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


def slug_workflow_id(name: str) -> str:
    """`WORKFLOW_ID_PATTERN` slug of a factory name / workflow name (`workflow` when nothing is left)."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:64].strip("-") or "workflow"


def unique_workflow_id(base: str, taken: set[str]) -> str:
    """`base`, or `base-2`, `base-3`, … (kept within 64 chars)."""
    if base not in taken:
        return base
    n = 2
    while True:
        suffix = f"-{n}"
        cand = base[: 64 - len(suffix)].rstrip("-") + suffix
        if cand not in taken:
            return cand
        n += 1


def _read_graph(path: Path) -> tuple[WorkflowGraph, dict[str, Any]] | None:
    try:
        raw = yamlio.load(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None
        return WorkflowGraph.model_validate(raw), raw
    except (yaml.YAMLError, ValidationError, OSError, UnicodeDecodeError):
        return None


def _migrate_run_files(project: Project, id_map: dict[str, str]) -> dict[int, tuple[tuple[str, int], str]]:
    """Rewrite `factory_name` -> `workflow_id`/`workflow_version` in every run.json. Returns the latest workflow per
    issue number: {issue: ((created_at, seq), workflow_id)}."""
    latest: dict[int, tuple[tuple[str, int], str]] = {}
    runtime = project.mifal_dir / "runtime"
    if not runtime.is_dir():
        return latest
    for path in sorted(runtime.glob("*/runs/*/run.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        changed = False
        if "factory_name" in data:
            name = data.pop("factory_name")
            if name and not data.get("workflow_id"):
                data["workflow_id"] = id_map.get(name) or slug_workflow_id(name)
                data["workflow_version"] = data.get("workflow_version") or 1
            changed = True
        explore = data.get("explore")
        if isinstance(explore, dict) and "factory_name" in explore:
            name = explore.pop("factory_name")
            explore.setdefault("workflow_id", id_map.get(name) or slug_workflow_id(str(name)))
            changed = True
        if changed:
            atomic_write(path, json.dumps(data, indent=2, ensure_ascii=False))
        wf, issue = data.get("workflow_id"), data.get("issue")
        number = issue.get("number") if isinstance(issue, dict) else None
        if wf and isinstance(number, int) and data.get("kind") != "explore":
            key = (str(data.get("created_at") or ""), int(data.get("seq") or 0))
            if number not in latest or key > latest[number][0]:
                latest[number] = (key, wf)
    return latest


def migrate_factories(project: Project, engine: Engine) -> list[str]:
    """Phase-3 `.mifal/factories/<name>/` -> `.mifal/workflows/<id>/` (docs/workflows.md §8). Idempotent: once the
    old folder is backed up there is nothing left to do; an interrupted run resumes where it stopped. Two processes
    opening the repo at once (the server and `mifal run`) are serialized by a lock file. Returns one note per
    action."""
    ensure_gitignore(project)
    old = project.mifal_dir / "factories"
    if not old.is_dir():
        return []
    with _migration_lock(project):
        if not old.is_dir():  # another process finished it while we waited
            return []
        return _migrate_factories_locked(project, engine, old)


@contextmanager
def _migration_lock(project: Project) -> Iterator[None]:
    path = project.mifal_dir / "runtime" / ".migrate.lock"  # runtime/ is gitignored
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _migrate_factories_locked(project: Project, engine: Engine, old: Path) -> list[str]:
    notes: list[str] = []
    create_tables(engine)  # a phase-3 DB gets the claim columns before anything reads issues
    store = WorkflowStore(project)
    id_map: dict[str, str] = {}  # factory name -> workflow id
    taken = set(store.ids())
    now = iso(datetime.now(timezone.utc))
    for folder in sorted(p for p in old.iterdir() if p.is_dir()):
        name = folder.name
        factory_file = folder / "factory.yaml"
        if not factory_file.is_file():
            continue
        note = f"Migrated from factory {name}"
        read = _read_graph(factory_file)
        if read is None:
            notes.append(f"Could not migrate factory '{name}' (invalid factory.yaml); it is kept in the backup")
            continue
        graph, raw = read
        existing = next((w for w in store.list() if w.name == name[:80] and _is_migrated(store, w.id, note)), None)
        if existing is not None:  # an earlier, interrupted migration already created it
            id_map[name] = existing.id
            draft = folder / ".draft.yaml"
            # it may have stopped between creating v1 and copying the draft (nothing was published since: the old
            # folder is still here)
            if draft.is_file() and store.draft(existing.id) is None and len(store.versions(existing.id)) == 1:
                drafted = _read_graph(draft)
                if drafted is not None:
                    store.put_draft(existing.id, drafted[0])
            continue
        wf_id = unique_workflow_id(slug_workflow_id(name), taken)
        taken.add(wf_id)
        description = str(raw.get("description") or "").strip().splitlines()[0:1]
        desc = (description[0] if description else "") or f"Migrated from factory {name}"
        try:
            created = iso(datetime.fromtimestamp(factory_file.stat().st_mtime, tz=timezone.utc))
        except OSError:
            created = now
        meta = WorkflowMeta(
            id=wf_id, name=name[:80], description=desc[:200], type="dev", created_at=created,
        )
        store.create(meta, graph, note=note)
        draft = folder / ".draft.yaml"
        if draft.is_file():
            drafted = _read_graph(draft)
            if drafted is not None:
                store.put_draft(wf_id, drafted[0])
        id_map[name] = wf_id
        notes.append(f"Migrated factory '{name}' to workflow '{wf_id}'")

    with Session(engine) as s:
        row = s.get(SettingRow, LEGACY_ACTIVE_FACTORY)
        active_name = None
        if row is not None:
            try:
                active_name = json.loads(row.value_json)
            except ValueError:
                active_name = None
    if isinstance(active_name, str) and active_name in id_map:
        # activate before the setting goes, so an interruption in between cannot lose which one was active
        store.set_active(id_map[active_name], 1)
        notes.append(f"Activated workflow '{id_map[active_name]}' (the previously active factory)")
    elif isinstance(active_name, str):
        notes.append(f"The previously active factory '{active_name}' could not be migrated; no workflow was activated")
    if row is not None:
        with Session(engine) as s:
            stale = s.get(SettingRow, LEGACY_ACTIVE_FACTORY)
            if stale is not None:
                s.delete(stale)
                s.commit()

    latest = _migrate_run_files(project, id_map)
    if latest:
        with Session(engine) as s:
            rows = s.exec(select(IssueRow).where(col(IssueRow.number).in_(list(latest)))).all()
            claimed = 0
            known = set(store.ids())
            for issue in rows:
                # a run of a factory deleted back in phase 3 maps to a workflow that does not exist: no claim
                if issue.workflow_id is None and latest[issue.number][1] in known:
                    issue.workflow_id = latest[issue.number][1]
                    s.add(issue)
                    claimed += 1
            s.commit()
        if claimed:
            notes.append(f"Assigned {claimed} issues to the workflow of their latest run")

    if not any(old.iterdir()):
        old.rmdir()
        return notes
    backup_root = project.mifal_dir / ".backup"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    dest = backup_root / f"factories-{stamp}"
    n = 1
    while dest.exists():
        n += 1
        dest = backup_root / f"factories-{stamp}-{n}"
    backup_root.mkdir(parents=True, exist_ok=True)
    shutil.move(str(old), str(dest))
    notes.append(f"Moved the old factories folder to .mifal/.backup/{dest.name}/")
    return notes


def _is_migrated(store: WorkflowStore, workflow_id: str, note: str) -> bool:
    try:
        v1 = store.version(workflow_id, 1)
    except Exception:
        return False
    return v1.note == note
