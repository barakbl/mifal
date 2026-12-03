"""One-time migrations into the brain (docs/brain.md §10).

`migrate_brain` (marker `.mifal/.migrations/brain`): the `mifal-*.md` Claude memory notes become raw entries; MEMORY.md
gets one pointer line (the user's own notes are never edited or deleted); `how-to-run.md` is generated for a repo with
a profile.
`migrate_inbox` (marker `.mifal/.migrations/brain-inbox`): the items still in the old Knowledge inbox
(`.mifal/knowledge/items/`) become raw entries, then the folder is backed up and deleted.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

from . import claude_memory
from . import profile as profile_mod
from . import brain_index
from .brain import Vault, make_note, slug, split_frontmatter
from .config import Project
from .runtime.redact import project_redactor

log = logging.getLogger("mifal.brain")
MARKER = "brain"
INBOX_MARKER = "brain-inbox"
_OPEN_STATUSES = ("pending", "approved")


def migrate_brain(project: Project, vault: Vault, repo: str) -> list[str]:
    """Idempotent; returns what changed. The marker is written last, so a failed run is retried."""
    marker = project.mifal_dir / ".migrations" / MARKER
    if marker.exists():
        return []
    changes: list[str] = []
    vault.ensure()
    redactor = project_redactor(project)  # allowed .env values never reach raw/ (docs/brain.md)
    folder = claude_memory.memory_dir(project.root)
    for path in sorted(folder.glob("mifal-*.md")) if folder.is_dir() else []:
        if (vault.path / "raw" / "memory" / f"{path.stem}.md").exists():
            continue
        meta, body = split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
        vault.write_raw("memory", str(meta.get("name") or path.stem), body, repo=repo, stem=path.stem, redactor=redactor)
        changes.append(f"memory note {path.name} -> raw/memory")
    hub = vault.repo_dir(repo) / "_hub.md"
    if claude_memory.write_brain_pointer(project.root, hub):
        changes.append("MEMORY.md pointer")
    try:
        profile = profile_mod.load_profile(project)
    except Exception:  # noqa: BLE001 - a broken profile.json reads as "none yet"
        profile = None
    if vault.sync_how_to_run(repo, profile):
        changes.append("how-to-run.md")
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(make_note({"migrated": True}, "brain migration done"), encoding="utf-8")
    return changes


def _items_dir(project: Project) -> Path:
    return project.mifal_dir / "knowledge" / "items"


def _read_items(project: Project) -> tuple[list[dict], int]:
    """(readable items of the old inbox as plain dicts, number of unreadable files)."""
    folder = _items_dir(project)
    items: list[dict] = []
    unreadable = 0
    for path in sorted(folder.glob("k*.json")) if folder.is_dir() else []:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("id"), str) or not isinstance(data.get("title"), str):
                raise ValueError("not an inbox item")
            items.append(data)
        except (OSError, ValueError):
            log.warning("unreadable knowledge item %s", path.name)
            unreadable += 1
    return items, unreadable


def _raw_exists(vault: Vault, item_id: str) -> bool:
    return (vault.path / "raw" / "inbox" / f"{slug(item_id, 100)}.md").exists()


def migrate_inbox(project: Project, vault: Vault, repo: str) -> list[str]:
    """Idempotent; returns what changed. Pending and approved items without a `raw/inbox/<id>.md` get one (rejected,
    applied and failed ones are skipped). Only after every one of them has its raw file is the folder copied under
    `.mifal/backups/` and deleted; the marker is written last, so a failed run is retried."""
    marker = project.mifal_dir / ".migrations" / INBOX_MARKER
    if marker.exists():
        return []
    changes: list[str] = []
    folder = _items_dir(project)
    if folder.is_dir():
        items, unreadable = _read_items(project)
        open_items = [i for i in items if i.get("status") in _OPEN_STATUSES]
        if open_items:
            vault.ensure()
        redactor = project_redactor(project)  # allowed .env values never reach raw/ (docs/brain.md)
        for item in open_items:
            if _raw_exists(vault, item["id"]):
                continue
            body = str(item.get("body_md") or "")
            vault.write_raw(
                "inbox", item["title"], f"{body}\n\n(destination: {item.get('destination')}, status: {item.get('status')})",
                repo=repo, stem=item["id"], redactor=redactor,
            )
            changes.append(f"inbox item {item['id']} -> raw/inbox")
        if unreadable or not all(_raw_exists(vault, i["id"]) for i in open_items):
            log.warning("the knowledge inbox was not fully copied; its folder is kept")
            return changes
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        backup = project.mifal_dir / "backups" / f"knowledge-items-{stamp}"
        n = 1
        while backup.exists():
            n += 1
            backup = project.mifal_dir / "backups" / f"knowledge-items-{stamp}-{n}"
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(folder, backup)
        if sorted(p.name for p in backup.iterdir()) != sorted(p.name for p in folder.iterdir()):
            raise OSError(f"the backup {backup} is incomplete; the knowledge inbox folder is kept")
        shutil.rmtree(folder)
        try:
            folder.parent.rmdir()  # `.mifal/knowledge/` when nothing else is in it
        except OSError:
            pass
        changes.append(f"inbox folder backed up to {backup.name} and removed")
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(make_note({"migrated": True}, "brain inbox migration done"), encoding="utf-8")
    return changes


_NOTE_DIRS = ("gotchas", "conventions", "decisions")
_BACKTICK_PATH_RE = re.compile(r"`([\w@+.-]+(?:/[\w@+.-]+)*\.\w+)(?::\d+(?:-\d+)?)?`")
_FOLDER_GLOB_FROM = 3  # this many files under one folder become `folder/**`


def _globs(files: list[str]) -> list[str]:
    by_dir: dict[str, list[str]] = {}
    for f in sorted(dict.fromkeys(files)):
        by_dir.setdefault(f.rsplit("/", 1)[0] if "/" in f else "", []).append(f)
    out: list[str] = []
    for d, names in by_dir.items():
        out += [f"{d}/**"] if d and len(names) >= _FOLDER_GLOB_FROM else names
    return sorted(out)


def scope_notes(project: Project, vault: Vault, repo: str) -> list[str]:
    """One-time pass (docs/brain.md, "Scoped pack"): give `paths` to the notes of `repo` that cite code, from their
    evidence and the files named in backticks in their text that exist in the repo. A note that already has `paths`,
    or cites no existing file, is left alone, so it can run again safely. The edits go to the pending branch (the
    normal approval diff). Returns the note paths changed."""
    changed: list[str] = []
    wt = vault.ensure_pending()
    folder = wt / "repos" / repo
    for d in _NOTE_DIRS:
        for path in sorted((folder / d).glob("*.md")) if (folder / d).is_dir() else []:
            meta, body = split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
            if brain_index.paths_of(meta):
                continue
            cited = [p for _, p, _ in brain_index._code_items(brain_index.evidence_of(meta, body))]
            cited += _BACKTICK_PATH_RE.findall(body)
            files = [p.removeprefix("./") for p in cited if (project.root / p.removeprefix("./")).is_file()]
            globs = _globs(files)
            if not globs:
                continue
            meta["paths"] = globs
            path.write_text(make_note(meta, body), encoding="utf-8")
            changed.append(path.relative_to(wt).as_posix())
    if changed:
        vault.commit_pending(f"Scope {len(changed)} notes of {repo} by the code they cite (paths)")
    return changed
