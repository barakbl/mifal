"""#1275: the measurement of the cause. Counts, on a real hub with several repos, the attention builds for a burst of page
loads without and with the shared calculation, and the first syncs that run together without and with the gate. No clock.
Result: without sharing every request builds the whole list (PAGES builds); with it at most 2. Not measured here: what
makes `engine._schedule` slow (out of scope; the next restart's "first syncs done" log line is the comparison)."""

from __future__ import annotations

import asyncio

from mifal.runtime.first_sync import FirstSyncGate

REPOS = 8
PAGES = 12  # open pages that reload when the server is back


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


def test_a_burst_of_page_loads_calculates_once_not_once_per_page(client, tmp_path, monkeypatch):
    """The real hub with REPOS registered repos: how often the attention list is built for a burst of reloading pages.
    Before (`hub.summaries` per request) every request builds it; after (`summaries_shared`) at most twice."""
    from api_helpers import add_repo_dir

    from mifal import attention as attention_mod

    hub = client.app.state.hub
    for i in range(REPOS):
        add_repo_dir(client, tmp_path / f"repo{i}", f"r{i}")
    builds: list[int] = []
    real = attention_mod.build

    def spy(*a, **kw):
        builds.append(1)
        return real(*a, **kw)

    monkeypatch.setattr(attention_mod, "build", spy)

    async def before():
        # what each request did before: its own calculation in a thread, all at once
        await asyncio.gather(*(asyncio.to_thread(hub.summaries) for _ in range(PAGES)))

    async def after():
        results = await asyncio.gather(*(hub.summaries_shared() for _ in range(PAGES)))
        assert all(len(r.repos) == len(results[0].repos) for r in results)

    client.portal.call(before)
    assert len(builds) == PAGES  # the cause: every page load calculated the whole list again
    builds.clear()
    client.portal.call(after)
    assert 1 <= len(builds) <= 2  # the running one and one shared next one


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
