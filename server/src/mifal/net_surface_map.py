"""The surface map of a net: each surface item with the scenario files that tag it and the surviving mutants."""

from __future__ import annotations

from pathlib import Path

from .net_surface import TAG
from .schemas import Mutant, SurfaceDetail, SurfaceItem, SurfaceMap


def _scenarios_by_id(root: Path, folder: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    base = root / folder
    if not base.is_dir():
        return out
    for f in sorted(base.rglob("*.spec.ts")):
        try:
            tags = set(TAG.findall(f.read_text(encoding="utf-8", errors="ignore")))
        except OSError:
            continue
        for tag in tags:
            out.setdefault(tag, []).append(f.relative_to(root).as_posix())
    return out


def build_surface_map(root: Path, folder: str, items: list[SurfaceItem], survivors: list[Mutant]) -> SurfaceMap:
    scenarios = _scenarios_by_id(root, folder)
    details = []
    for item in items:
        mine = [m for m in survivors if item.id in m.reached_by]
        details.append(SurfaceDetail(**item.model_dump(), scenarios=scenarios.get(item.id, []),
                                     reach=sorted({m.file for m in mine}), survivors=mine))
    return SurfaceMap(items=details)
