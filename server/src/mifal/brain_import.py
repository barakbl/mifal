"""Bring the notes of an older brain vault into the live one (docs/brain.md, section 1; issue #715).

Merged notes only. A note the live vault lacks (by path, then by title) is written to the live vault's *pending* branch,
so it goes through the normal approval diff; nothing is written to main and nothing is deleted from the old vault.
Session notes (`raw/sessions/`, untracked) are copied as they are so the librarian sees them."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from . import brain
from .brain import BrainError, Vault, make_note, split_frontmatter
from .vcs import git_safe

MOVED = "MOVED.md"
_SKIP_NAMES = frozenset({"_hub.md", "how-to-run.md"})
_NOTE_RE = re.compile(r"^(repos/[^/]+/[^/]+/.+|topics/[^/]+)\.md$")


@dataclass
class ImportResult:
    imported: list[str] = field(default_factory=list)
    #: path -> why it was left out (same path, same title, retired, refused)
    skipped: dict[str, str] = field(default_factory=dict)
    sessions: list[str] = field(default_factory=list)
    moved: bool = False  # MOVED.md was written into the old vault


def _norm(title: str) -> str:
    return " ".join(title.lower().split())


def _scope(rel: str) -> str:
    return brain._repo_of_path(rel) or "topics"  # noqa: SLF001


def _is_note(rel: str) -> bool:
    return bool(_NOTE_RE.match(rel)) and Path(rel).name not in _SKIP_NAMES and not brain.is_special(rel)


def _read_blobs(old: Path, names: list[str]) -> dict[str, str]:
    """The text of `main:<name>` for each name, from one `git cat-file --batch` process."""
    if not names:
        return {}
    proc = git_safe.run(
        ["git", "cat-file", "--batch"], cwd=old, input="".join(f"{brain.MAIN}:{n}\n" for n in names).encode(),
        capture_output=True, timeout=120, check=False,
    )
    out: dict[str, str] = {}
    data, pos = proc.stdout, 0
    for name in names:
        end = data.find(b"\n", pos)
        if end < 0:
            break
        header = data[pos:end].split()
        if len(header) != 3 or header[1] != b"blob":  # "<ref> missing"
            pos = end + 1
            continue
        size = int(header[2])
        out[name] = data[end + 1:end + 1 + size].decode("utf-8", errors="replace")
        pos = end + 1 + size + 1
    return out


def old_notes(old: Path) -> dict[str, str]:
    """The merged notes of the old vault: path -> text (`main` of its git repo, else the files on disk)."""
    vault = Vault(old)
    names: list[str] = []
    if (old / ".git").exists():
        names = vault.git("ls-tree", "-r", "--name-only", brain.MAIN, check=False).splitlines()
        if names:
            return _read_blobs(old, [n for n in names if _is_note(n)])
    for sub in ("repos", "topics"):
        for p in sorted((old / sub).rglob("*.md")) if (old / sub).is_dir() else []:
            rel = p.relative_to(old).as_posix()
            if _is_note(rel):
                names.append(rel)
    return {n: (old / n).read_text(encoding="utf-8", errors="replace") for n in names}


def _live_notes(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for sub in ("repos", "topics"):
        for p in sorted((root / sub).rglob("*.md")) if (root / sub).is_dir() else []:
            rel = p.relative_to(root).as_posix()
            if _is_note(rel):
                out[rel] = p.read_text(encoding="utf-8", errors="replace")
    return out


def refused_titles(live: Vault) -> set[str]:
    folder = live.path / "raw" / brain.RAW_KINDS["feedback"]
    overruled = live.overruled()  # a refusal of the judge that the owner let in anyway is no refusal
    out: set[str] = set()
    for p in folder.glob("*.md") if folder.is_dir() else []:
        try:
            meta, _ = split_frontmatter(p.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
        if meta.get("refused") is True and meta.get("note_title") and f"{brain.RAW_KINDS['feedback']}/{p.stem}" not in overruled:
            out.add(_norm(str(meta["note_title"])))
    return out


def _wanted(live: Vault, old: Path, with_pending: bool) -> tuple[dict[str, str], dict[str, str]]:
    """(notes to import: path -> text, skipped: path -> reason)."""
    have = _live_notes(live.path)
    if with_pending and (live.worktree / ".git").exists():
        have |= {k: v for k, v in _live_notes(live.worktree).items() if k not in have}
    paths = set(have)
    titles = {(_scope(p), _norm(brain._title_of(t, p))) for p, t in have.items()}  # noqa: SLF001
    refused = refused_titles(live)
    wanted: dict[str, str] = {}
    skipped: dict[str, str] = {}
    for rel, text in sorted(old_notes(old).items()):
        title = _norm(brain._title_of(text, rel))  # noqa: SLF001
        if rel in paths:
            skipped[rel] = "the live vault has this path"
        elif brain.is_retired(rel):
            skipped[rel] = "retired"
        elif title in refused:
            skipped[rel] = "its title was refused"
        elif (_scope(rel), title) in titles:
            skipped[rel] = "the live vault has a note with this title"
        else:
            wanted[rel] = text
            titles.add((_scope(rel), title))
    return wanted, skipped


def missing_notes(live: Path, old: Path) -> list[str]:
    """The merged notes of `old` that the merged `live` vault lacks (by path, then by title): what `import-vault` brings."""
    if not old.is_dir() or Path(live).resolve() == old.resolve():
        return []
    return sorted(_wanted(Vault(live), old, False)[0])


def has_notes(old: Path) -> bool:
    return old.is_dir() and bool(old_notes(old))


def _sourced(text: str, old: Path) -> str:
    meta, body = split_frontmatter(text)
    src = meta.get("sources")
    sources = [str(s) for s in src] if isinstance(src, list) else ([str(src)] if src else [])
    sources.append(f"imported from {old}")
    meta["sources"] = sources
    return make_note(meta, body)


def import_vault(live_path: Path, old: Path, dry_run: bool = False) -> ImportResult:
    old = old.expanduser().resolve()
    live = Vault(live_path)
    if not old.is_dir():
        raise BrainError(f"{old} is not a folder")
    if live.path.resolve() == old:
        raise BrainError(f"{old} is the live vault")
    if not has_notes(old):
        raise BrainError(f"{old} has no notes")
    res = ImportResult()
    sessions = sorted((old / "raw" / "sessions").glob("*.md")) if (old / "raw" / "sessions").is_dir() else []
    target = live.path / "raw" / "sessions"
    res.sessions = [f"raw/sessions/{p.name}" for p in sessions if not (target / p.name).exists()]
    if dry_run:
        res.imported = sorted(_wanted(live, old, True)[0]) if (live.path / ".git").exists() else sorted(old_notes(old))
        return res
    with live.lock:
        live.ensure()
        wanted, res.skipped = _wanted(live, old, True)
        if wanted:
            wt = live.ensure_pending()
            wanted, res.skipped = _wanted(live, old, True)  # the pending branch may just have caught up with main
            for rel, text in wanted.items():
                (wt / rel).parent.mkdir(parents=True, exist_ok=True)
                (wt / rel).write_text(_sourced(text, old), encoding="utf-8")
            live.commit_pending(f"Import {len(wanted)} notes from {old}")
        res.imported = sorted(wanted)
        brain._guard(live.path)  # noqa: SLF001
        target.mkdir(parents=True, exist_ok=True)
        for p in sessions:
            if f"raw/sessions/{p.name}" in res.sessions:
                (target / p.name).write_text(p.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
        if not wanted and not missing_notes(live.path, old):
            (old / MOVED).write_text(
                f"# Moved\n\nThe notes of this brain vault live in `{live.path}` now (issue #715). "
                "Nothing here is read any more; remove the `MIFAL_BRAIN_DIR` line that points here.\n",
                encoding="utf-8",
            )
            res.moved = True
    return res
