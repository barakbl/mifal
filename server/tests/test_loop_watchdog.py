"""The event-loop watchdog (#1118, docs/logging.md): a fake clock, `check()` called directly, no waiting."""

from __future__ import annotations

import logging
import threading

import pytest
from api_helpers import app_client
from mifal.config import Project
from mifal.loop_watchdog import THREAD_NAME, LoopWatchdog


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
