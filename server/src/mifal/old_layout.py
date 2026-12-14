"""Refuse a repo whose state folder still has the old layout (docs/history.md).

The migrations that converted it were removed in #265. This check only reads: nothing is deleted or rewritten.
"""

from __future__ import annotations

from pathlib import Path

#: the last commit on main that still has the migrations (the one before #265)
LAST_MIGRATING_COMMIT = "ed9dd93"


def _has_entries(folder: Path, pattern: str = "*") -> bool:
    try:
        return folder.is_dir() and any(folder.glob(pattern))
    except OSError:
        return False


def old_layout_problem(project_root: Path | str) -> str | None:
    """One sentence when `<repo>/.mifal` still has a `factories/` folder or old Knowledge inbox items, else None."""
    state = Path(project_root) / ".mifal"
    if _has_entries(state / "factories"):
        what = "the old factories folder"
    elif _has_entries(state / "knowledge" / "items", "*.json"):
        what = "items in the old Knowledge inbox"
    else:
        return None
    # The web matches "can no longer migrate it" to show the old-layout page (OLD_LAYOUT_MARKER in
    # web/src/app/RepoLayout.tsx, pinned by RepoLayout.test.tsx): keep that phrase when rewording.
    return (
        f"This repo still has {what}, and this mifal can no longer migrate it: in your mifal clone, run "
        f"`git checkout {LAST_MIGRATING_COMMIT}`, start mifal once so it migrates this repo, then check out your "
        "usual branch again. Nothing was changed."
    )
