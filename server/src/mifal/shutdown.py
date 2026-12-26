"""A bounded wait for worker threads at shutdown (#1365).

`asyncio.run` joins every thread of the loop's default executor before it returns, and a cancelled `asyncio.to_thread`
does not stop its thread: a slow job (a git loop, a long poll) used to keep a restart waiting for minutes, with nothing
in the log. After the hub has stopped, `drain` waits at most `LIMIT_S` for the busy threads, says what it waits for,
and the caller goes on. Threads left behind are abandoned: a re-exec kills them, and a normal exit calls
`leave_if_workers_left` so Python's own exit does not join them with no limit."""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import threading
import time
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from mifal.thread_frames import other_threads

log = logging.getLogger("mifal.shutdown")

#: one WARNING names the busy threads when they are still there after this many seconds
WARN_AFTER_S = 2.0
#: the longest the shutdown waits for worker threads
LIMIT_S = 10.0
POLL_S = 0.05

_stop_requested_at: float | None = None
_left: list[threading.Thread] = []


def note_stop_request(clock: Callable[[], float] = time.monotonic) -> None:
    """The signal handler calls this: the first request wins (a second Ctrl+C does not move the start)."""
    global _stop_requested_at
    if _stop_requested_at is None:
        _stop_requested_at = clock()


def stop_requested_at() -> float | None:
    return _stop_requested_at


def reset() -> None:
    global _stop_requested_at
    _stop_requested_at = None
    _left.clear()


def _describe(thread: threading.Thread, frame: Any) -> str:
    """`name: <function the pool ran> (now in <innermost function>, file:line)`."""
    frames = []
    while frame is not None:
        frames.append(frame)
        frame = frame.f_back
    innermost = frames[0] if frames else None
    submitted = innermost
    for i, f in enumerate(frames):  # innermost first; the pool's `run` is just below the submitted function
        if f.f_code.co_filename.endswith(("concurrent/futures/thread.py", "concurrent\\futures\\thread.py")) and i > 0:
            submitted = frames[i - 1]
            break
    if innermost is None or submitted is None:
        return f"{thread.name}: (no stack)"
    where = f"{os.path.basename(innermost.f_code.co_filename)}:{innermost.f_lineno}"
    sub = submitted.f_code.co_qualname
    now = innermost.f_code.co_qualname
    return f"{thread.name}: {sub} (now in {now}, {where})"


def _busy(executor: ThreadPoolExecutor) -> list[threading.Thread]:
    # `_threads` is private, but the stdlib offers no list of an executor's threads
    return [t for t in list(getattr(executor, "_threads", ())) if t.is_alive()]


async def drain(
    executor: ThreadPoolExecutor, *, since: float | None = None, limit_s: float | None = None,
    warn_after_s: float | None = None, clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
) -> list[threading.Thread]:
    """Waits for the executor's busy threads, at most `limit_s`. Never blocks the loop (a worker may be waiting for
    it). Returns the threads left behind."""
    limit = LIMIT_S if limit_s is None else limit_s
    warn_after = WARN_AFTER_S if warn_after_s is None else warn_after_s
    began = clock()
    since = began if since is None else since
    executor.shutdown(wait=False)
    warned = False
    left = _busy(executor)
    while left:
        waited = clock() - began
        if waited >= warn_after and not warned:
            warned = True
            frames = other_threads()
            log.warning(
                "shutdown is waiting for %d worker thread(s): %s",
                len(left), "; ".join(_describe(t, frames.get(t.ident or 0)) for t in left),
            )
        if waited >= limit:
            break
        await sleep(POLL_S)
        left = _busy(executor)
    if left and not warned:
        frames = other_threads()
        log.warning(
            "shutdown gave up waiting for %d worker thread(s): %s",
            len(left), "; ".join(_describe(t, frames.get(t.ident or 0)) for t in left),
        )
    _left.extend(left)
    log.info("shutdown waited %.1fs for worker threads since the stop request%s", clock() - since,
             f" ({len(left)} left behind)" if left else "")
    return left


def leave_if_workers_left(code: int, exit: Callable[[int], Any] = os._exit) -> None:
    """After a normal exit: Python joins executor threads with no limit, so when `drain` left some behind, end the
    process now (output flushed)."""
    if not any(t.is_alive() for t in _left):
        return
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except (OSError, ValueError):
            pass
    exit(code)
