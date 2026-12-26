"""The event-loop watchdog (#1118, docs/logging.md): a fake clock, `check()` called directly, no waiting."""

from __future__ import annotations

import gc
import logging
import threading
import weakref
from concurrent.futures import ThreadPoolExecutor

import pytest
from api_helpers import app_client
from mifal.config import Project
from mifal.loop_watchdog import MAX_FRAMES, MAX_THREADS, THREAD_NAME, LoopWatchdog


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def blocked_in_the_handler(entered: threading.Event, release: threading.Event) -> None:
    entered.set()
    release.wait(30)


@pytest.fixture
def blocked_thread():
    """A thread parked in `blocked_in_the_handler`, standing in for the blocked loop thread."""
    entered, release = threading.Event(), threading.Event()
    t = threading.Thread(target=blocked_in_the_handler, args=(entered, release), name="run-test-blocked")
    t.start()
    assert entered.wait(10)
    yield t
    release.set()
    t.join()


def warnings(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "mifal.loop_watchdog" and r.levelno == logging.WARNING]


def test_a_stall_logs_one_warning_with_the_blocking_frame(blocked_thread, caplog):
    clock = Clock()
    wd = LoopWatchdog(clock=clock, loop_thread_id=blocked_thread.ident)
    wd.beat()
    clock.now += 1.2
    with caplog.at_level(logging.WARNING, logger="mifal.loop_watchdog"):
        assert wd.check() is True
        clock.now += 3
        assert wd.check() is False  # the same stall: logged once
        wd.beat()  # recovered
        assert wd.check() is False
    (rec,) = warnings(caplog)
    text = rec.getMessage()
    assert "1200 ms" in text
    assert "blocked_in_the_handler" in text


def spin_in_a_named_function(started: threading.Event, stop: threading.Event) -> None:
    started.set()
    while not stop.is_set():
        pass


def held_in_a_named_function(started: threading.Event, gate: threading.Lock, depth: int = 0) -> None:
    """Runs Python frames `depth` deep, then blocks on a lock (a C-level wait: the frame is not a known wait)."""
    if depth:
        held_in_a_named_function(started, gate, depth - 1)
        return
    started.set()
    gate.acquire()
    gate.release()


def stall_warning(blocked_thread, caplog) -> str:
    clock = Clock()
    wd = LoopWatchdog(clock=clock, loop_thread_id=blocked_thread.ident)
    wd.beat()
    clock.now += 1.2
    with caplog.at_level(logging.WARNING, logger="mifal.loop_watchdog"):
        assert wd.check() is True
    (rec,) = warnings(caplog)
    return rec.getMessage()


def start_held_threads(count: int, depth: int = 0):
    gate = threading.Lock()
    gate.acquire()
    threads, events = [], []
    for i in range(count):
        started = threading.Event()
        t = threading.Thread(target=held_in_a_named_function, args=(started, gate, depth), name=f"run-test-held-{i:02d}")
        t.start()
        threads.append(t)
        events.append(started)
    for e in events:
        assert e.wait(10)
    return gate, threads


def test_the_warning_names_a_helper_thread_that_runs_python(blocked_thread, caplog):
    started, stop = threading.Event(), threading.Event()
    helper = threading.Thread(target=spin_in_a_named_function, args=(started, stop), name="run-test-spinner")
    helper.start()
    try:
        assert started.wait(10)
        text = stall_warning(blocked_thread, caplog)
    finally:
        stop.set()
        helper.join()
    assert "blocked_in_the_handler" in text
    assert "spin_in_a_named_function" in text
    assert "Thread run-test-spinner (id " in text
    assert text.index("blocked_in_the_handler") < text.index("spin_in_a_named_function")


def test_an_idle_pool_worker_is_left_out(blocked_thread, caplog):
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="run-test-pool")
    try:
        assert pool.submit(lambda: 1).result(timeout=10) == 1  # the worker exists and goes back to waiting
        text = stall_warning(blocked_thread, caplog)
    finally:
        pool.shutdown(wait=True)
    assert "run-test-pool" not in text
    assert "_worker" not in text


def test_the_warning_holds_at_most_twenty_threads_and_counts_the_rest(blocked_thread, caplog):
    gate, threads = start_held_threads(MAX_THREADS + 5)
    try:
        text = stall_warning(blocked_thread, caplog)
    finally:
        gate.release()
        for t in threads:
            t.join()
    assert text.count("\nThread ") + text.startswith("Thread ") <= MAX_THREADS
    assert text.count("Thread run-test-held-") <= MAX_THREADS
    assert "more threads running Python not shown" in text


def test_a_thread_stack_is_trimmed_to_its_last_frames(blocked_thread, caplog):
    gate, threads = start_held_threads(1, depth=30)
    try:
        text = stall_warning(blocked_thread, caplog)
    finally:
        gate.release()
        for t in threads:
            t.join()
    section = text.split("Thread run-test-held-00 (id ", 1)[1].split("\n\n", 1)[0]
    assert 0 < section.count("  File ") <= MAX_FRAMES
    assert "held_in_a_named_function" in section


def test_a_new_stall_after_recovery_logs_again(blocked_thread, caplog):
    clock = Clock()
    wd = LoopWatchdog(clock=clock, loop_thread_id=blocked_thread.ident)
    wd.beat()
    with caplog.at_level(logging.WARNING, logger="mifal.loop_watchdog"):
        clock.now += 1
        wd.check()
        wd.beat()
        clock.now += 2
        wd.check()
    assert len(warnings(caplog)) == 2


def test_a_stall_under_a_second_logs_nothing(blocked_thread, caplog):
    clock = Clock()
    wd = LoopWatchdog(clock=clock, loop_thread_id=blocked_thread.ident)
    wd.beat()
    clock.now += 0.9
    with caplog.at_level(logging.WARNING, logger="mifal.loop_watchdog"):
        assert wd.check() is False
    assert warnings(caplog) == []


def test_max_lag_covers_the_last_five_minutes(blocked_thread):
    clock = Clock()
    wd = LoopWatchdog(clock=clock, loop_thread_id=blocked_thread.ident)
    assert wd.max_lag_ms() == 0.0
    wd.beat()
    clock.now += 2.5
    wd.beat()  # a stall that ended counts
    assert wd.max_lag_ms() == 2500.0
    clock.now += 0.5
    wd.beat()
    assert wd.max_lag_ms() == 2500.0
    for _ in range(700):  # a healthy loop beating for 350 s: the old stall leaves the window
        clock.now += 0.5
        wd.beat()
    assert wd.max_lag_ms() == 0.0


def test_health_reports_the_loop_lag_and_the_thread_ends_with_the_lifespan(project: Project, web_dist):
    with app_client(project, web_dist) as client:
        assert any(t.name == THREAD_NAME for t in threading.enumerate())
        body = client.get("/api/health").json()
        assert body["loop_lag_max_ms"] >= 0.0
    assert not any(t.name == THREAD_NAME for t in threading.enumerate())


class Held:
    """A local of the parked thread: it must not outlive the thread because the watchdog read its stack."""


def park_holding_a_local(ref: list, entered: threading.Event, release: threading.Event) -> None:
    held = Held()
    ref.append(weakref.ref(held))
    entered.set()
    release.wait(30)


def test_reading_the_stacks_does_not_keep_the_other_threads_locals_alive(caplog):
    ref: list = []
    entered, release = threading.Event(), threading.Event()
    t = threading.Thread(target=park_holding_a_local, args=(ref, entered, release), name="run-test-holder")
    t.start()
    assert entered.wait(10)
    clock = Clock()
    wd = LoopWatchdog(clock=clock, loop_thread_id=t.ident)
    wd.beat()
    clock.now += 1.2
    was_enabled = gc.isenabled()
    gc.disable()  # a reference cycle would live on, as it does between two collections
    try:
        with caplog.at_level(logging.WARNING, logger="mifal.loop_watchdog"):
            assert wd.check() is True
        release.set()
        t.join(10)
        assert not t.is_alive()
        assert ref[0]() is None
    finally:
        release.set()
        if was_enabled:
            gc.enable()
