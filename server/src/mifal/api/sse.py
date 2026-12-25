"""Server-Sent Events stream for `GET /api/events`."""

from __future__ import annotations

import asyncio
import json
import signal
import threading
from collections.abc import AsyncIterator, Callable
from typing import Any

from .. import shutdown
from ..runtime.bus import EventBus

HEARTBEAT_S = 15.0
#: how often the stream wakes to notice a disconnect or a shutdown
TICK_S = 1.0

SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}

#: set when the process receives SIGINT/SIGTERM (uvicorn waits for open streams before it runs the lifespan
#: shutdown, so an endless stream must learn about the shutdown some other way)
_server_exiting = threading.Event()
_wrapped: set[int] = set()


def server_exiting() -> bool:
    """True once the process got SIGINT or SIGTERM (a long wait in a request ends then, as an open stream does)."""
    return _server_exiting.is_set()


def install_server_exit_hook() -> None:
    """Wrap the signal handlers uvicorn installed so they also set `_server_exiting`.

    Must run after uvicorn captured its signals (i.e. from the lifespan). A no-op off the main thread (tests).
    """
    for sig in (signal.SIGINT, signal.SIGTERM):
        previous = signal.getsignal(sig)
        if not callable(previous) or id(previous) in _wrapped:
            continue

        def handler(signum: int, frame: Any, previous: Callable[[int, Any], Any] = previous) -> None:
            _server_exiting.set()
            shutdown.note_stop_request()
            previous(signum, frame)

        try:
            signal.signal(sig, handler)
        except ValueError:  # not the main thread
            return
        _wrapped.add(id(handler))


def format_event(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event, separators=(',', ':'))}\n\n"


async def event_stream(
    bus: EventBus,
    is_disconnected: Callable[[], Any],
    stopping: asyncio.Event,
    heartbeat_s: float = HEARTBEAT_S,
) -> AsyncIterator[str]:
    """Yield `data:` frames for bus events and `: ping` comments while idle; unsubscribe on exit."""
    queue = bus.subscribe()
    loop = asyncio.get_running_loop()
    last_sent = loop.time()
    try:
        yield ": connected\n\n"
        while not stopping.is_set() and not _server_exiting.is_set():
            try:
                event = await asyncio.wait_for(queue.get(), timeout=TICK_S)
            except asyncio.TimeoutError:
                if await is_disconnected():
                    return
                if loop.time() - last_sent >= heartbeat_s:
                    last_sent = loop.time()
                    yield ": ping\n\n"
                continue
            last_sent = loop.time()
            yield format_event(event)
    finally:
        bus.unsubscribe(queue)
