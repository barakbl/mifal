"""Ownership lock and control-request files (docs/phase2.md §3, §5).

Exactly one process owns a project's runtime (`runtime/.lock`). Any other process is an observer; it asks the owner
to cancel / retry / explore by dropping `runtime/requests/<uuid>.json`, which the owner consumes on its next tick.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from ..util import atomic_write, iso
from .paths import RuntimePaths

log = logging.getLogger("mifal.runtime")


class LockInfo(BaseModel):
    pid: int
    host: str
    mode: Literal["ui", "headless"]
    started_at: str

    def describe(self) -> str:
        name = "mifal serve" if self.mode == "ui" else "mifal run"
        return f"{name} · pid {self.pid} · {self.host}"


def read_lock(paths: RuntimePaths) -> LockInfo | None:
    try:
        return LockInfo.model_validate_json(paths.lock.read_text(encoding="utf-8"))
    except (OSError, ValueError, ValidationError):
        return None


def _is_alive(info: LockInfo) -> bool:
    if info.host != socket.gethostname():
        return True  # cannot tell; never steal a lock held on another machine
    try:
        os.kill(info.pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def lock_is_alive(info: LockInfo) -> bool:
    """Whether the process holding a lock still runs (a lock on another host always counts as alive)."""
    return _is_alive(info)


def acquire_lock(paths: RuntimePaths, mode: Literal["ui", "headless"]) -> tuple[bool, LockInfo]:
    """Try to become the owner. Returns `(True, own info)` or `(False, info of the live owner)`."""
    mine = LockInfo(pid=os.getpid(), host=socket.gethostname(), mode=mode, started_at=iso(datetime.now(timezone.utc)))
    paths.lock.parent.mkdir(parents=True, exist_ok=True)
    unreadable_since: float | None = None
    for _ in range(50):
        try:
            fd = os.open(paths.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            current = read_lock(paths)
            if current is None:
                # either being written by another process right now, or garbage: give it a moment
                unreadable_since = unreadable_since or time.monotonic()
                if time.monotonic() - unreadable_since < 0.5:
                    time.sleep(0.02)
                    continue
            elif _is_alive(current):
                return False, current
            log.warning("taking over stale runtime lock %s", current.describe() if current else "(unreadable)")
            paths.lock.unlink(missing_ok=True)
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(mine.model_dump_json())
        return True, mine
    raise RuntimeError(f"could not acquire {paths.lock}")


def release_lock(paths: RuntimePaths, mine: LockInfo) -> None:
    current = read_lock(paths)
    if current is not None and current.pid == mine.pid and current.started_at == mine.started_at:
        paths.lock.unlink(missing_ok=True)


RequestAction = Literal["cancel", "retry", "explore", "answer", "close_review", "finish_design", "rerun_reviews", "close_failed", "accept_design", "recheck_design", "approve_deploy", "deploy_merged",
                       "rollback_now", "toggle_off", "retry_verify", "send_back", "answer_picks"]


class ControlRequest(BaseModel):
    id: str
    action: RequestAction
    number: int | None = None
    mode: Literal["scratch", "resume"] | None = None
    created_at: str
    #: phase 5: `answer` carries an AnswerReviewRequest, `close_review` a CloseReviewRequest (as JSON objects)
    payload: dict[str, Any] | None = None
    source: Literal["ui", "github", "manager"] | None = None
    author: str | None = None


def write_request(
    paths: RuntimePaths, action: RequestAction, number: int | None = None,
    mode: Literal["scratch", "resume"] | None = None, payload: dict[str, Any] | None = None,
    source: Literal["ui", "github", "manager"] | None = None, author: str | None = None,
) -> ControlRequest:
    req = ControlRequest(
        id=uuid.uuid4().hex, action=action, number=number, mode=mode, created_at=iso(datetime.now(timezone.utc)),
        payload=payload, source=source, author=author,
    )
    atomic_write(paths.requests_dir / f"{req.id}.json", req.model_dump_json())
    return req


def take_requests(paths: RuntimePaths) -> list[ControlRequest]:
    """Read and delete every pending request, oldest first. Unreadable files are dropped with a warning."""
    if not paths.requests_dir.is_dir():
        return []
    out: list[ControlRequest] = []
    for f in sorted(paths.requests_dir.glob("*.json")):
        try:
            out.append(ControlRequest.model_validate(json.loads(f.read_text(encoding="utf-8"))))
        except (OSError, ValueError, ValidationError):
            log.warning("dropping unreadable control request %s", f.name)
        f.unlink(missing_ok=True)
    return sorted(out, key=lambda r: r.created_at)
