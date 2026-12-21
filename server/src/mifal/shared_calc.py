"""One calculation for everyone who asks at the same time (#1275).

Per key at most one calculation runs. A caller that arrives while it runs does not get its result (it may have read
the data before a change the caller just made): all such callers share ONE next calculation, which starts when the
running one ends. An error reaches everyone waiting for that calculation and is not kept. No cache by time.
Lives on one event loop; the calculation itself runs where `run` puts it (the hub's thread pool)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, Generic, TypeVar

T = TypeVar("T")


class _Flight:
    __slots__ = ("running", "queued", "queued_fn")

    def __init__(self) -> None:
        self.running: asyncio.Future[Any] | None = None
        self.queued: asyncio.Future[Any] | None = None
        self.queued_fn: Callable[[], Any] | None = None


class SharedCalc(Generic[T]):
    def __init__(self, run: Callable[[Callable[[], Any]], Awaitable[Any]]) -> None:
        self._run = run
        self._flights: dict[str, _Flight] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    async def get(self, key: str, fn: Callable[[], T]) -> T:
        flight = self._flights.setdefault(key, _Flight())
        if flight.running is None:
            group = asyncio.get_running_loop().create_future()
            flight.running = group
            self._start(key, flight, group, fn)
        else:
            if flight.queued is None:
                flight.queued = asyncio.get_running_loop().create_future()
                flight.queued_fn = fn
            group = flight.queued
        return await asyncio.shield(group)  # a cancelled caller must not cancel the others' calculation

    def _start(self, key: str, flight: _Flight, group: asyncio.Future[Any], fn: Callable[[], Any]) -> None:
        task = asyncio.get_running_loop().create_task(self._work(key, flight, group, fn), name="mifal-shared-calc")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _work(self, key: str, flight: _Flight, group: asyncio.Future[Any], fn: Callable[[], Any]) -> None:
        try:
            result = await self._run(fn)
        except BaseException as exc:  # noqa: BLE001 - handed to every waiter, then dropped
            self._finish(key, flight, group, error=exc)
            if not isinstance(exc, Exception):
                raise
        else:
            self._finish(key, flight, group, result=result)

    def _finish(
        self, key: str, flight: _Flight, group: asyncio.Future[Any], *, result: Any = None, error: BaseException | None = None
    ) -> None:
        flight.running = None
        if not group.done():
            if error is not None:
                group.set_exception(error)
                group.exception()  # mark retrieved: every waiter may have been cancelled
            else:
                group.set_result(result)
        nxt, fn = flight.queued, flight.queued_fn
        flight.queued = flight.queued_fn = None
        if nxt is not None and fn is not None:
            flight.running = nxt
            self._start(key, flight, nxt, fn)
        else:
            self._flights.pop(key, None)
