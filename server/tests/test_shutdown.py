"""#1365: the shutdown waits for worker threads for a limited time, says what it waits for, and a restart asked for
by an update still re-execs when a thread is busy."""

from __future__ import annotations

import asyncio
import gc
import logging
import os
import threading
import weakref
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from engine_stubs import Harness, wait_for

from mifal import cli, self_update, service, shutdown
from mifal.app import create_app
from mifal.db import create_tables  # noqa: F401 - imported for parity with the other app tests
from mifal.schemas import AddRepoRequest
from mifal.hub import _sized_loops
from test_engine_control import step_running
from engine_stubs import slow


class FakeTime:
    """A clock that only moves when the loop sleeps: no real time passes."""

    def __init__(self) -> None:
        self.now = 100.0

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += 1.0
        await asyncio.sleep(0)


def _held(started: threading.Event, release: threading.Event) -> None:
    started.set()
    assert release.wait(30)


@pytest.fixture(autouse=True)
def _fresh_state():
    shutdown.reset()
    yield
    shutdown.reset()


def test_drain_goes_on_after_the_limit_and_names_the_thread(caplog):
    caplog.set_level(logging.INFO, logger="mifal.shutdown")
    started, release = threading.Event(), threading.Event()
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="test-worker")
    executor.submit(_held, started, release)
    assert started.wait(30)
    fake = FakeTime()
    exits: list[int] = []
    try:
        left = asyncio.run(shutdown.drain(
            executor, since=fake.now - 3.0, limit_s=10.0, warn_after_s=2.0, clock=fake.clock, sleep=fake.sleep))
        assert [t.name for t in left] == ["test-worker_0"]
        warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1 and "test-worker_0" in warnings[0] and "_held" in warnings[0]
        infos = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
        assert len(infos) == 1 and "waited 13.0s" in infos[0] and "1 left behind" in infos[0]
        shutdown.leave_if_workers_left(7, exit=exits.append)
        assert exits == [7]  # a thread is still busy: a normal exit must not join it
    finally:
        release.set()
        executor.shutdown(wait=True)
    shutdown.leave_if_workers_left(7, exit=exits.append)
    assert exits == [7]  # the thread ended: nothing to cut off


def test_no_warning_when_nothing_is_busy(caplog):
    caplog.set_level(logging.INFO, logger="mifal.shutdown")
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="test-worker")
    executor.submit(int).result(30)
    fake = FakeTime()
    exits: list[int] = []
    executor.shutdown(wait=True)
    left = asyncio.run(shutdown.drain(executor, since=fake.now, clock=fake.clock, sleep=fake.sleep))
    assert left == []
    assert not [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len([r for r in caplog.records if r.levelno == logging.INFO]) == 1
    shutdown.leave_if_workers_left(0, exit=exits.append)
    assert exits == []


def test_a_thread_that_ends_inside_the_limit_is_not_left_behind(caplog):
    caplog.set_level(logging.INFO, logger="mifal.shutdown")
    started, release = threading.Event(), threading.Event()
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="test-worker")
    executor.submit(_held, started, release)
    assert started.wait(30)
    fake = FakeTime()

    async def sleep(seconds: float) -> None:
        if fake.now >= 103.0:
            release.set()
            executor.shutdown(wait=True)  # the worker finishes while the shutdown waits
        await fake.sleep(seconds)

    left = asyncio.run(shutdown.drain(executor, since=fake.now, clock=fake.clock, sleep=sleep))
    assert left == []
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1  # busy after 2 s
    assert "left behind" not in caplog.records[-1].getMessage()


def test_the_first_stop_request_wins():
    shutdown.note_stop_request(clock=lambda: 5.0)
    shutdown.note_stop_request(clock=lambda: 9.0)
    assert shutdown.stop_requested_at() == 5.0


def test_an_update_restart_still_re_execs_with_a_busy_thread_and_marks_the_run_interrupted(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO, logger="mifal.shutdown")
    monkeypatch.setenv(cli.HOME_ENV, os.environ[cli.HOME_ENV])  # `_serve` sets these: monkeypatch puts them back
    for key in (cli.BIND_HOST_ENV, self_update.HOST_ENV):
        monkeypatch.setenv(key, "x")
        monkeypatch.delenv(key)
    monkeypatch.setattr(self_update, "_restart_requested", False)
    monkeypatch.setattr(shutdown, "LIMIT_S", 0.3)
    monkeypatch.setattr(shutdown, "WARN_AFTER_S", 0.05)
    monkeypatch.setattr(service, "raise_open_file_limit", lambda: None)
    monkeypatch.setattr(self_update, "os", SimpleNamespace(kill=lambda pid, sig: None, getpid=lambda: 0))

    h = Harness(tmp_path / "h", responses=[slow("Coder", 30)])
    n = h.issue()
    app = create_app(runtime_factory=lambda ctx, slots, mode: h.rt, start_runtime=True, background=False,
                     runtime_loops=("scheduler",))
    started, release = threading.Event(), threading.Event()
    seen: dict[str, str] = {}

    def reexec() -> None:
        seen["status"] = h.record(n).status

    monkeypatch.setattr(self_update, "reexec", reexec)  # the real one never returns; the test goes on
    monkeypatch.setattr(shutdown, "leave_if_workers_left", lambda code: seen.setdefault("left", str(code)))

    def fake_uvicorn_run(*args, **kwargs) -> None:
        async def main() -> None:
            async with app.router.lifespan_context(app):
                hub = app.state.hub
                await hub.add(AddRepoRequest(path=str(h.root), id="test", explore=False))
                await h.rt.sync_now()
                await wait_for(step_running(h, n, "Coder"))
                asyncio.get_running_loop().create_task(asyncio.to_thread(_held, started, release))
                await asyncio.get_running_loop().run_in_executor(None, lambda: None)  # the pool is in use
                await wait_for(started.is_set)
                self_update.request_restart()

        asyncio.run(main())

    monkeypatch.setattr("uvicorn.run", fake_uvicorn_run)
    try:
        cli._serve("127.0.0.1", 18765, False, False, None)
    finally:
        release.set()
        for t in [t for t in threading.enumerate() if t.name.startswith("mifal-io")]:
            t.join(30)
    assert seen == {"status": "interrupted", "left": "0"}  # the run was marked before the re-exec
    warnings = [r.getMessage() for r in caplog.records if r.name == "mifal.shutdown" and r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "_held" in warnings[0]
    assert any("waited" in r.getMessage() for r in caplog.records if r.name == "mifal.shutdown")


class _Held:
    """A local of the worker: reading its stack for the warning must not keep it alive."""


def _hold_a_local(ref: list, started: threading.Event, release: threading.Event) -> None:
    held = _Held()
    ref.append(weakref.ref(held))
    started.set()
    assert release.wait(30)


def test_drain_does_not_keep_the_workers_locals_alive():
    ref: list = []
    started, release = threading.Event(), threading.Event()
    executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="test-worker")
    executor.submit(_hold_a_local, ref, started, release)
    assert started.wait(30)
    fake = FakeTime()
    was_enabled = gc.isenabled()
    gc.disable()  # a reference cycle would live on, as it does between two collections
    try:
        asyncio.run(shutdown.drain(
            executor, since=fake.now, limit_s=3.0, warn_after_s=2.0, clock=fake.clock, sleep=fake.sleep))
        release.set()
        executor.shutdown(wait=True)
        assert ref[0]() is None
    finally:
        release.set()
        executor.shutdown(wait=True)
        if was_enabled:
            gc.enable()
