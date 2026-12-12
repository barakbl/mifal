"""One harness per repo (R41) and the outside-service strategy (R42)."""

from __future__ import annotations

import re
from pathlib import Path

from .schemas import HarnessPlan, NetConfig, OutsideService, ServiceStrategy, SurfaceItem

MANIFEST = "harness.json"
_FAKE_FLAG = re.compile(r"""["']--fake["']""")


def harness_dir(root: Path, cfg: NetConfig) -> Path:
    return root / cfg.folder / "harness"


def plan_harness(root: Path, cfg: NetConfig) -> HarnessPlan:
    """`reuse` when the suite already holds a harness (a manifest in `<folder>/harness/`), else `build`: the first
    net that needs it builds it, every later net reuses it."""
    folder = f"{cfg.folder.rstrip('/')}/harness"
    if (harness_dir(root, cfg) / MANIFEST).is_file():
        return HarnessPlan(action="reuse", folder=folder, note="The repo already has a harness; this net reuses it.")
    return HarnessPlan(action="build", folder=folder, note="The first net also builds the harness; every later net reuses it.")


def has_fake_mode(root: Path, files: list[Path]) -> bool:
    for f in files:
        try:
            if f.stat().st_size < 400_000 and _FAKE_FLAG.search(f.read_text(encoding="utf-8", errors="ignore")):
                return True
        except OSError:
            continue
    return False


def pick_strategy(fake_mode: bool, proxiable: bool = True) -> ServiceStrategy:
    """The repo's own fake mode if it has one, else the record/replay proxy at the HTTP boundary, a hand-written
    fake only where an SDK cannot be proxied."""
    if fake_mode:
        return "repo_fake_mode"
    return "record_replay_proxy" if proxiable else "hand_written_fake"


def outside_services(surfaces: list[SurfaceItem], fake_mode: bool) -> list[OutsideService]:
    names = sorted({s.name for s in surfaces if s.kind == "outside_call"})
    return [OutsideService(name=n, strategy=pick_strategy(fake_mode)) for n in names]
