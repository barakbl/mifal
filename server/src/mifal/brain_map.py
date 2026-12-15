"""The brain map: one repo's notes as boxes (docs/brain.md, Map). Read-only over the vault; the only thing written is
where the owner dragged the boxes, kept per repo in `<repo>/.mifal/runtime/brain-map.json` (git-ignored)."""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from datetime import date, timedelta
from collections.abc import Callable
from pathlib import Path

from . import brain_index, brain_map_edges
from .brain import Vault
from .config import Project
from .schemas import BrainMap, BrainMapLink, BrainMapNote, BrainMapPosition, BrainMapTogether, BrainNote
_POSITIONS_MAX = 2000  # mirrors schemas.brain_map

log = logging.getLogger("mifal.brain_map")

_FOLDER_CLUSTER = {
    "gotchas": "gotcha", "conventions": "convention", "decisions": "decision", "how-to-run": "how-to-run",
    "topics": "topic",
}
_lock = threading.Lock()


def cluster_of(note: BrainNote) -> str:
    """The type folder a note sits in: `repos/o/n/gotchas/x` → gotcha, `_hub` → hub, `topics/x` → topic."""
    parts = note.id.split("/")
    if parts[0] == "topics":
        return "topic"
    if parts[-1] == "_hub":
        return "hub"
    stem = parts[-1]
    if stem in _FOLDER_CLUSTER and len(parts) <= 4:
        return _FOLDER_CLUSTER[stem]
    if len(parts) >= 5 and parts[3] in _FOLDER_CLUSTER:
        return _FOLDER_CLUSTER[parts[3]]
    return note.type if note.type in {"how-to-run", "gotcha", "convention", "decision", "topic"} else "note"


NEW_DAYS = 7  # a note changed within this many days is "new"


def _health(note: BrainNote, broken_srcs: frozenset[str] | set[str], pending_ids: frozenset[str] | set[str], today: date) -> list[str]:
    """What needs attention on a note: stale (over 90 days, or a re-check is queued), pending (changed in the diff to
    approve), broken (a link that goes nowhere), never (shown to agents but never opened, cited or inlined), new."""
    out: list[str] = []
    if note.stale or note.recheck_pending:
        out.append("stale")
    if note.id in pending_ids:
        out.append("pending")
    if note.id in broken_srcs:
        out.append("broken")
    if note.opened == 0 and note.cited == 0 and note.inlined == 0 and note.shown > 0:
        out.append("never")
    try:
        if note.updated and today - date.fromisoformat(note.updated[:10]) <= timedelta(days=NEW_DAYS):
            out.append("new")
    except ValueError:
        pass  # a hand-edited date: not new
    return out


def _box(note: BrainNote, broken_srcs: frozenset[str] | set[str] = frozenset(), pending_ids: frozenset[str] | set[str] = frozenset(), today: date | None = None) -> BrainMapNote:
    cluster = cluster_of(note)
    data = note.model_dump()
    if cluster == "hub":
        data["type"] = "hub"
    health = [] if cluster == "hub" else _health(note, broken_srcs, pending_ids, today or date.today())
    return BrainMapNote(**data, cluster=cluster, is_hub=cluster == "hub", is_topic=cluster == "topic", health=health)


def build(
    vault: Vault, repo: str, with_use: Callable[[list[BrainNote]], list[BrainNote]], saved: dict[str, BrainMapPosition],
    pending_ids: set[str] | None = None, together: Callable[[set[str]], list[BrainMapTogether]] | None = None,
) -> BrainMap:
    """The repo's notes plus the topics they link to, the links written in those notes and the saved positions of
    the notes that still exist."""
    notes = brain_index.list_notes(vault, repo)
    ids = {n.id for n in notes}
    links = brain_index.list_links(vault, ids)
    topics = {dst for _src, dst in links if dst.startswith("topics/") and dst not in ids}
    if topics:
        notes += [n for n in brain_index.list_notes(vault) if n.id in topics]
        ids |= topics
    notes = with_use(notes)
    map_links = [BrainMapLink(src=s, dst=d, broken=d.startswith("?") or d not in ids) for s, d in links]
    broken_srcs = {link.src for link in map_links if link.broken}
    if pending_ids is None:
        try:
            pending_ids = {n.id for n in vault.pending(repo).notes}
        except Exception:  # the pending diff is a git call: the map still loads without the markers
            log.warning("could not read the pending diff for the brain map", exc_info=True)
            pending_ids = set()
    today = date.today()
    paths = brain_map_edges.note_paths(vault, notes)
    boxes = [_box(n, broken_srcs, pending_ids, today).model_copy(update={"paths": paths.get(n.id, []), "pending": n.id in pending_ids}) for n in notes]
    return BrainMap(
        repo=repo,
        notes=boxes,
        together=together(ids) if together else [],
        links=map_links,
        positions={k: v for k, v in saved.items() if k in ids},
    )


def _file(project: Project) -> Path:
    return project.mifal_dir / "runtime" / "brain-map.json"


def _read_all(project: Project) -> dict[str, dict[str, BrainMapPosition]]:
    try:
        raw = json.loads(_file(project).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("could not read the brain map positions: %s", exc)
        return {}
    out: dict[str, dict[str, BrainMapPosition]] = {}
    for repo, items in (raw.items() if isinstance(raw, dict) else []):
        good: dict[str, BrainMapPosition] = {}
        for nid, pos in (items.items() if isinstance(items, dict) else []):
            try:
                good[str(nid)] = BrainMapPosition.model_validate(pos)
            except ValueError:
                continue  # a hand-edited file: skip the bad box, keep the rest
        out[str(repo)] = good
    return out


def load_positions(project: Project, repo: str) -> dict[str, BrainMapPosition]:
    with _lock:
        return _read_all(project).get(repo, {})


def save_positions(project: Project, repo: str, changes: dict[str, BrainMapPosition | None]) -> dict[str, BrainMapPosition]:
    """Merge `changes` into the repo's positions (None forgets a box). Raises ValueError when it would hold too many."""
    with _lock:
        everything = _read_all(project)
        mine = everything.get(repo, {})
        for nid, pos in changes.items():
            if pos is None:
                mine.pop(nid, None)
            else:
                mine[nid] = pos
        if len(mine) > _POSITIONS_MAX:
            raise ValueError(f"at most {_POSITIONS_MAX} positions per repo")
        everything[repo] = mine
        path = _file(project)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".brain-map-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({r: {k: v.model_dump() for k, v in p.items()} for r, p in everything.items()}, f)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        return mine
