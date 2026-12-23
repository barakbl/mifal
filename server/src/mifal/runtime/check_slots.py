"""Machine-wide slots for heavy commands (check scripts): at most N run at once across every repo and every mifal
process that shares a home. Each slot is a lock file held with `flock`, so the OS frees it when a process dies."""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import functools
import math
import os
import subprocess
import sys
import time
import weakref
from collections.abc import AsyncIterator, Callable
from pathlib import Path

POLL_S = 0.5
#: test runners that size themselves from the CPU count (`pytest -n auto`, vitest) and the one that reads it from its
#: config (Playwright: `workers: Number(process.env.PLAYWRIGHT_WORKERS) || ...`, docs/port-blocks.md, #1348); each
#: variable is set only when neither the repo's env nor mifal's environment already sets it
_WORKER_ENVS = ("PYTEST_XDIST_AUTO_NUM_WORKERS", "VITEST_MAX_WORKERS", "PLAYWRIGHT_WORKERS")
#: check kinds that take seconds: they never wait for a slot behind a test suite
UNSLOTTED_KINDS = frozenset({"lint", "typecheck", "ci"})  # `ci` only waits for GitHub (#393)


def slots_dir(home: Path | None) -> Path | None:
    """The slot lock files of a mifal home; None (unit tests, ad-hoc tools without a home) = no machine-wide limit."""
    return home / "locks" if home is not None else None


def _try_slot(directory: Path, limit: int) -> int | None:
    """An fd holding one of the `limit` slot locks, or None when every slot is taken."""
    for i in range(limit):
        fd = os.open(directory / f"check-{i}.lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:  # BlockingIOError: held by another check
            os.close(fd)
            continue
        return fd
    return None


def load_snapshot() -> tuple[float | None, int | None]:
    """(1-minute load average, CPU count) now; the load is None where the platform has none (#351)."""
    try:
        load: float | None = round(os.getloadavg()[0], 2)
    except OSError:
        load = None
    return load, os.cpu_count()


#: the checks of this process waiting for a slot, oldest first, one queue per event loop (a check in another process
#: is not in the list). A waiter left behind by a loop that was stopped without cancelling it never leaves its queue,
#: so a process-wide queue would block every later waiter forever (#836).
_waiters: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, list[object]] = weakref.WeakKeyDictionary()


def _safe(fn: Callable[[int | None], None] | None, value: int | None) -> None:
    if fn is None:
        return
    try:
        fn(value)
    except Exception:  # noqa: BLE001 - a progress callback never breaks a check
        pass


@contextlib.asynccontextmanager
async def check_slot(
    directory: Path | None, limit: int, on_wait: Callable[[], None] | None = None,
    on_acquired: Callable[[float], None] | None = None,
    on_queue: Callable[[int | None], None] | None = None,
) -> AsyncIterator[None]:
    """Hold one of `limit` machine-wide slots while the body runs. No directory or limit < 1: no limit.
    `on_acquired` gets the seconds spent waiting once the slot is held (0 with no limit).
    `on_queue(ahead)` is called while the check waits (the number of checks of this process waiting before it, which
    changes as they get their slot) and `on_queue(None)` once it holds one; never when a slot is free at once."""
    waited_from = time.monotonic()
    if directory is None or limit < 1:
        if on_acquired is not None:
            on_acquired(0.0)
        yield
        return
    directory.mkdir(parents=True, exist_ok=True)
    fd = _try_slot(directory, limit)
    if fd is None and on_wait is not None:
        on_wait()
    if fd is None:
        token = object()
        queue = _waiters.setdefault(asyncio.get_running_loop(), [])
        queue.append(token)
        shown: int | None = -1
        try:
            while fd is None:
                ahead = queue.index(token)
                if ahead != shown:
                    shown = ahead
                    _safe(on_queue, ahead)
                await asyncio.sleep(POLL_S)
                if queue.index(token) == 0:  # first in line only: the queue the user sees is the real order
                    fd = _try_slot(directory, limit)
        finally:
            queue.remove(token)
        _safe(on_queue, None)
    if on_acquired is not None:
        on_acquired(time.monotonic() - waited_from)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


@functools.cache
def performance_cores() -> int:
    """CPUs a test run may count on: the performance cores on an Apple-silicon Mac (efficiency cores slow a run down
    more than they help), else the CPU count."""
    if sys.platform == "darwin":
        try:
            out = subprocess.run(
                ["sysctl", "-n", "hw.perflevel0.physicalcpu"], capture_output=True, text=True, timeout=5, check=True,
            ).stdout.strip()
            if int(out) > 0:
                return int(out)
        except (OSError, subprocess.SubprocessError, ValueError):
            pass  # not Apple silicon, or no sysctl: fall back to the CPU count
    return os.cpu_count() or 2


def xdist_workers(cpu_count: int | None = None, check_slots: int | None = None) -> int:
    """Workers for one `pytest -n auto`. A check gets its share of the machine-wide check slots (`cpus // slots`);
    an agent (`check_slots` None) gets `cpus // 3`, because several agents can run tests at once outside the slots."""
    cpus = cpu_count if cpu_count is not None else performance_cores()
    return max(2, cpus // (max(1, check_slots) if check_slots is not None else 3))


def worker_env(
    base: dict[str, str], *, check_slots: int | None = None, cpu_count: int | None = None,
) -> dict[str, str]:
    """Worker caps (pytest-xdist, vitest, Playwright) for agents and checks, each unless the repo's env or mifal's environment sets it.
    Pass `check_slots` (the `max_concurrent_checks` setting) when the env is for a check script or a test run in a slot."""
    value = str(xdist_workers(cpu_count, check_slots))
    return {name: value for name in _WORKER_ENVS if name not in base and name not in os.environ}


def time_factor_env(base: dict[str, str], *, load: float | None = None, cpu_count: int | None = None) -> dict[str, str]:
    """`MIFAL_TEST_TIME_FACTOR` for a test run in a check: the repo's tests that assert wall-clock limits scale them by it.
    1 on an idle machine, else the load average per CPU rounded up (at most 6), so a busy Mac does not fail a timing test.
    Not set when the repo's env or mifal's environment already sets it."""
    name = "MIFAL_TEST_TIME_FACTOR"
    if name in base or name in os.environ:
        return {}
    cpus = cpu_count if cpu_count is not None else (os.cpu_count() or 1)
    try:
        avg = load if load is not None else os.getloadavg()[0]
    except OSError:  # no load average on this platform
        return {}
    factor = min(6, max(1, math.ceil(avg / cpus)))
    return {name: str(factor)} if factor > 1 else {}


def check_env(base: dict[str, str], *, check_slots: int) -> dict[str, str]:
    """What a check script's environment gets on top of the repo's env: worker caps and the timing factor."""
    return {**worker_env(base, check_slots=check_slots), **time_factor_env(base)}
