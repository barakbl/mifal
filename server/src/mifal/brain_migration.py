"""One-time migration into the brain (docs/brain.md §10, marker `.mifal/.migrations/brain`).

The Knowledge inbox items and the `mifal-*.md` Claude memory notes become raw entries; MEMORY.md gets one pointer line
(the user's own notes are never edited or deleted); `how-to-run.md` is generated for a repo with a profile.
"""

from __future__ import annotations

import logging

from . import claude_memory
from . import profile as profile_mod
from .brain import Vault, make_note, split_frontmatter
from .config import Project
from .knowledge import KnowledgeStore
from .runtime.redact import project_redactor

log = logging.getLogger("mifal.brain")
MARKER = "brain"


def migrate_brain(project: Project, vault: Vault, repo: str) -> list[str]:
    """Idempotent; returns what changed. The marker is written last, so a failed run is retried."""
    marker = project.mifal_dir / ".migrations" / MARKER
    if marker.exists():
        return []
    changes: list[str] = []
    vault.ensure()
    redactor = project_redactor(project)  # allowed .env values never reach raw/ (docs/brain.md)
    for item in KnowledgeStore(project).list():
        if item.status == "rejected":
            continue
        if (vault.path / "raw" / "inbox" / f"{item.id}.md").exists():
            continue
        vault.write_raw(
            "inbox", item.title, f"{item.body_md}\n\n(destination: {item.destination}, status: {item.status})",
            repo=repo, stem=item.id, redactor=redactor,
        )
        changes.append(f"inbox item {item.id} -> raw/inbox")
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
