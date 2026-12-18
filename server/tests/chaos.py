"""A pytest plugin that hunts a race by delaying the code under test at random (docs/flaky-tests.md, "Hunting a race").

    PYTHONPATH="tests${PYTHONPATH:+:$PYTHONPATH}" uv run pytest -p chaos --chaos-delay 0.3 tests/test_x.py

With `--chaos-delay S` (seconds; 0 = off, the default) it sleeps a random 0..S seconds
- before a started thread begins to run (`threading.Thread.run`), and
- now and then (1 turn in 20) before an asyncio event loop runs the callbacks of its next turn,
so a test that depends on "this thread / task is surely done by now" breaks the way a loaded CI runner breaks it. Delays
come from one seeded generator: the report header prints the seed and `--chaos-seed N` replays it (a thread schedule is
never exactly repeatable, but the delays are). Without the flag the plugin does nothing."""

from __future__ import annotations

import asyncio.base_events
import random
import threading
import time

import pytest

_PATCHED: list[tuple[object, str, object]] = []
LOOP_ODDS = 20  # one loop turn in this many is delayed


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("chaos")
    group.addoption("--chaos-delay", type=float, default=0.0, metavar="S",
                    help="sleep a random 0..S seconds before threads start and at some event-loop turns (0 = off)")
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

    def pause(odds: int = 1) -> None:
        with lock:  # the generator is shared by every thread
            hit = odds == 1 or rng.randrange(odds) == 0
            seconds = rng.uniform(0, delay)
        if hit:
            time.sleep(seconds)

    thread_run = threading.Thread.run
    run_once = asyncio.base_events.BaseEventLoop._run_once

    def chaotic_run(self: threading.Thread) -> None:
        pause()
        thread_run(self)

    def chaotic_run_once(self: asyncio.base_events.BaseEventLoop) -> None:
        pause(LOOP_ODDS)
        run_once(self)

    for owner, name, new in ((threading.Thread, "run", chaotic_run), (asyncio.base_events.BaseEventLoop, "_run_once", chaotic_run_once)):
        _PATCHED.append((owner, name, getattr(owner, name)))
        setattr(owner, name, new)


def pytest_unconfigure(config: pytest.Config) -> None:
    while _PATCHED:
        owner, name, original = _PATCHED.pop()
        setattr(owner, name, original)


def pytest_report_header(config: pytest.Config) -> str | None:
    return getattr(config, "_chaos_header", None)
