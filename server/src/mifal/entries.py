"""Find one log line, run event or trace entry by its ID (docs/logging.md "Entry IDs")."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import logs
from .ids import parse_ref
from .runtime.paths import AGENTS_DIR, TRACE_JSONL, RuntimePaths


def _scan(path: Path, id_: str) -> tuple[int, dict[str, Any]] | None:
    """(0-based line number, entry) of the line of `path` whose `id` is `id_`."""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for n, line in enumerate(fh):
                if id_ not in line:  # cheap pre-filter before parsing
                    continue
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if isinstance(e, dict) and e.get("id") == id_:
                    return n, e
    except OSError:
        return None
    return None


def _seqs(paths: RuntimePaths) -> list[tuple[str, int]]:
    return [(t, s) for t in paths.list_tickets() for s in paths.list_seqs(t)]


def find_entry(home: Path, repo: str, paths: RuntimePaths, ref: str) -> dict[str, Any] | None:
    """`{ref, kind, id, entry, where}` for a `kind:id` reference in one repo, or None. Raises ValueError on a bad ref.

    `where` locates it: log -> {file}; ev -> {ticket, seq, line}; tr -> {ticket, seq, step, agent?, line}."""
    kind, id_ = parse_ref(ref)
    base = {"ref": ref.strip(), "kind": kind, "id": id_}
    if kind == "log":
        for name in (repo, logs.SERVER_LOG):
            for path in logs._files_newest_first(logs.logs_dir(home), name):
                hit = _scan(path, id_)
                if hit:
                    return {**base, "entry": hit[1], "where": {"file": path.name}}
        return None
    for ticket, seq in _seqs(paths):
        if kind == "ev":
            hit = _scan(paths.events(ticket, seq), id_)
            if hit:
                return {**base, "entry": hit[1], "where": {"ticket": ticket, "seq": seq, "line": hit[0]}}
            continue
        steps_dir = paths.step_dir(ticket, seq, "x").parent
        if not steps_dir.is_dir():
            continue
        for step in sorted(p for p in steps_dir.iterdir() if p.is_dir()):
            files = [(None, step / TRACE_JSONL)]
            agents = step / AGENTS_DIR
            if agents.is_dir():
                files += [(int(a.name), a / TRACE_JSONL) for a in sorted(agents.iterdir()) if a.name.isdigit()]
            for agent, path in files:
                hit = _scan(path, id_)
                if hit:
                    where: dict[str, Any] = {"ticket": ticket, "seq": seq, "step": step.name, "line": hit[0]}
                    if agent is not None:
                        where["agent"] = agent
                    return {**base, "entry": hit[1], "where": where}
    return None
