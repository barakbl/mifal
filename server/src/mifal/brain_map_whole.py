"""The brain map of every repo at once (docs/brain.md, Map, Whole brain). Read-only; there are no saved positions:
the web lays each repo out as a cluster."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date

from . import brain_index, brain_map, brain_map_edges
from .brain import Vault
from .schemas import BrainMap, BrainMapLink, BrainMapTogether, BrainNote

log = logging.getLogger("mifal.brain_map")


def build_whole(
    vault: Vault, repo: str, with_use: Callable[[list[BrainNote]], list[BrainNote]], pending_ids: set[str] | None = None,
    together: Callable[[set[str]], list[BrainMapTogether]] | None = None,
) -> BrainMap:
    """Every note of the vault (all repos and the shared topics) with the links written in them. `repo` is the repo
    the owner is looking from. The saved positions are not used."""
    notes = with_use(brain_index.list_notes(vault))
    ids = {n.id for n in notes}
    links = brain_index.list_links(vault, ids)
    map_links = [BrainMapLink(src=s, dst=d, broken=d.startswith("?") or d not in ids) for s, d in links]
    broken_srcs = {link.src for link in map_links if link.broken}
    pending = pending_ids or set()
    today = date.today()
    paths = brain_map_edges.note_paths(vault, notes)
    boxes = [
        brain_map._box(n, broken_srcs, pending, today).model_copy(update={"paths": paths.get(n.id, []), "pending": n.id in pending})
        for n in notes
    ]
    return BrainMap(repo=repo, scope="whole", notes=boxes, links=map_links, together=together(ids) if together else [])
