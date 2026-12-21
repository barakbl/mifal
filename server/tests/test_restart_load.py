"""#1275: the measurement of the cause. Counts calculations for a burst of page loads (several repos), without and
with the shared calculation, and the first syncs that run together without and with the gate. No clock."""

from __future__ import annotations

import asyncio

from mifal.runtime.first_sync import FirstSyncGate
from mifal.shared_calc import SharedCalc

REPOS = 8
PAGES = 12  # open pages that reload when the server is back


async def _inline(fn):
    return await fn()


class Calc:
    def __init__(self) -> None:
        self.calls = 0
        self.running = 0
        self.peak = 0

    async def __call__(self) -> int:
        self.calls += 1
        self.running += 1
        self.peak = max(self.peak, self.running)
        for _ in range(3):  # the work yields, so the other requests arrive meanwhile
            await asyncio.sleep(0)
        self.running -= 1
        return self.calls


def test_a_burst_of_page_loads_calculates_once_not_once_per_page():
    async def main():
        plain = Calc()
        await asyncio.gather(*(plain() for _ in range(PAGES * 2)))  # `/api/repos` + `/api/attention` per page, as before
        assert (plain.calls, plain.peak) == (PAGES * 2, PAGES * 2)  # every request calculated, all at once

        shared, calc = Calc(), SharedCalc(_inline)
        await asyncio.gather(*(calc.get("repos", shared) for _ in range(PAGES)))
        assert shared.peak == 1  # never two together
        assert shared.calls <= 2  # the running one and one shared next one

    asyncio.run(main())


def test_first_syncs_of_all_repos_do_not_run_together_with_the_gate():
    async def sync(gate: FirstSyncGate | None, key: str, c: Calc) -> None:
        if gate is None:
            await c()
            return
        gate.expect(key)
        async with gate.place(key, False):
            await c()

    async def main():
        free = Calc()
        await asyncio.gather(*(sync(None, f"r{i}", free) for i in range(REPOS)))
        assert free.peak == REPOS  # before: all first syncs at once

        gated = Calc()
        gate = FirstSyncGate()
        gate.begin()
        await asyncio.gather(*(sync(gate, f"r{i}", gated) for i in range(REPOS)))
        gate.seal()
        assert gated.calls == REPOS and gated.peak <= 2

    asyncio.run(main())
