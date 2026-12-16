"""Scoping of brain notes by the code they cite (docs/brain.md, "Scoped pack")."""

from __future__ import annotations

import re

from . import brain_index
from .brain import Vault, make_note, split_frontmatter
from .config import Project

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


def scope_notes(project: Project, vault: Vault, repo: str, *, dry_run: bool = False) -> list[str]:
    """One-time pass (docs/brain.md, "Scoped pack"): give `paths` to the notes of `repo` that cite code, from their
    evidence and the files named in backticks in their text that exist in the repo. A note that already has `paths`,
    or cites no existing file, is left alone, so it can run again safely. The edits go to the pending branch (the
    normal approval diff). Returns the note paths changed. With `dry_run` nothing is written (no pending branch is
    made): the notes it would change are listed from the pending worktree when there is one, else from the merged vault."""
    changed: list[str] = []
    wt = vault.ensure_pending() if not dry_run else (vault.worktree if (vault.worktree / ".git").exists() else vault.path)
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
            changed.append(path.relative_to(wt).as_posix())
            if dry_run:
                continue
            meta["paths"] = globs
            path.write_text(make_note(meta, body), encoding="utf-8")
    if changed and not dry_run:
        vault.commit_pending(f"Scope {len(changed)} notes of {repo} by the code they cite (paths)")
    return changed
