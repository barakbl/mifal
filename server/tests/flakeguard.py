"""Two guards against flaky tests, loaded by `conftest.py` (docs/flaky-tests.md).

1. The failure text of a retried attempt. With `--reruns N` pytest-rerunfailures writes a bare `<testcase>` for every
   attempt but the last, so a test that failed and then passed leaves no message in the JUnit report. The hook below
   appends `{nodeid, when, longrepr}` (the last 4,000 characters) of every `rerun` report to `rerun-text.jsonl` next to the
   JUnit report (`--rerun-text FILE` overrides); CI uploads it and mifal attaches it to the flake's registry row.
2. No leaks between tests. A test that leaves an asyncio task, or one of mifal's threads (`mifal-*`, `run-*`), running
   fails with its name instead of breaking the next test that runs on the same worker. `@pytest.mark.leaks_ok` opts out."""

from __future__ import annotations

import asyncio
import asyncio.base_events
import json
import os
import threading
import time
import weakref
from pathlib import Path

import pytest

RERUN_TEXT_FILE = "rerun-text.jsonl"
RERUN_TEXT_CAP = 4000
THREAD_PREFIXES = ("mifal-", "run-")
THREAD_GRACE_S = 2.0  # a thread that was told to stop needs a moment to exit

_CONFIG: list[pytest.Config] = []  # `pytest_runtest_logreport` gets no `config`
_BEFORE = pytest.StashKey[tuple[set, set]]()


# ---- the text of a retried attempt ----------------------------------------------------------------------------------

def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--rerun-text", default=None, metavar="FILE",
                     help="where the failure text of a retried attempt goes (default: rerun-text.jsonl next to --junitxml)")


def rerun_text_path(config: pytest.Config) -> str | None:
    """`--rerun-text`, else next to the JUnit report, else none (a plain local run writes nothing)."""
    explicit = config.getoption("--rerun-text", None)
    if explicit:
        return os.path.abspath(explicit)
    xml = getattr(config.option, "xmlpath", None)
    return os.path.join(os.path.dirname(os.path.abspath(xml)), RERUN_TEXT_FILE) if xml else None


def pytest_configure(config: pytest.Config) -> None:
    _CONFIG[:] = [config]


def pytest_sessionstart(session: pytest.Session) -> None:
    path = rerun_text_path(session.config)
    if path and not hasattr(session.config, "workerinput"):
        Path(path).unlink(missing_ok=True)  # the file of an earlier run must not pass for this run's


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    """Under xdist the controller sees every report once; a worker (which also runs this hook) writes nothing. One JSON
    line per report, appended, so the file of a long run stays valid."""
    if report.outcome != "rerun" or not _CONFIG or hasattr(_CONFIG[0], "workerinput"):
        return
    path = rerun_text_path(_CONFIG[0])
    if path is None:
        return
    text = str(report.longrepr or "")[-RERUN_TEXT_CAP:]
    os.makedirs(os.path.dirname(path), exist_ok=True)  # pytest makes the JUnit folder only when it writes the report
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps({"nodeid": report.nodeid, "when": report.when, "longrepr": text}) + "\n")


# ---- no leaks between tests -----------------------------------------------------------------------------------------

_TASKS: "weakref.WeakSet[asyncio.Task]" = weakref.WeakSet()
_create_task = asyncio.base_events.BaseEventLoop.create_task


def _recording_create_task(self, coro, **kwargs):
    task = _create_task(self, coro, **kwargs)
    _TASKS.add(task)
    return task


asyncio.base_events.BaseEventLoop.create_task = _recording_create_task  # type: ignore[method-assign]


def running_tasks() -> set[asyncio.Task]:
    """Tasks not done whose loop can still run them (a task of a closed loop is dead)."""
    return {t for t in list(_TASKS) if not t.done() and not t.get_loop().is_closed()}


def mifal_threads() -> set[threading.Thread]:
    return {t for t in threading.enumerate() if t.is_alive() and t.name.startswith(THREAD_PREFIXES)}


@pytest.fixture(autouse=True)
def no_leaks_between_tests(request: pytest.FixtureRequest):
    """Snapshot before the test; `pytest_runtest_teardown` compares after every other fixture is torn down (a fixture
    that stops a thread or cancels a task is not a leak)."""
    request.node.stash[_BEFORE] = (running_tasks(), mifal_threads())
    yield


@pytest.hookimpl(wrapper=True, trylast=True)
def pytest_runtest_teardown(item: pytest.Item, nextitem: pytest.Item | None):
    result = yield
    before = item.stash.get(_BEFORE, None)
    if before is None or item.get_closest_marker("leaks_ok") is not None:
        return result
    tasks_before, threads_before = before
    deadline = time.monotonic() + THREAD_GRACE_S
    while True:
        threads = sorted(t.name for t in mifal_threads() - threads_before)
        tasks = sorted(t.get_name() for t in running_tasks() - tasks_before)
        if (not threads and not tasks) or time.monotonic() >= deadline:
            break
        time.sleep(0.05)
    if threads or tasks:
        left = [f"task {n}" for n in tasks] + [f"thread {n}" for n in threads]
        pytest.fail("the test left running: " + ", ".join(left)
                    + " (stop it before the test ends, or mark the test `leaks_ok`)", pytrace=False)
    return result
