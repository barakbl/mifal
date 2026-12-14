"""The brain map: one repo's notes as boxes (docs/brain.md, Map). Read-only over the vault; the only thing written is
where the owner dragged the boxes, kept per repo in `<repo>/.mifal/runtime/brain-map.json` (git-ignored)."""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

from . import brain_index
from .brain import Vault
from .config import Project
from .schemas import BrainMap, BrainMapLink, BrainMapNote, BrainMapPosition, BrainNote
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


def _box(note: BrainNote) -> BrainMapNote:
    cluster = cluster_of(note)
    data = note.model_dump()
    if cluster == "hub":
        data["type"] = "hub"
    return BrainMapNote(**data, cluster=cluster, is_hub=cluster == "hub", is_topic=cluster == "topic")


def build(vault: Vault, repo: str, with_use: Callable[[list[BrainNote]], list[BrainNote]], saved: dict[str, BrainMapPosition]) -> BrainMap:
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
    return BrainMap(
        repo=repo,
        notes=[_box(n) for n in notes],
        links=[BrainMapLink(src=s, dst=d, broken=d.startswith("?") or d not in ids) for s, d in links],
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
