"""Live `trace.jsonl` writer (redacting, blob-truncating) and its tolerant reader (docs/phase2.md §3)."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import IO

from ..ids import entry_id, make_ref
from ..schemas import TraceEntry
from ..util import atomic_write
from .paths import BLOBS_DIR, TRACE_JSONL
from .redact import Redactor

BLOB_THRESHOLD = 32 * 1024
KEEP_CHARS = 2 * 1024


class TraceWriter:
    """Append-only trace of one agent step. Usable directly as a `ports.TraceSink` via `sink`."""

    def __init__(
        self, step_dir: Path, redactor: Redactor, on_line: Callable[[int], None] | None = None,
        start: int = 0,
    ) -> None:
        self._dir = step_dir
        self._redactor = redactor
        self._on_line = on_line
        self._lock = threading.Lock()
        self._lines = start  # a later call on the same step continues the file's seq
        self._fh: IO[str] | None = None
        self._tool_ids: dict[str, str] = {}  # tool_use_id -> trace entry id of that tool_use

    @property
    def lines(self) -> int:
        return self._lines

    def sink(self, entry: TraceEntry) -> None:
        with self._lock:
            seq = self._lines
            update: dict[str, object] = {"seq": seq}
            if not entry.ts:
                update["ts"] = datetime.now(timezone.utc).isoformat()
            e = entry.model_copy(update=update)
            e = self._redact(e)
            if e.kind == "tool_result" and e.text and len(e.text.encode("utf-8")) > BLOB_THRESHOLD:
                e = self._to_blob(e)
            e = self._identify(e)
            fh = self._open()
            fh.write(e.model_dump_json(exclude_none=True) + "\n")
            fh.flush()
            self._lines += 1
            total = self._lines
        if self._on_line is not None:
            self._on_line(total)

    def _identify(self, e: TraceEntry) -> TraceEntry:
        """Give the (redacted) entry its ID, and link a tool_result to the tool_use it answers."""
        id_ = entry_id("tr", self._dir, e.seq, e.kind, e.tool_use_id or "", e.text or "", e.ts)
        update: dict[str, object] = {"id": id_}
        if e.kind == "tool_use" and e.tool_use_id:
            self._tool_ids[e.tool_use_id] = id_
        elif e.kind == "tool_result" and e.tool_use_id in self._tool_ids:
            update["refs"] = [make_ref("tr", self._tool_ids[e.tool_use_id])]
        return e.model_copy(update=update)

    def close(self) -> None:
        with self._lock:
            if self._fh is not None:
                self._fh.close()
                self._fh = None

    def _open(self) -> IO[str]:
        if self._fh is None:
            self._dir.mkdir(parents=True, exist_ok=True)
            self._fh = open(self._dir / TRACE_JSONL, "a", encoding="utf-8")
        return self._fh

    def _redact(self, e: TraceEntry) -> TraceEntry:
        r = self._redactor
        return e.model_copy(update={
            "text": r.text(e.text) if e.text else e.text,
            "input": r.obj(e.input) if e.input else e.input,
            "data": r.obj(e.data) if e.data else e.data,
        })

    def _to_blob(self, e: TraceEntry) -> TraceEntry:
        assert e.text is not None
        rel = f"{BLOBS_DIR}/{e.seq}.txt"
        atomic_write(self._dir / rel, e.text)
        return e.model_copy(update={
            "text": e.text[:KEEP_CHARS], "truncated": True, "blob": rel, "bytes": len(e.text.encode("utf-8")),
        })


def read_trace(path: Path, offset: int = 0, limit: int = 500) -> tuple[list[TraceEntry], int]:
    """Entries `[offset, offset + limit)` and the next offset. A partial last line is left for the next call."""
    entries: list[TraceEntry] = []
    consumed = 0
    try:
        fh = open(path, "r", encoding="utf-8")
    except FileNotFoundError:
        return [], offset
    with fh:
        for i, line in enumerate(fh):
            if i < offset:
                continue
            if len(entries) >= limit:
                break
            try:
                entries.append(TraceEntry.model_validate(json.loads(line)))
            except ValueError:
                if line.endswith("\n"):  # complete but corrupt: skip it
                    consumed += 1
                    continue
                break  # partial last line, still being written
            consumed += 1
    return entries, offset + consumed


def last_trace_ref(path: Path) -> str | None:
    """`tr:<id>` of the last complete entry of a trace file (None: no file, empty, or written before IDs)."""
    try:
        tail = path.read_text(encoding="utf-8", errors="replace")  # whole file: a last line may exceed any tail window
    except OSError:
        return None
    for line in reversed(tail.splitlines()):
        try:
            id_ = json.loads(line).get("id")
        except (ValueError, AttributeError):
            continue
        return make_ref("tr", id_) if isinstance(id_, str) else None
    return None
