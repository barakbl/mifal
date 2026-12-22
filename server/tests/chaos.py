"""A pytest plugin that hunts a race by delaying the code under test at random (docs/flaky-tests.md, "Hunting a race").

    PYTHONPATH="tests${PYTHONPATH:+:$PYTHONPATH}" uv run pytest -p chaos --chaos-delay 0.3 tests/test_x.py

With `--chaos-delay S` (seconds; 0 = off, the default) it sleeps a random 0..S seconds
- before a started thread begins to run (`threading.Thread.run`),
- now and then (1 turn in 20) before an asyncio event loop runs the callbacks of its next turn,
- now and then (1 in 20) before a pool thread runs its next work item (`asyncio.to_thread`: those threads start once, so
  the first rule never delays them again), and
- now and then (1 in 20, a tenth of the delay) before a database statement,
so a test that depends on "this thread / task is surely done by now" breaks the way a loaded CI runner breaks it. The
last two stretch the work itself: code that holds a lock around its reads holds it for longer, which is how two drivers
of one engine collide in CI (docs/flaky-tests.md, "A still engine"). Delays come from one seeded generator: the report
header prints the seed and `--chaos-seed N` replays it (a thread schedule is never exactly repeatable, but the delays
are). Without the flag the plugin does nothing."""

from __future__ import annotations

import asyncio.base_events
import concurrent.futures.thread
import random
import threading
import time
from collections.abc import Callable

import pytest

_PATCHED: list[tuple[object, str, object]] = []
_UNDO: list[Callable[[], None]] = []
LOOP_ODDS = 20  # one loop turn in this many is delayed
WORK_ODDS = 20  # one work item of a thread pool in this many
SQL_ODDS = 20  # one database statement in this many, by up to delay / SQL_SHARE
SQL_SHARE = 10


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("chaos")
    group.addoption("--chaos-delay", type=float, default=0.0, metavar="S",
                    help="sleep a random 0..S seconds before threads start, and at some event-loop turns, pool work items and "
                         "database statements (0 = off)")
    group.addoption("--chaos-seed", type=int, default=None, metavar="N", help="the seed of the delays (default: random, printed)")


def pytest_configure(config: pytest.Config) -> None:
    delay = float(config.getoption("chaos_delay"))
    if delay < 0:
        raise pytest.UsageError("--chaos-delay must not be negative")
    if delay == 0:
        config._chaos_header = None  # type: ignore[attr-defined]
        return
    seed = config.getoption("chaos_seed")
    if seed is None:
        seed = random.SystemRandom().randrange(2**32)
    config._chaos_header = f"chaos: delays of 0..{delay}s, seed {seed}"  # type: ignore[attr-defined]
    rng = random.Random(seed)
    lock = threading.Lock()

    def pause(odds: int = 1, longest: float = delay) -> None:
        with lock:  # the generator is shared by every thread
            hit = odds == 1 or rng.randrange(odds) == 0
            seconds = rng.uniform(0, longest)
        if hit:
            time.sleep(seconds)

    thread_run = threading.Thread.run
    run_once = asyncio.base_events.BaseEventLoop._run_once
    work_run = concurrent.futures.thread._WorkItem.run

    def chaotic_run(self: threading.Thread) -> None:
        pause()
        thread_run(self)

    def chaotic_run_once(self: asyncio.base_events.BaseEventLoop) -> None:
        pause(LOOP_ODDS)
        run_once(self)

    def chaotic_work(self, *args) -> None:  # noqa: ANN001 - Python 3.14 passes the worker's context
        pause(WORK_ODDS)
        work_run(self, *args)

    def chaotic_statement(*_args) -> None:  # noqa: ANN002
        pause(SQL_ODDS, delay / SQL_SHARE)

    try:
        from sqlalchemy import event
        from sqlalchemy.engine import Engine
    except ImportError:  # the plugin also runs in projects without a database
        pass
    else:
        event.listen(Engine, "before_cursor_execute", chaotic_statement)
        _UNDO.append(lambda: event.remove(Engine, "before_cursor_execute", chaotic_statement))

    for owner, name, new in (
        (threading.Thread, "run", chaotic_run),
        (asyncio.base_events.BaseEventLoop, "_run_once", chaotic_run_once),
        (concurrent.futures.thread._WorkItem, "run", chaotic_work),
    ):
        _PATCHED.append((owner, name, getattr(owner, name)))
        setattr(owner, name, new)


def pytest_unconfigure(config: pytest.Config) -> None:
    while _UNDO:
        _UNDO.pop()()
    while _PATCHED:
        owner, name, original = _PATCHED.pop()
        setattr(owner, name, original)


def pytest_report_header(config: pytest.Config) -> str | None:
    return getattr(config, "_chaos_header", None)
