"""What the brain map's edge toggles need beyond the links (docs/brain.md, Map): the code files a note cites, and which
notes agents opened in the same step. Read-only; both degrade to "nothing" when a file cannot be read."""

from __future__ import annotations

import json
import logging
from collections import Counter
from itertools import combinations
from pathlib import Path

from . import brain_index
from .brain import Vault, split_frontmatter
from .runtime.paths import BRAIN_JSON
from .schemas import BrainMapTogether, BrainNote

log = logging.getLogger("mifal.brain_map")

TOGETHER_MAX = 2000  # pairs sent to the browser: the heaviest
_OPENED_MAX = 40  # a step that opened more notes than this says little about which belong together


def note_paths(vault: Vault, notes: list[BrainNote]) -> dict[str, list[str]]:
    """Note id → the code files its evidence cites (sorted, no line numbers, no duplicates)."""
    out: dict[str, list[str]] = {}
    for n in notes:
        try:
            text = (vault.path / n.path).read_text(encoding="utf-8")
        except OSError:
            continue
        meta, body = split_frontmatter(text)
        found = sorted({p for _item, p, _sym in brain_index._code_items(brain_index.evidence_of(meta, body))})  # noqa: SLF001
        if found:
            out[n.id] = found
    return out


def _step_dirs(runtime_root: Path) -> list[Path]:
    dirs: list[Path] = []
    for pattern in ("*/runs/*/steps/*", "*/runs/*/steps/*/agents/*"):
        dirs += [p for p in runtime_root.glob(pattern) if p.is_dir()]
    return sorted(dirs)


def together_pairs(runtime_root: Path, ids: set[str], limit: int = TOGETHER_MAX) -> list[BrainMapTogether]:
    """Pairs of notes (both in `ids`) opened in the same step, with the number of steps, heaviest first."""
    counts: Counter[tuple[str, str]] = Counter()
    for d in _step_dirs(runtime_root):
        try:
            data = json.loads((d / BRAIN_JSON).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        opened = data.get("opened") if isinstance(data, dict) else None
        if not isinstance(opened, list):
            continue
        mine = sorted({i for i in opened if isinstance(i, str) and i in ids})
        if len(mine) > _OPENED_MAX:
            continue
        counts.update(combinations(mine, 2))
    top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
    return [BrainMapTogether(a=a, b=b, weight=w) for (a, b), w in top]
