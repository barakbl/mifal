"""A repo created from nothing (#1019) has nothing to explore: its explorer run waits for the first merged PR.

`defer` leaves a marker under `.mifal/runtime/` (git-ignored); the merge stage calls `take` after a merge and starts
the explorer when it returns True. The marker is removed by `take`, so the explorer starts once.
"""

from __future__ import annotations

from .paths import RuntimePaths

MARKER = "explore-after-merge"


def defer(paths: RuntimePaths) -> None:
    paths.root.mkdir(parents=True, exist_ok=True)
    (paths.root / MARKER).write_text("1\n", encoding="utf-8")


def pending(paths: RuntimePaths) -> bool:
    return (paths.root / MARKER).exists()


def take(paths: RuntimePaths) -> bool:
    """True once when a marker was there (and removes it)."""
    try:
        (paths.root / MARKER).unlink()
    except FileNotFoundError:
        return False
    return True
