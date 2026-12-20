"""Which brain notes a step was shown, opened and cited (docs/brain.md §11).

Pure detection on a step's `trace.jsonl`, the per-step `brain.json`, and the per-note counters of the repo database
(`brain_note_use`). The counters are derived data: `rebuild` recomputes them from the step folders alone.
"""

from __future__ import annotations

import json
import logging
import re
import shlex
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, delete, select

from ..db import BrainNoteUse, utcnow
from .paths import BRAIN_JSON, OUTPUT_MD, TRACE_JSONL

log = logging.getLogger("mifal.brain_usage")

#: the reasons that count a delivery as relevant (the note matched the failure or the step's files)
RELEVANT_REASONS = ("failure", "paths")

_PREFIX_WORDS = {"uv", "run", "env", "time", "nohup", "sudo", "exec"}
_READERS = {"cat", "head", "tail", "less", "more", "sed", "bat", "nl", "awk"}
_SEPARATORS = {"&&", "||", ";", "|", "&", "(", ")", ";;", "|&"}
_LINK_RE = re.compile(r"\[\[([^\]|#]+)(?:[#|][^\]]*)?\]\]")
_PATH_RE = re.compile(r"[\w./@+-]+\.md")
_SKIP_TOP = {".git", ".pending", "raw"}


def trace_entries(trace: Path) -> list[dict[str, Any]]:
    """The tool_use entries of a trace; a missing, unreadable or partly broken trace gives what could be read."""
    try:
        lines = trace.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if isinstance(e, dict) and e.get("kind") == "tool_use" and isinstance(e.get("input"), dict):
            out.append(e)
    return out


def _segments(command: str) -> list[list[str]]:
    """The commands of a command line: shell words, split at `&&`, `;`, `|`, `(` and the like."""
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        tokens = command.split()
    segs: list[list[str]] = [[]]
    for t in tokens:
        if t in _SEPARATORS or (t and set(t) <= set("&|;()")):
            segs.append([])
        elif t == "$":
            continue
        else:
            segs[-1].append(t)
    return [s for s in segs if s]


def _is_search_segment(seg: list[str]) -> bool:
    i = 0
    while i < len(seg) and (seg[i] in _PREFIX_WORDS or re.fullmatch(r"\w+=.*", seg[i])):
        i += 1
    seg = seg[i:]
    if len(seg) < 3:
        return False
    first = Path(seg[0]).name
    if first == "mifal":
        return seg[1:3] == ["brain", "search"]
    if re.fullmatch(r"python[\d.]*", first):
        return seg[1:5] == ["-m", "mifal", "brain", "search"]
    return False


def is_search(entry: dict[str, Any]) -> bool:
    """A real brain search: a Bash command line that runs `mifal brain search` (or `python -m mifal brain search`).
    A tool input that only contains those words (an Edit, a grep, an echo) is not one."""
    if entry.get("kind") != "tool_use" or entry.get("tool") != "Bash" or not isinstance(entry.get("input"), dict):
        return False
    command = entry["input"].get("command")
    return isinstance(command, str) and any(_is_search_segment(s) for s in _segments(command))


def _forms(vault: Path) -> list[str]:
    forms = {str(vault)}
    try:
        forms.add(str(vault.resolve()))
    except OSError:
        pass
    return sorted(forms, key=len, reverse=True)


def note_id_of(path: str, vault: Path) -> str | None:
    """The note id (vault-relative path without `.md`) of a file path inside the vault; None for anything else
    (outside the vault, not markdown, raw entries, git internals)."""
    for f in _forms(vault):
        if path.startswith(f + "/"):
            rel = path[len(f) + 1:]
            parts = Path(rel).parts
            if rel.endswith(".md") and parts and parts[0] not in _SKIP_TOP and ".." not in parts:
                return rel[:-3]
    return None


def opened_notes(entries: list[dict[str, Any]], vault: Path) -> list[str]:
    """Note ids the agent read: a Read of a vault file, or a Bash command that prints one. Deduped, in order."""
    out: list[str] = []

    def add(path: str) -> None:
        nid = note_id_of(path, vault)
        if nid and nid not in out:
            out.append(nid)

    for e in entries:
        inp = e["input"]
        if e.get("tool") == "Read":
            for key in ("file_path", "path"):
                if isinstance(inp.get(key), str):
                    add(inp[key])
        elif e.get("tool") == "Bash" and isinstance(inp.get("command"), str):
            for seg in _segments(inp["command"]):
                if Path(seg[0]).name in _READERS:
                    for tok in seg[1:]:
                        add(tok)
    return out


def count_searches(entries: list[dict[str, Any]]) -> int:
    return sum(1 for e in entries if is_search(e))


def cited_notes(text: str, vault: Path) -> list[str]:
    """Notes named in a final output as `[[id]]` or by their vault-relative path; only notes that exist."""
    found: list[str] = []
    candidates = [m.strip() for m in _LINK_RE.findall(text)]
    candidates += [m.removesuffix(".md") for m in _PATH_RE.findall(text)]
    for c in candidates:
        c = c.lstrip("./")
        for f in _forms(vault):
            if c.startswith(f.lstrip("/") + "/"):
                c = c[len(f.lstrip("/")) + 1:]
        if not c or c in found or Path(c).parts[:1] and Path(c).parts[0] in _SKIP_TOP:
            continue
        if (vault / f"{c}.md").is_file():
            found.append(c)
    return found


def menu_ids(menu: str) -> list[str]:
    """The note ids of a prompt's note menu (`- [[id]] (type): summary` lines), in order."""
    out: list[str] = []
    for line in menu.splitlines():
        m = _LINK_RE.search(line)
        if line.lstrip().startswith("- ") and m and m.group(1) not in out:
            out.append(m.group(1))
    return out


def build(
    vault: Path, trace: Path, output_text: str, shown: list[str], inlined: list[str], injected: list[str] | None = None,
    *, reasons: dict[str, str] | None = None, pack_bytes: int | None = None,
) -> dict[str, Any]:
    entries = trace_entries(trace)
    data: dict[str, Any] = {
        "shown": list(dict.fromkeys(shown)), "inlined": list(dict.fromkeys(inlined)),
        "opened": opened_notes(entries, vault), "cited": cited_notes(output_text, vault),
        "searches": count_searches(entries),
    }
    if injected:  # toggle `mifal-260-brain-pack`: the notes put in the prompt in full
        data["injected"] = list(dict.fromkeys(injected))
        picked = {n: r for n, r in (reasons or {}).items() if n in data["injected"]}
        if picked:  # why each note was picked: failure | paths | text | filler (docs/brain.md §11)
            data["reasons"] = picked
        if pack_bytes:
            data["bytes"] = int(pack_bytes)
    return data


def _bump(rows: dict[str, BrainNoteUse], nid: str) -> BrainNoteUse:
    if nid not in rows:
        rows[nid] = BrainNoteUse(note_id=nid)
    return rows[nid]


def _add(rows: dict[str, BrainNoteUse], data: dict[str, Any], ts: datetime) -> None:
    for field in ("shown", "inlined", "opened", "cited"):
        for nid in data.get(field) or []:
            if not isinstance(nid, str):
                continue
            row = _bump(rows, nid)
            setattr(row, field, getattr(row, field) + 1)
            if field != "shown" and (row.last_used is None or ts > row.last_used):
                row.last_used = ts
    reasons = data.get("reasons") if isinstance(data.get("reasons"), dict) else {}
    for nid in data.get("injected") or []:
        if not isinstance(nid, str):
            continue
        row = _bump(rows, nid)
        row.delivered += 1
        if row.last_delivered is None or ts > row.last_delivered:
            row.last_delivered = ts
        if reasons.get(nid) in RELEVANT_REASONS:
            row.relevant += 1
            if row.last_relevant is None or ts > row.last_relevant:
                row.last_relevant = ts


_LOCK = threading.Lock()  # `apply` and `rebuild` must not interleave: a rebuild would drop a step counted meanwhile


def apply(engine: Engine, data: dict[str, Any], ts: datetime | None = None) -> None:
    """Add one finished step's `brain.json` to the counters (+1 per note and list)."""
    ts = ts or utcnow()
    ids = {n for f in ("shown", "inlined", "opened", "cited", "injected") for n in data.get(f) or [] if isinstance(n, str)}
    if not ids:
        return
    with _LOCK, Session(engine) as s:
        rows = {r.note_id: r for r in s.exec(select(BrainNoteUse).where(BrainNoteUse.note_id.in_(ids))).all()}  # type: ignore[attr-defined]
        _add(rows, data, ts)
        for r in rows.values():
            s.add(r)
        s.commit()


def _step_dirs(runtime_root: Path) -> list[Path]:
    dirs: list[Path] = []
    for pattern in ("*/runs/*/steps/*", "*/runs/*/steps/*/agents/*"):
        dirs += [p for p in runtime_root.glob(pattern) if p.is_dir()]
    return sorted(dirs)


def rebuild(engine: Engine, runtime_root: Path, vault: Path | None, *, dry_run: bool = False) -> int:
    """Recompute every counter from the step folders: their `brain.json`, and for a step with only a trace the notes
    opened (from the trace) and cited (from output.md). Returns the number of steps counted. With `dry_run` the
    counters are not written."""
    rows: dict[str, BrainNoteUse] = {}
    steps = 0
    for d in _step_dirs(runtime_root):
        data: dict[str, Any] | None = None
        stamp = d / BRAIN_JSON
        try:
            loaded = json.loads(stamp.read_text(encoding="utf-8"))
            data = loaded if isinstance(loaded, dict) else None
        except (OSError, ValueError):
            data = None
        if data is None:
            stamp = d / TRACE_JSONL
            if vault is None or not stamp.is_file():
                continue
            try:
                text = (d / OUTPUT_MD).read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            data = build(vault, stamp, text, [], [])
            if not data["opened"] and not data["cited"]:
                continue
        try:
            ts = datetime.fromtimestamp(stamp.stat().st_mtime, tz=timezone.utc)
        except OSError:
            ts = utcnow()
        _add(rows, data, ts)
        steps += 1
    if dry_run:
        return steps
    with _LOCK, Session(engine) as s:
        s.exec(delete(BrainNoteUse))  # type: ignore[call-overload]
        for r in rows.values():
            s.add(r)
        s.commit()
    return steps


def counters(engine: Engine) -> dict[str, BrainNoteUse]:
    with Session(engine) as s:
        return {r.note_id: r for r in s.exec(select(BrainNoteUse)).all()}
