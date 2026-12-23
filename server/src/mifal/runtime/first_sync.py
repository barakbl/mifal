"""The first GitHub syncs after a start do not all run together (#1275).

At most `FIRST_SYNC_PLACES` repos do their first sync at the same time; the others wait for a place, a repo with a run
to resume first. A place comes back when the sync ends (also when it failed) or after `place_s`, so a slow sync never
holds the others for good. "Sync now" is not gated: only the first pass of a repo's sync loop asks for a place.
The gate logs one INFO line when every first sync of a start is done."""

from __future__ import annotations

import asyncio
import contextlib
import heapq
import itertools
import logging
import time
from collections.abc import AsyncIterator, Callable
from typing import Any

log = logging.getLogger(__name__)

FIRST_SYNC_PLACES = 2
PLACE_SECONDS = 60.0


class _Grant:
    """One place. `release` is idempotent."""

    def __init__(self, gate: FirstSyncGate, key: str) -> None:
        self._gate, self.key = gate, key
        self.timer: Any = None
        self.released = False

    def release(self) -> None:
        if self.released:
            return
        self.released = True
        if self.timer is not None:
            self.timer.cancel()
        self._gate._returned(self)


class FirstSyncGate:
    def __init__(
        self, places: int = FIRST_SYNC_PLACES, place_s: float = PLACE_SECONDS,
        clock: Callable[[], float] = time.monotonic, call_later: Callable[..., Any] | None = None,
    ) -> None:
        self.places, self.place_s, self._clock = places, place_s, clock
        self._call_later = call_later
        self._active = False  # between `begin` and the done line; outside of it nothing waits
        self._sealed = False
        self._started_at = 0.0
        self._expected: set[str] = set()
        self._count = 0
        self._holders: set[_Grant] = set()
        self._waiters: list[tuple[int, int, str, asyncio.Future[_Grant]]] = []
        self._seq = itertools.count()

    @property
    def active(self) -> bool:
        """True from `begin` until the done line: some first sync of this start may still be waiting or running."""
        return self._active

    # ---- the hub's side ---------------------------------------------------------------------

    def begin(self) -> None:
        """A start begins: the clock of the done line runs from here."""
        self._active, self._sealed, self._started_at = True, False, self._clock()
        self._expected.clear()
        self._count = 0

    def seal(self) -> None:
        """Every repo of the start is opened: the done line may come once no first sync is left."""
        self._sealed = True
        self._check_done()

    # ---- the runtime's side -----------------------------------------------------------------

    def expect(self, key: str) -> None:
        if self._active:
            self._expected.add(key)
            self._count += 1

    def forget(self, key: str) -> None:
        """The runtime stopped before its first sync was done."""
        self._expected.discard(key)
        self._check_done()

    @contextlib.asynccontextmanager
    async def place(self, key: str, resumed: bool = False) -> AsyncIterator[None]:
        if not self._active:
            yield
            return
        grant = await self._acquire(key, 0 if resumed else 1)
        try:
            yield
        finally:
            grant.release()

    # ---- inside -----------------------------------------------------------------------------

    async def _acquire(self, key: str, priority: int) -> _Grant:
        loop = asyncio.get_running_loop()
        if len(self._holders) < self.places and not self._waiters:
            return self._grant(key)
        fut: asyncio.Future[_Grant] = loop.create_future()
        heapq.heappush(self._waiters, (priority, next(self._seq), key, fut))
        try:
            return await fut
        except BaseException:
            if fut.done() and not fut.cancelled():  # granted at the moment of the cancel: give it back
                fut.result().release()
            else:
                self._expected.discard(key)
                self._check_done()
            raise

    def _grant(self, key: str) -> _Grant:
        grant = _Grant(self, key)
        self._holders.add(grant)
        later = self._call_later or asyncio.get_running_loop().call_later
        grant.timer = later(self.place_s, grant.release)
        return grant

    def _returned(self, grant: _Grant) -> None:
        self._holders.discard(grant)
        self._expected.discard(grant.key)
        while self._waiters and len(self._holders) < self.places:
            _, _, key, fut = heapq.heappop(self._waiters)
            if not fut.done():
                fut.set_result(self._grant(key))
        self._check_done()

    def _check_done(self) -> None:
        if self._active and self._sealed and not self._expected and not self._holders:
            self._active = False
            log.info(
                "first syncs done in %.1fs since the start (%d repos)", self._clock() - self._started_at, self._count,
            )
