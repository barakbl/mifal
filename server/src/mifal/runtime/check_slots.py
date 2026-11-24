"""Machine-wide slots for heavy commands (check scripts): at most N run at once across every repo and every mifal
process that shares a home. Each slot is a lock file held with `flock`, so the OS frees it when a process dies."""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import os
from collections.abc import AsyncIterator, Callable
from pathlib import Path

POLL_S = 0.5
#: test runners that size themselves from the CPU count (`pytest -n auto`)
_WORKER_ENV = "PYTEST_XDIST_AUTO_NUM_WORKERS"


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


@contextlib.asynccontextmanager
async def check_slot(
    directory: Path | None, limit: int, on_wait: Callable[[], None] | None = None,
) -> AsyncIterator[None]:
    """Hold one of `limit` machine-wide slots while the body runs. No directory or limit < 1: no limit."""
    if directory is None or limit < 1:
        yield
        return
    directory.mkdir(parents=True, exist_ok=True)
    fd = _try_slot(directory, limit)
    if fd is None and on_wait is not None:
        on_wait()
    while fd is None:
        await asyncio.sleep(POLL_S)
        fd = _try_slot(directory, limit)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def xdist_workers(cpu_count: int | None = None) -> int:
    """Workers for one `pytest -n auto`: several checks and agents run tests at once, so each gets a share of the
    CPUs instead of all of them (one per core each oversubscribed the machine many times over)."""
    cpus = cpu_count if cpu_count is not None else (os.cpu_count() or 2)
    return max(2, cpus // 3)


def worker_env(base: dict[str, str]) -> dict[str, str]:
    """`PYTEST_XDIST_AUTO_NUM_WORKERS` for agents and checks, unless the repo's env or mifal's environment sets it."""
    if _WORKER_ENV in base or _WORKER_ENV in os.environ:
        return {}
    return {_WORKER_ENV: str(xdist_workers())}
