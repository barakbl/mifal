"""Live progress of a test step (issue #303): what a test runner reports in `MIFAL_PROGRESS_FILE`, read while the check
runs, kept in memory and sent over the run event stream. Nothing here is written to `run.json` or `events.jsonl`.

The file is one JSON object, replaced atomically by the runner (docs/phase2.md §7):
`{"phase": "server tests", "total": 2314, "done": 812, "failed": 1, "current": "tests/test_x.py::test_y",
"failures": ["..."], "updated_at": "..."}`; `total` may be null. Anything unreadable or malformed is ignored."""

from __future__ import annotations

import json
import os
import threading
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROGRESS_ENV = "MIFAL_PROGRESS_FILE"
PROGRESS_ROOT_ENV = "MIFAL_PROGRESS_ROOT"
PROGRESS_FILE = "progress.json"
POLL_S = 2.0
#: at most one event per step in this time
PUBLISH_S = 2.0
CURRENT_CAP = 200
FAILURES_CAP = 20
PHASE_CAP = 60
_PLUGIN_DIR = Path(__file__).with_name("progress_plugin")
PLUGIN_NAME = "mifal_progress"
VITEST_REPORTER = _PLUGIN_DIR / "mifal-vitest-reporter.mjs"
JEST_REPORTER = _PLUGIN_DIR / "mifal-jest-reporter.cjs"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _count(v: Any) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None


def _text(v: Any, cap: int) -> str | None:
    return v.replace("\n", " ")[:cap] if isinstance(v, str) and v else None


def sanitize(raw: Any) -> dict[str, Any] | None:
    """The fields of a progress object that mifal accepts, capped; None when `raw` is not a usable object."""
    if not isinstance(raw, dict):
        return None
    done, failed, total = _count(raw.get("done")), _count(raw.get("failed")), _count(raw.get("total"))
    if done is None and failed is None and total is None and not raw.get("phase"):
        return None
    failures = raw.get("failures")
    names = [t for f in failures if (t := _text(f, CURRENT_CAP))] if isinstance(failures, list) else []
    return {
        "phase": _text(raw.get("phase"), PHASE_CAP), "total": total, "done": done or 0, "failed": failed or 0,
        "current": _text(raw.get("current"), CURRENT_CAP), "failures": names[:FAILURES_CAP],
        "updated_at": _text(raw.get("updated_at"), 40),
    }


def read_file(path: Path) -> dict[str, Any] | None:
    """The sanitised content of a progress file; None when it is missing, unreadable or broken."""
    try:
        return sanitize(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def plugin_env(base: dict[str, str], progress_file: Path, root: Path) -> dict[str, str]:
    """The env that makes pytest report progress: `MIFAL_PROGRESS_FILE`/`_ROOT`, the plugin on `PYTHONPATH` and
    `-p mifal_progress` appended to the repo's own `PYTEST_ADDOPTS` (never replaced)."""
    out = {PROGRESS_ENV: str(progress_file), PROGRESS_ROOT_ENV: str(root)}
    own_path = base.get("PYTHONPATH") or os.environ.get("PYTHONPATH")  # the repo's env first, else mifal's own
    out["PYTHONPATH"] = os.pathsep.join([str(_PLUGIN_DIR)] + ([own_path] if own_path else []))
    opts = base.get("PYTEST_ADDOPTS") or os.environ.get("PYTEST_ADDOPTS", "")
    if f"-p {PLUGIN_NAME}" not in opts:
        out["PYTEST_ADDOPTS"] = f"{opts} -p {PLUGIN_NAME}".strip()
    return out


class Tracker:
    """The live state of one step: waiting for a slot, then running with whatever counts the runner reports."""

    def __init__(self, bus: Any, ticket: str, seq: int, step: str, redactor: Any = None, *, waiting: bool = False) -> None:
        self._bus, self._redactor = bus, redactor
        self._ids = (ticket, seq, step)
        self._lock = threading.Lock()
        self._published = 0.0
        self._last_sent: dict[str, Any] | None = None
        now = _now()
        self.data: dict[str, Any] = {
            "state": "waiting" if waiting else "running", "ahead": None, "phase": None, "total": None, "done": 0,
            "failed": 0, "current": None, "failures": [], "updated_at": None, "has_counts": False,
            "running_since": None if waiting else now, "last_move_at": now,
        }

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self.data)

    def on_queue(self, ahead: int | None) -> None:
        """Called by the slot queue: `ahead` checks in front of this one, None once it holds a slot."""
        with self._lock:
            if ahead is None:
                now = _now()
                self.data.update(state="running", ahead=None, running_since=now, last_move_at=now)
            else:
                self.data.update(state="waiting", ahead=ahead, running_since=None)
        self._publish(force=True)

    def on_progress(self, raw: dict[str, Any] | None) -> None:
        """Called every poll with the sanitised file content (None: nothing readable)."""
        if raw is None:
            return
        if self._redactor is not None:
            raw = self._redactor.obj(raw)
        with self._lock:
            before = (self.data["done"], self.data["failed"])
            self.data.update({**raw, "has_counts": True})
            if (self.data["done"], self.data["failed"]) != before:
                self.data["last_move_at"] = _now()
        self._publish()

    def _publish(self, force: bool = False) -> None:
        """One event at most every PUBLISH_S, only when something changed and someone listens."""
        try:
            bus = self._bus
            has = getattr(bus, "has_subscribers", None)
            if bus is None or (has is not None and not has()):
                return
            with self._lock:
                now = time.monotonic()
                snap = dict(self.data)
                if snap == self._last_sent or (not force and now - self._published < PUBLISH_S):
                    return
                self._last_sent, self._published = snap, now
            bus.progress(*self._ids, snap)
        except Exception:  # noqa: BLE001 - progress never breaks a run
            pass


_trackers: dict[tuple[str, str, int, str], Tracker] = {}
_lock = threading.Lock()


def begin(
    root: Path, ticket: str, seq: int, step: str, bus: Any, redactor: Any = None, *, waiting: bool = False,
) -> Tracker:
    t = Tracker(bus, ticket, seq, step, redactor, waiting=waiting)
    with _lock:
        _trackers[(str(root), ticket, seq, step)] = t
    return t


def finish(root: Path, ticket: str, seq: int, step: str) -> None:
    with _lock:
        _trackers.pop((str(root), ticket, seq, step), None)


def snapshots(root: Path, ticket: str, seq: int) -> dict[str, dict[str, Any]]:
    """step id -> state of every live step of a run."""
    with _lock:
        found = {k[3]: t for k, t in _trackers.items() if k[:3] == (str(root), ticket, seq)}
    return {step: t.snapshot() for step, t in found.items()}


def snapshot(root: Path, ticket: str, seq: int, step: str) -> dict[str, Any] | None:
    with _lock:
        t = _trackers.get((str(root), ticket, seq, step))
    return t.snapshot() if t is not None else None


def callbacks(t: Tracker) -> tuple[Callable[[dict[str, Any] | None], None], Callable[[int | None], None]]:
    return t.on_progress, t.on_queue


def for_run(root: Path, record: Any) -> dict[str, dict[str, Any]]:
    """Step id -> live state of the running test steps of a run, plus the merge stage's Tests step (`merge-tests`)."""
    live = snapshots(root, record.ticket, record.seq)
    running = {s.id for s in record.steps if s.status == "running" and s.node_type == "check" and s.check_kind == "test"}
    return {k: v for k, v in live.items() if k in running or k == "merge-tests"}
