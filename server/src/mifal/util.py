"""Small shared helpers."""

from __future__ import annotations

import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def iso(dt: datetime) -> str:
    """ISO 8601 UTC string; naive datetimes are assumed to be UTC."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def utc_now_iso() -> str:
    return iso(datetime.now(timezone.utc))


def mtime_iso(path: Path) -> str:
    return iso(datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc))


def atomic_write(path: Path, text: str) -> None:
    """Write via tmp file in the same directory + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
