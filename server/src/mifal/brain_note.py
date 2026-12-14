"""One note for the map's side panel: its text, usage, git history, links and re-check results (docs/brain.md,
Map side panel). Read-only: nothing here writes to the vault or the database."""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from . import brain, brain_index, brain_map
from .db import BrainRecheck
from .runtime import brain_usage
from .runtime.paths import BRAIN_JSON
from .schemas import (
    BrainMapLink, BrainNote, BrainNoteDetail, BrainNoteRecheck, BrainNoteRelated, BrainNoteUse, BrainNoteVersion,
)

USES_MAX = 50
VERSIONS_MAX = 20
DIFF_MAX = 20_000
LOG_MAX = 30
RELATED_MAX = 12
_HOW = ("shown", "inlined", "opened", "cited")


def valid_id(note_id: str) -> bool:
    """A vault-relative id without `..`, a leading slash or a backslash: nothing that could leave the vault."""
    return bool(note_id) and not note_id.startswith("/") and "\\" not in note_id and ".." not in note_id.split("/")


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def scan_uses(runtime_root: Path, note_id: str) -> tuple[list[BrainNoteUse], Counter[str]]:
    """One row per (step, list) that holds the note, newest first, and how often each other note shares an
    `opened` or `cited` list with it."""
    rows: list[tuple[float, BrainNoteUse]] = []
    together: Counter[str] = Counter()
    for d in brain_usage._step_dirs(runtime_root):  # noqa: SLF001
        stamp = d / BRAIN_JSON
        try:
            data = json.loads(stamp.read_text(encoding="utf-8"))
            mtime = stamp.stat().st_mtime
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        parts = d.relative_to(runtime_root).parts  # <ticket>/runs/<seq>/steps/<NN-name>[/agents/<x>]
        if len(parts) < 5:
            continue
        step = parts[4]
        role = step.split("-", 1)[1] if "-" in step and step.split("-", 1)[0].isdigit() else step
        for how in _HOW:
            items = [n for n in data.get(how) or [] if isinstance(n, str)]
            if note_id not in items:
                continue
            rows.append((mtime, BrainNoteUse(ticket=parts[0], run=parts[2], step=step, role=role, how=how, at=_iso(mtime))))
            if how in ("opened", "cited"):
                together.update(n for n in set(items) if n != note_id)
    rows.sort(key=lambda r: r[0], reverse=True)
    return [r[1] for r in rows[:USES_MAX]], together


def _history(vault: brain.Vault, rel: str) -> list[BrainNoteVersion]:
    out = vault.git("log", "--format=%h%x09%cI%x09%s", "-n", str(VERSIONS_MAX), "--follow", "--", rel, check=False)
    versions = []
    for line in out.splitlines():
        sha, _, rest = line.partition("\t")
        date, _, msg = rest.partition("\t")
        diff = vault.git("show", "--format=", "--no-renames", sha, "--", rel, check=False)
        versions.append(BrainNoteVersion(commit=sha, date=date, msg=msg, diff=diff[:DIFF_MAX]))
    return versions


def _log_lines(vault: brain.Vault, repo: str, note_id: str) -> list[str]:
    text = vault.read_note(f"repos/{repo}/log.md")
    stem = note_id.rsplit("/", 1)[-1]
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and (note_id in ln or stem in ln)]
    return lines[-LOG_MAX:]


def _rechecks(engine: Engine, note: BrainNote) -> list[BrainNoteRecheck]:
    with Session(engine) as s:
        rows = s.exec(select(BrainRecheck).where(BrainRecheck.note_id == note.id, BrainRecheck.done_at != None)  # noqa: E711
                      .order_by(BrainRecheck.done_at.desc())).all()  # type: ignore[union-attr]
    return [
        BrainNoteRecheck(
            date=r.done_at.isoformat() if r.done_at else "", result=r.answer, reason=r.reason,
            commit=note.confirmed_commit if r.answer == "confirmed" else None,
        ) for r in rows
    ]


def _related(notes: list[BrainNote], me: BrainNote, my_paths: list[str], vault: brain.Vault) -> tuple[list[BrainNoteRelated], list[BrainNoteRelated]]:
    mine_src = set(me.sources) | set(brain_index.sources_of(vault, me.id))
    same_source: list[BrainNoteRelated] = []
    same_paths: list[BrainNoteRelated] = []
    for n in notes:
        if n.id == me.id or not n.id.startswith("repos/") or n.id.endswith("/_hub"):
            continue
        shared_src = mine_src & (set(n.sources) | set(brain_index.sources_of(vault, n.id)))
        if shared_src:
            same_source.append(BrainNoteRelated(id=n.id, title=n.title, weight=len(shared_src), label=", ".join(sorted(shared_src))[:80]))
        if my_paths:
            meta, _ = brain.split_frontmatter(vault.read_note(n.path))
            shared = set(my_paths) & set(brain_index.paths_of(meta))
            if shared:
                same_paths.append(BrainNoteRelated(id=n.id, title=n.title, weight=len(shared), label=", ".join(sorted(shared))[:80]))
    key = lambda r: (-r.weight, r.id)  # noqa: E731
    return sorted(same_source, key=key)[:RELATED_MAX], sorted(same_paths, key=key)[:RELATED_MAX]


def detail(
    vault: brain.Vault, repo: str, note_id: str, with_use: Callable[[list[BrainNote]], list[BrainNote]],
    engine: Engine, runtime_root: Path,
) -> BrainNoteDetail | None:
    """The panel's data for `note_id`, or None when the vault has no such note (or it is not this repo's or a topic)."""
    if not valid_id(note_id) or not (note_id.startswith(f"repos/{repo}/") or note_id.startswith("topics/")):
        return None
    notes = brain_index.list_notes(vault)
    scoped = brain_index.list_notes(vault, repo)  # this repo's notes and the topics that name it, as the map does
    scoped_ids = {n.id for n in scoped}
    me = next((n for n in notes if n.id == note_id), None)
    if me is None:
        return None
    me = with_use([me])[0]
    meta, body = brain.split_frontmatter(vault.read_note(me.path))
    paths = brain_index.paths_of(meta)
    ids = {n.id for n in notes}
    pairs = list(dict.fromkeys(brain_index.list_links(vault, ids)))
    links_out = [BrainMapLink(src=s, dst=d, broken=d.startswith("?") or d not in ids) for s, d in pairs if s == note_id]
    links_in = [BrainMapLink(src=s, dst=d) for s, d in pairs if d == note_id and s in scoped_ids]
    uses, together = scan_uses(runtime_root, note_id)
    titles = {n.id: n.title for n in notes}
    source, same_paths = _related(scoped, me, paths, vault)
    pend = next((p.change for p in vault.pending(repo).notes if p.id == note_id), None)
    return BrainNoteDetail(
        note=brain_map._box(me),  # noqa: SLF001
        body_md=body.strip()[:200_000], why=brain._explain(meta.get("why")), solves=brain._explain(meta.get("solves")),  # noqa: SLF001
        trigger=brain._explain(meta.get("trigger"))[:20],  # noqa: SLF001
        evidence=brain_index.evidence_of(meta, body)[:20],
        runs=brain._runs_of(meta.get("runs")), paths=paths, pending=pend,  # noqa: SLF001
        uses=uses, history=_history(vault, me.path), log=_log_lines(vault, repo, note_id), rechecks=_rechecks(engine, me),
        links_out=links_out, links_in=links_in, broken=sorted({lk.dst for lk in links_out if lk.broken}),
        together=[BrainNoteRelated(id=i, title=titles.get(i, ""), weight=w, label=f"{w} step{'s' if w != 1 else ''}")
                  for i, w in sorted(together.items(), key=lambda kv: (-kv[1], kv[0])) if i in titles][:RELATED_MAX],
        same_source=source, same_paths=same_paths,
    )
