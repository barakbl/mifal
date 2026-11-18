"""In-process pub/sub feeding `GET /api/events` (Server-Sent Events).

`publish` is safe to call from any thread; subscribers are asyncio queues on the server loop.
Event dicts follow `schemas.ServerEvent`.
"""

from __future__ import annotations

import asyncio
import threading
from typing import Any


class EventBus:
    def __init__(self) -> None:
        self._subs: set[asyncio.Queue[dict[str, Any]]] = set()
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self, maxsize: int = 500) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=maxsize)
        with self._lock:
            self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subs.discard(q)

    def publish(self, event: dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subs)
        if not subs:
            return

        def _put() -> None:
            for q in subs:
                try:
                    q.put_nowait(event)
                except asyncio.QueueFull:  # slow consumer: drop; clients refetch on reconnect
                    pass

        loop = self._loop
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if loop is None or running is loop:
            _put()
        else:
            loop.call_soon_threadsafe(_put)

    # convenience helpers
    def board(self) -> None:
        self.publish({"type": "board"})

    def runtime(self) -> None:
        self.publish({"type": "runtime"})

    def run(self, ticket: str, seq: int) -> None:
        self.publish({"type": "run", "ticket": ticket, "seq": seq})

    def step(self, ticket: str, seq: int, step: str) -> None:
        self.publish({"type": "step", "ticket": ticket, "seq": seq, "step": step})

    def trace(self, ticket: str, seq: int, step: str, offset: int) -> None:
        self.publish({"type": "trace", "ticket": ticket, "seq": seq, "step": step, "offset": offset})
