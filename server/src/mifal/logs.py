"""Structured server logs: one rotating JSON-lines file per repo (`<home>/logs/<repo-id>.log`) plus a global
`server.log` for records that belong to no repo (docs/logging.md).

A line is a JSON object: `ts` (ISO-8601 UTC), `level`, `logger`, `message`, `repo` (id or null) and, when an
exception was logged, `exc` (traceback text).
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Iterator

from .ids import entry_id
from .schemas import REPO_ID_RE

SERVER_LOG = "server"
MAX_BYTES = 5 * 1024 * 1024
BACKUPS = 5
DEFAULT_LIMIT = 200
MAX_LIMIT = 1000
ROOT_LOGGER = "mifal"
#: uvicorn's own loggers feed the same server log
EXTRA_LOGGERS = ("uvicorn.error", "uvicorn.access")

#: the repo whose work the current task / thread / request is doing (None: no repo)
current_repo: contextvars.ContextVar[str | None] = contextvars.ContextVar("mifal_current_repo", default=None)


@contextmanager
def repo_context(repo_id: str | None) -> Iterator[None]:
    token = current_repo.set(repo_id)
    try:
        yield
    finally:
        current_repo.reset(token)


#: `/api/repos/<id>/…` request paths name their repo
_REPO_PATH_RE = re.compile(r"^/api/repos/([^/?#]+)")


def _repo_of_access(record: logging.LogRecord) -> str | None:
    """The repo of a uvicorn access line (args: client, method, path, http version, status), from its URL."""
    args = record.args
    if record.name != "uvicorn.access" or not isinstance(args, tuple) or len(args) < 3:
        return None
    m = _REPO_PATH_RE.match(str(args[2]))
    return m.group(1) if m else None


#: a request slower than this keeps its access line, with its duration
ACCESS_SLOW_S = 1.0
_QUIET_METHODS = ("GET", "HEAD")
#: long-lived by design (the SSE stream): never "slow"
_LONG_LIVED_PATHS = ("/api/events",)

#: how long the current request took, set by the app's timing middleware before uvicorn logs the line
request_duration_s: contextvars.ContextVar[float | None] = contextvars.ContextVar("mifal_request_duration", default=None)


class AccessFilter(logging.Filter):
    """Keeps the access log useful: drops the line of a GET that ended 2xx/3xx unless it was slow (> ACCESS_SLOW_S).
    Writes, 4xx/5xx and slow requests stay, with their duration when it is known (`record.duration_s`)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if record.name != "uvicorn.access" or not isinstance(args, tuple) or len(args) < 5:
            return True
        method, path, status = str(args[1]), str(args[2]), args[4]
        duration = getattr(record, "duration_s", None)
        if duration is None:
            duration = request_duration_s.get()
        if isinstance(duration, (int, float)):
            record.duration_s = duration
        if not isinstance(status, int):
            return True
        if method in _QUIET_METHODS and status < 400:
            slow = isinstance(duration, (int, float)) and duration > ACCESS_SLOW_S
            if path.split("?", 1)[0] in _LONG_LIVED_PATHS:
                slow = False
            return slow
        return True


class RepoFilter(logging.Filter):
    """Stamps `record.repo`: a caller's `extra=`, else `current_repo`, else (request lines) the repo in the URL."""

    def filter(self, record: logging.LogRecord) -> bool:
        if getattr(record, "repo", None) is None:
            record.repo = current_repo.get() or _repo_of_access(record)
        return True


def _valid_repo(repo: Any) -> str | None:
    return repo if isinstance(repo, str) and REPO_ID_RE.match(repo) else None


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds")
        message = record.getMessage()
        duration = getattr(record, "duration_s", None)
        if record.name == "uvicorn.access" and isinstance(duration, (int, float)):
            message += f" ({round(duration * 1000)} ms)"
        repo = _valid_repo(getattr(record, "repo", None))
        entry: dict[str, Any] = {
            "id": entry_id("log", repo or "", ts, record.name, record.levelname, message),
            "ts": ts,
            "level": record.levelname,
            "logger": record.name,
            "message": message,
            "repo": repo,
        }
        refs = getattr(record, "refs", None)  # related entries (`kind:id`), e.g. the run event behind this line
        if isinstance(refs, list) and refs:
            entry["refs"] = [str(r) for r in refs]
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        elif record.exc_text:
            entry["exc"] = record.exc_text
        return json.dumps(entry, ensure_ascii=False)


class RepoRoutingHandler(logging.Handler):
    """Routes each record to `<dir>/<repo>.log` (valid repo id) or `<dir>/server.log`, one rotating file each."""

    def __init__(self, directory: Path, max_bytes: int = MAX_BYTES, backups: int = BACKUPS) -> None:
        super().__init__()
        self.directory = directory
        self.max_bytes = max_bytes
        self.backups = backups
        self._files: dict[str, RotatingFileHandler] = {}
        self._files_lock = threading.Lock()
        self.setFormatter(JsonFormatter())

    def _file(self, name: str) -> RotatingFileHandler:
        with self._files_lock:
            h = self._files.get(name)
            if h is None:
                self.directory.mkdir(parents=True, exist_ok=True)
                h = RotatingFileHandler(
                    self.directory / f"{name}.log", maxBytes=self.max_bytes, backupCount=self.backups, encoding="utf-8"
                )
                h.setFormatter(self.formatter)
                self._files[name] = h
            return h

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._file(_valid_repo(getattr(record, "repo", None)) or SERVER_LOG).handle(record)
        except Exception:  # noqa: BLE001 - logging must never break the caller
            self.handleError(record)

    def close(self) -> None:
        with self._files_lock:
            for h in self._files.values():
                h.close()
            self._files.clear()
        super().close()


_installed: tuple[RepoRoutingHandler, RepoFilter] | None = None
_setup_lock = threading.Lock()


def logs_dir(home: Path) -> Path:
    return Path(home) / "logs"


def setup(home: Path, *, max_bytes: int = MAX_BYTES, backups: int = BACKUPS) -> RepoRoutingHandler:
    """Install the routing handler on the `mifal` and uvicorn loggers. Idempotent: replaces any earlier install."""
    global _installed
    with _setup_lock:
        teardown()
        handler = RepoRoutingHandler(logs_dir(home), max_bytes, backups)
        flt = RepoFilter()
        handler.addFilter(flt)
        handler.addFilter(AccessFilter())
        for name in (ROOT_LOGGER, *EXTRA_LOGGERS):
            lg = logging.getLogger(name)
            lg.addHandler(handler)
        root = logging.getLogger(ROOT_LOGGER)
        if root.level in (logging.NOTSET, logging.WARNING):
            root.setLevel(logging.INFO)
        _installed = (handler, flt)
        return handler


def teardown() -> None:
    global _installed
    if _installed is None:
        return
    handler, _ = _installed
    for name in (ROOT_LOGGER, *EXTRA_LOGGERS):
        logging.getLogger(name).removeHandler(handler)
    handler.close()
    _installed = None


# -- reading -------------------------------------------------------------------------------------

LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}


def _files_newest_first(directory: Path, name: str) -> list[Path]:
    files = [directory / f"{name}.log"] + [directory / f"{name}.log.{i}" for i in range(1, BACKUPS + 20)]
    return [f for f in files if f.is_file()]


def read_logs(
    home: Path, repo: str | None, level: str | None = None, q: str | None = None, limit: int = DEFAULT_LIMIT,
    id: str | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Newest-first entries of a repo's log (`repo=None`: the server log), filtered by minimum level and a
    case-insensitive substring, or only the entry with this `id` (or one that references it). Returns `(entries, truncated)`; unparseable lines are skipped."""
    name = SERVER_LOG if repo is None else repo
    if repo is not None and not REPO_ID_RE.match(repo):
        return [], False
    limit = max(1, min(limit, MAX_LIMIT))
    min_level = LEVELS.get((level or "").upper(), 0)
    needle = (q or "").lower()
    out: list[dict[str, Any]] = []
    for path in _files_newest_first(logs_dir(home), name):
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if not isinstance(e, dict) or "message" not in e:
                continue
            if id and id != e.get("id") and not any(str(r).endswith(f":{id}") for r in e.get("refs") or []):
                continue
            if LEVELS.get(str(e.get("level", "")).upper(), 0) < min_level:
                continue
            if needle and needle not in f"{e.get('message', '')} {e.get('logger', '')} {e.get('exc', '')}".lower():
                continue
            if len(out) >= limit:
                return out, True
            out.append(e)
    return out, False
