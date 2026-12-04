"""pytest plugin that records the tests an agent runs, with the code they ran on (issue #395, docs/repo-knowledge.md).

Loaded by mifal through the environment (`PYTHONPATH` and `PYTEST_ADDOPTS=-p mifal_agent_tests`) in the Coder's and
Repair's sessions, never from a repo file. For every pytest session started in the worktree it writes
`$MIFAL_AGENT_TESTS_DIR/<n>.json`: the tree hash of the worktree at the start and at the end of the session, the
command, and per test file the passed, failed, skipped, errored and deselected counts. The tree hash is `git add -A` to a
temporary index and `git write-tree`, so the real index is never touched and uncommitted changes count.

Standard library only. It writes nothing outside `MIFAL_AGENT_TESTS_DIR` (the temporary index lives there too, and is
removed), runs on the controller only (under pytest-xdist the workers do nothing) and fails open: every error is
swallowed, pytest runs as if the plugin were not there, and nothing is recorded."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timezone

DIR_ENV = "MIFAL_AGENT_TESTS_DIR"
ROOT_ENV = "MIFAL_AGENT_TESTS_ROOT"
_SELECTED_CAP = 2000
#: options that make a run cover only a part of the files it names
_FILTER_OPTS = ("-k", "-m", "--deselect", "--lf", "--last-failed", "--ff", "--sw", "--stepwise", "--sw-skip",
                "--co", "--collect-only", "--nf", "--new-first", "--sw-reset", "--stepwise-skip")
_GIT_TIMEOUT_S = 60


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def tree_hash(root, scratch):
    """The tree hash of the worktree at `root`, built in a temporary index file in `scratch`; None when git fails."""
    tmp = os.path.join(scratch, ".index-%d" % os.getpid())
    try:
        path = subprocess.run(["git", "rev-parse", "--git-path", "index"], cwd=root, capture_output=True, text=True,
                              timeout=_GIT_TIMEOUT_S, check=True).stdout.strip()
        real = path if os.path.isabs(path) else os.path.join(root, path)
        if os.path.isfile(real):
            shutil.copyfile(real, tmp)
        env = {**os.environ, "GIT_INDEX_FILE": tmp, "GIT_TERMINAL_PROMPT": "0"}
        subprocess.run(["git", "add", "-A"], cwd=root, env=env, capture_output=True, timeout=_GIT_TIMEOUT_S, check=True)
        out = subprocess.run(["git", "write-tree"], cwd=root, env=env, capture_output=True, text=True,
                             timeout=_GIT_TIMEOUT_S, check=True).stdout.strip()
        return out or None
    except Exception:  # noqa: BLE001
        return None
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _under(path, root):
    try:
        return os.path.commonpath([os.path.realpath(path), os.path.realpath(root)]) == os.path.realpath(root)
    except ValueError:
        return False


def _filtered(args):
    """Whether the command line selects a part of what it names (a keyword, a marker, a node id, a stop on failure)."""
    for a in args:
        a = str(a)
        if "::" in a or a.split("=", 1)[0] in _FILTER_OPTS:
            return True
        if a.startswith(("-k", "-m")) and len(a) > 2 and not a.startswith("--"):
            return True
        if a in ("-x", "--exitfirst") or a.startswith("--maxfail"):
            return True
    return False


class _Recorder:
    def __init__(self, dir_, root):
        self.dir, self.root = dir_, root
        self.files = {}
        self.selected = []
        self.tree_start = None
        self.started_at = None
        self.rel = "."
        self.args = []
        self.active = False

    def _file(self, nodeid):
        name = nodeid.split("::", 1)[0]
        if self.rel not in (".", ""):
            name = self.rel + "/" + name
        return self.files.setdefault(name, {"passed": 0, "failed": 0, "skipped": 0, "errors": 0, "deselected": 0})

    def pytest_sessionstart(self, session):
        try:
            config = session.config
            if os.environ.get("PYTEST_XDIST_WORKER") or hasattr(config, "workerinput"):
                return
            if not _under(str(config.rootpath), self.root):
                return
            os.makedirs(self.dir, exist_ok=True)
            self.rel = os.path.relpath(os.path.realpath(str(config.rootpath)), os.path.realpath(self.root)).replace(
                os.sep, "/")
            self.args = [str(a) for a in config.invocation_params.args]
            self.started_at = _now()
            self.tree_start = tree_hash(self.root, self.dir)
            self.active = self.tree_start is not None
        except Exception:  # noqa: BLE001
            self.active = False

    def pytest_collection_finish(self, session):
        try:
            if self.active:
                self.selected = [i.nodeid for i in session.items][:_SELECTED_CAP]
        except Exception:  # noqa: BLE001
            pass

    def pytest_deselected(self, items):
        try:
            if self.active:
                for item in items:
                    self._file(item.nodeid)["deselected"] += 1
        except Exception:  # noqa: BLE001
            pass

    def pytest_runtest_logreport(self, report):
        try:
            if not self.active:
                return
            f = self._file(report.nodeid)
            if report.when == "call":
                key = {"passed": "passed", "failed": "failed", "skipped": "skipped"}.get(report.outcome)
            elif report.outcome == "failed":
                key = "errors"  # a setup or teardown failure
            elif report.outcome == "skipped" and report.when == "setup":
                key = "skipped"
            else:
                key = None
            if key:
                f[key] += 1
        except Exception:  # noqa: BLE001
            pass

    def pytest_sessionfinish(self, session, exitstatus):
        try:
            if not self.active:
                return
            self.active = False
            tree_end = tree_hash(self.root, self.dir)
            if tree_end is None:
                return
            data = {
                "version": 1, "tree_start": self.tree_start, "tree_end": tree_end,
                "unstable": self.tree_start != tree_end,
                "command": " ".join(["pytest", *self.args]), "args": self.args,
                "partial": _filtered(self.args), "stopped": bool(getattr(session, "shouldstop", False)
                                                                 or getattr(session, "shouldfail", False)),
                "exitstatus": int(exitstatus), "rootdir": self.rel, "selected": self.selected,
                "files": self.files, "started_at": self.started_at, "ended_at": _now(),
            }
            self._write(data)
        except Exception:  # noqa: BLE001
            pass

    def _write(self, data):
        """`<n>.json`, `n` the next free number: reserved with an exclusive create, so parallel sessions never collide,
        then replaced atomically with the content."""
        for n in range(1, 10_000):
            path = os.path.join(self.dir, "%d.json" % n)
            try:
                os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            except FileExistsError:
                continue
            tmp = path + ".tmp"
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f)
                os.replace(tmp, path)
            except Exception:  # noqa: BLE001
                for p in (tmp, path):
                    try:
                        os.remove(p)
                    except OSError:
                        pass
            return


def pytest_configure(config):
    try:
        dir_, root = os.environ.get(DIR_ENV), os.environ.get(ROOT_ENV)
        if dir_ and root and not os.environ.get("PYTEST_XDIST_WORKER") and not hasattr(config, "workerinput"):
            config.pluginmanager.register(_Recorder(dir_, root), "mifal-agent-tests-recorder")
    except Exception:  # noqa: BLE001
        pass
