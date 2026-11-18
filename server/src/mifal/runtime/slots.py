"""Global cap on concurrently running runs across every repo of a hub (docs/multirepo.md §4).

Each repo's scheduler asks `acquire(repo_id, wanted)` and gets up to `wanted` slots. A repo that got fewer than
it asked for becomes *waiting*. A grant never takes the slots that waiting repos ranked ahead need, where the rank
is (slots held now, waiting since): the repo running the fewest runs goes first, ties by who waited longest — so a
busy repo cannot starve the others and freed slots spread round-robin. `release` wakes subscribers so waiting
repos re-ask.

Single event loop only (no locking); `total` is read on every call so a settings change applies immediately.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable


class RunSlots:
    def __init__(self, total: Callable[[], int]) -> None:
        self._total = total
        self._held: dict[str, int] = {}
        #: repo id -> order of its first unmet ask (monotonic counter; lower waited longer)
        self._waiting: dict[str, int] = {}
        self._counter = itertools.count()
        self._subs: list[Callable[[], None]] = []

    def total(self) -> int:
        return max(1, int(self._total()))

    def running(self) -> int:
        return sum(self._held.values())

    def held(self, repo_id: str) -> int:
        return self._held.get(repo_id, 0)

    def free(self) -> int:
        return max(0, self.total() - self.running())

    def waiting(self) -> list[str]:
        """Repo ids waiting for slots, longest-waiting first."""
        return sorted(self._waiting, key=self._waiting.__getitem__)

    def acquire(self, repo_id: str, wanted: int) -> int:
        """Grant up to `wanted` slots to `repo_id`; returns how many were granted (0..wanted)."""
        if wanted <= 0:
            self._waiting.pop(repo_id, None)
            return 0
        me = (self.held(repo_id), self._waiting.get(repo_id, next(self._counter)))
        ahead = sum(1 for r, order in self._waiting.items() if r != repo_id and (self.held(r), order) < me)
        granted = max(0, min(wanted, self.free() - ahead))
        if granted:
            self._held[repo_id] = self.held(repo_id) + granted
        if granted < wanted:
            if repo_id not in self._waiting:
                self._waiting[repo_id] = me[1]
        else:
            self._waiting.pop(repo_id, None)
        return granted

    def release(self, repo_id: str, n: int = 1) -> None:
        left = self.held(repo_id) - n
        if left > 0:
            self._held[repo_id] = left
        else:
            self._held.pop(repo_id, None)
        for fn in list(self._subs):
            fn()

    def forget(self, repo_id: str) -> None:
        """A repo stopped (removed / missing): drop its wait entry. Held slots are released by its runs ending."""
        self._waiting.pop(repo_id, None)

    def subscribe(self, fn: Callable[[], None]) -> Callable[[], None]:
        """`fn()` runs after every release (wake a scheduler). Returns an unsubscribe function."""
        self._subs.append(fn)
        return lambda: self._subs.remove(fn) if fn in self._subs else None
