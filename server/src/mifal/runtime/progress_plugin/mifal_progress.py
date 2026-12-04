"""pytest plugin that reports live progress to `MIFAL_PROGRESS_FILE` (issue #303, docs/phase2.md §7).

Loaded by mifal through the environment (`PYTHONPATH` and `PYTEST_ADDOPTS=-p mifal_progress`), never from a repo file.
Standard library only. It runs on the controller (under pytest-xdist the workers do nothing), counts a test once (a
rerun is not counted twice) and swallows every error: it must never fail or slow a test run."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone

import pytest

_THROTTLE_S = 0.5
_FAILURES_CAP = 20


class _Progress:
    def __init__(self, path, phase):
        self.path, self.phase = path, phase
        self.total = None
        self.done = set()
        self.failed = []  # node ids in the order they failed
        self.current = None
        self._written = 0.0

    def write(self, force=False):
        now = time.monotonic()
        if not force and now - self._written < _THROTTLE_S:
            return
        self._written = now
        data = {
            "phase": self.phase, "total": self.total, "done": len(self.done), "failed": len(self.failed),
            "current": self.current, "failures": self.failed[:_FAILURES_CAP],
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, self.path)

    def safe_write(self, force=False):
        try:
            self.write(force)
        except Exception:  # noqa: BLE001
            pass


def _phase(config):
    root = os.environ.get("MIFAL_PROGRESS_ROOT")
    try:
        rel = os.path.relpath(str(config.rootpath), root) if root else "."
    except Exception:  # noqa: BLE001
        rel = "."
    name = os.path.basename(rel) if rel not in (".", "") and not rel.startswith("..") else ""
    return (name + " tests") if name else "tests"


class _Plugin:
    def __init__(self, progress):
        self.p = progress

    def pytest_collection_finish(self, session):
        try:
            if session.items:
                self.p.total = len(session.items)
            self.p.safe_write(force=True)
        except Exception:  # noqa: BLE001
            pass

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, node, ids):
        try:
            self.p.total = max(self.p.total or 0, len(ids))
            self.p.safe_write(force=True)
        except Exception:  # noqa: BLE001
            pass

    def pytest_runtest_logstart(self, nodeid, location):
        try:
            self.p.current = nodeid
            self.p.safe_write()
        except Exception:  # noqa: BLE001
            pass

    def pytest_runtest_logreport(self, report):
        try:
            if report.outcome == "rerun":  # pytest-rerunfailures: the test runs again, it is not finished
                return
            nodeid = report.nodeid
            finished = report.when == "call" or (report.when == "setup" and report.outcome != "passed") or (
                report.when == "teardown" and report.failed)
            if not finished:
                return
            self.p.done.add(nodeid)
            if report.failed:
                if nodeid not in self.p.failed:
                    self.p.failed.append(nodeid)
            elif report.when == "call" and nodeid in self.p.failed:  # failed in an earlier attempt, passed now
                self.p.failed.remove(nodeid)
            self.p.safe_write()
        except Exception:  # noqa: BLE001
            pass

    def pytest_sessionfinish(self, session, exitstatus):
        try:
            self.p.current = None
            self.p.safe_write(force=True)
        except Exception:  # noqa: BLE001
            pass


def pytest_configure(config):
    try:
        path = os.environ.get("MIFAL_PROGRESS_FILE")
        if not path or hasattr(config, "workerinput"):  # no file, or an xdist worker: the controller reports
            return
        config.pluginmanager.register(_Plugin(_Progress(path, _phase(config))), "mifal-progress-reporter")
    except Exception:  # noqa: BLE001
        pass
