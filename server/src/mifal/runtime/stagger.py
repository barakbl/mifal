"""Staggered start of the reviewers of one round: the first one starts alone, so the others read its prompt cache.

The members are step ids in graph order. A member calls `enter` right before it starts its agent session and `leave`
when it ends or is skipped (path filter, kept approval, an error before the call). The first member that enters is the
leader: it starts at once. The others wait until the leader's first model response (`first_response`), the timeout, or
the leader's end, whichever comes first, so the added wait is never longer than `timeout_s`.
"""
from __future__ import annotations

import asyncio


class StaggerGate:
    def __init__(self, members: list[str], timeout_s: float = 20.0) -> None:
        self._members = list(members)
        self._timeout_s = timeout_s
        self._resolved: set[str] = set()  # left, or entered
        self._entered: set[str] = set()
        self._leader: str | None = None
        self._released = asyncio.Event()
        self._changed = asyncio.Event()
        self._timer: asyncio.TimerHandle | None = None

    @property
    def released(self) -> bool:
        return self._released.is_set()

    def _earlier_resolved(self, step_id: str) -> bool:
        for m in self._members:
            if m == step_id:
                return True
            if m not in self._resolved:
                return False
        return True

    async def enter(self, step_id: str) -> None:
        """Wait for this member's turn; returns when it may start its agent session."""
        if step_id not in self._members or step_id in self._entered:  # a retry of the same step starts at once
            return
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._timeout_s * len(self._members)  # a member that vanished must not block us
        while not self._earlier_resolved(step_id):
            self._changed.clear()
            if self._earlier_resolved(step_id):
                break
            try:
                await asyncio.wait_for(self._changed.wait(), max(deadline - loop.time(), 0))
            except TimeoutError:
                break
        self._entered.add(step_id)
        self._resolved.add(step_id)
        self._changed.set()
        if self._leader is None:
            self._leader = step_id
            self._timer = asyncio.get_running_loop().call_later(self._timeout_s, self.release)
            return
        await self._released.wait()

    def is_leader(self, step_id: str) -> bool:
        return self._leader == step_id

    def leave(self, step_id: str) -> None:
        """This member ended or was skipped. If it was the leader, the others start now."""
        self._resolved.add(step_id)
        self._changed.set()
        if self._leader == step_id:
            self.release()

    def first_response(self) -> None:
        self.release()

    def release(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        self._released.set()
