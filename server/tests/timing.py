"""Wall-clock limits that survive a busy machine (docs/ci.md, "Test speed").

`MIFAL_TEST_TIME_FACTOR` (default 1) multiplies every upper bound a test asserts; raise it when the machine is loaded
(`MIFAL_TEST_TIME_FACTOR=3 pytest`). Tests that assert a limit carry `@pytest.mark.timing`, so `-m "not timing"` skips them.
"""

from __future__ import annotations

import asyncio
import os
from types import SimpleNamespace


def _factor() -> float:
    try:
        return max(1.0, float(os.environ.get("MIFAL_TEST_TIME_FACTOR", "1")))
    except ValueError:
        return 1.0


FACTOR = _factor()


def limit(seconds: float) -> float:
    """An upper bound in seconds, scaled by the time factor."""
    return seconds * FACTOR


def capped(seconds: float, cap: float) -> float:
    """Like `limit`, but never above `cap` (a bound that must stay below the lifetime of a child process)."""
    return min(limit(seconds), cap)


class StillClock:
    """Time for code that waits by polling. It stands still: the code keeps polling (and sees what the test changes), but
    no limit ever expires until the test lets time pass with `go`. Then each sleep of the code moves the clock, in steps of
    minutes: an hour of polling is a dozen polls, and a stalled machine costs no time at all.

    `time.monotonic() * 1000` is not a fake clock: a CI runner that hangs for one second spends 16 minutes on it, which
    is how the merge and CI wait tests failed (docs/flaky-tests.md, "Time that stands still")."""

    REAL_S = 0.005  # what a sleep really takes: enough for the test and the other tasks to get a turn
    STEP_S = 300.0  # how far one sleep moves the clock at least, once time passes: a poll costs real work (git, the DB)

    def __init__(self) -> None:
        self.now = 1_000_000.0
        self._until = self.now

    def monotonic(self) -> float:
        return self.now

    def go(self, minutes: float = float("inf")) -> None:
        """Let `minutes` pass while the code sleeps (default: no end), then stand still again. They count from now, not
        from the start of the code's own wait: wait for that first, or give a number well between two limits."""
        self._until = self.now + minutes * 60.0

    async def sleep(self, seconds: float) -> None:
        self.now = max(self.now, min(self.now + max(seconds, self.STEP_S), self._until))
        await asyncio.sleep(self.REAL_S)

    def asyncio(self) -> SimpleNamespace:
        """The `asyncio` module with this clock's `sleep`, for a module under test that calls `asyncio.sleep`."""
        return SimpleNamespace(**{**vars(asyncio), "sleep": self.sleep})
