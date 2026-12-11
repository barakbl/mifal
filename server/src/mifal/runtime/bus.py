"""In-process pub/sub feeding `GET /api/events` (Server-Sent Events).

`publish` is safe to call from any thread; subscribers are asyncio queues on the server loop.
Event dicts follow `schemas.ServerEvent`.
"""

from __future__ import annotations

import asyncio
import threading
from typing import Any, Callable


class _Helpers:
    """Typed publish helpers shared by `EventBus` and `ScopedBus`."""

    def publish(self, event: dict[str, Any]) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    def board(self, workflow: str | None = None) -> None:
        """`workflow`: the board that changed; None = every board of the repo."""
        self.publish({"type": "board", "workflow": workflow})

    def workflows(self) -> None:
        """The workflow list, a workflow's meta/versions or its activation changed."""
        self.publish({"type": "workflows"})

    def runtime(self, light: bool = False) -> None:
        """`light`: only "last synced" changed; the web updates the runtime query alone."""
        self.publish({"type": "runtime", "light": True} if light else {"type": "runtime"})

    def knowledge(self) -> None:
        """Phase 6: knowledge items changed (inbox, counts)."""
        self.publish({"type": "knowledge"})

    def brain(self) -> None:
        """Phase 7: the pending diff or the merged notes of the brain changed."""
        self.publish({"type": "brain"})

    def attention(self) -> None:
        """#238: the list of what waits for the owner changed (global, sent by the hub's watcher)."""
        self.publish({"type": "attention"})

    def triage(self, new: dict[str, Any] | None = None) -> None:
        """Triage (docs/triage.md): the list of untriaged tickets changed. `new` (number, title) is a ticket that just
        arrived: it is also an in-app notification (`triage_new`)."""
        if new is not None:
            self.publish({"type": "triage_new", "number": new["number"], "title": new["title"]})
        self.publish({"type": "triage"})

    def daily(self, daily_id: int, status: str) -> None:
        """A daily stand-up started or changed status (docs/daily.md): the repo page shows Start or Join."""
        self.publish({"type": "daily", "number": daily_id, "status": status})

    def features(self) -> None:
        """mifal's own toggles changed (or the Toggles page was opened)."""
        self.publish({"type": "features"})

    def profile(self) -> None:
        """Phase 6: the repo profile (or its verifying/stale state) changed."""
        self.publish({"type": "profile"})

    def run(self, ticket: str, seq: int) -> None:
        self.publish({"type": "run", "ticket": ticket, "seq": seq})

    def step(self, ticket: str, seq: int, step: str) -> None:
        self.publish({"type": "step", "ticket": ticket, "seq": seq, "step": step})

    def progress(self, ticket: str, seq: int, step: str, data: dict[str, Any]) -> None:
        """#303: the live state of a running test step (counts, slot queue). In memory only, never stored."""
        self.publish({"type": "progress", "ticket": ticket, "seq": seq, "step": step, "progress": data})

    def trace(self, ticket: str, seq: int, step: str, offset: int, agent: int | None = None) -> None:
        event: dict[str, Any] = {"type": "trace", "ticket": ticket, "seq": seq, "step": step, "offset": offset}
        if agent is not None:  # phase 5: a research sub-agent's trace
            event["agent"] = agent
        self.publish(event)


class EventBus(_Helpers):
    """The process-wide bus. Phase 3: runtimes publish through `scoped(repo_id)`, which tags every event."""

    def __init__(self) -> None:
        self._subs: set[asyncio.Queue[dict[str, Any]]] = set()
        self._listeners: list[Callable[[dict[str, Any]], None]] = []  # in-process, called on the publishing thread
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def has_subscribers(self) -> bool:
        """True while at least one event stream (`GET /api/events`) is open: nobody watching, nothing to send."""
        with self._lock:
            return bool(self._subs)

    def subscribe(self, maxsize: int = 500) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=maxsize)
        with self._lock:
            self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subs.discard(q)

    def listen(self, fn: Callable[[dict[str, Any]], None]) -> None:
        """Call `fn(event)` on the publishing thread for every event. It must be cheap and must not block (the hub's
        attention watcher only sets a flag); it wakes no loop, unlike a subscriber queue."""
        with self._lock:
            self._listeners.append(fn)

    def unlisten(self, fn: Callable[[dict[str, Any]], None]) -> None:
        with self._lock:
            if fn in self._listeners:
                self._listeners.remove(fn)

    def publish(self, event: dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subs)
            listeners = list(self._listeners)
        for fn in listeners:
            fn(event)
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

    def scoped(self, repo_id: str) -> "ScopedBus":
        return ScopedBus(self, repo_id)

    def repos(self) -> None:
        """The registry or a repo's state changed (global event, no `repo`)."""
        self.publish({"type": "repos"})


class ScopedBus(_Helpers):
    """A repo's view of the bus: same helpers, every event gets `"repo": repo_id`. Pass it wherever phase-2 code
    took an `EventBus` (runtime, executor, sync)."""

    def __init__(self, parent: EventBus, repo_id: str) -> None:
        self.parent = parent
        self.repo_id = repo_id

    def publish(self, event: dict[str, Any]) -> None:
        self.parent.publish({**event, "repo": self.repo_id})

    def subscribe(self, maxsize: int = 500) -> asyncio.Queue[dict[str, Any]]:
        """Subscribes to the parent (all repos); filter on `repo` yourself."""
        return self.parent.subscribe(maxsize)

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self.parent.unsubscribe(q)

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self.parent.bind_loop(loop)

    def listen(self, fn: Callable[[dict[str, Any]], None]) -> None:
        """Like `EventBus.listen`: called with every event of every repo (check `repo` yourself)."""
        self.parent.listen(fn)

    def unlisten(self, fn: Callable[[dict[str, Any]], None]) -> None:
        self.parent.unlisten(fn)

    def has_subscribers(self) -> bool:
        return self.parent.has_subscribers()


#: what runtime code accepts
Bus = EventBus | ScopedBus
