"""Wall-clock limits that survive a busy machine (docs/ci.md, "Test speed").

`MIFAL_TEST_TIME_FACTOR` (default 1) multiplies every upper bound a test asserts; raise it when the machine is loaded
(`MIFAL_TEST_TIME_FACTOR=3 pytest`). Tests that assert a limit carry `@pytest.mark.timing`, so `-m "not timing"` skips them.
"""

from __future__ import annotations

import os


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
