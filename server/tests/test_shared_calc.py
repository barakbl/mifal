"""#1275: one calculation for everyone who asks at the same time (no cache by time)."""

from __future__ import annotations

import asyncio
import threading

import pytest

from mifal import attention as attention_mod
from mifal.shared_calc import SharedCalc


async def _inline(fn):
    return await fn()


async def _turns(n: int = 5) -> None:
    for _ in range(n):
        await asyncio.sleep(0)


class Counter:
    """A calculation that waits on an event; every call is numbered."""

    def __init__(self) -> None:
        self.calls = 0
        self.started = [asyncio.Event() for _ in range(4)]
        self.release = [asyncio.Event() for _ in range(4)]

    async def __call__(self) -> int:
        self.calls += 1
        n = self.calls
        self.started[n - 1].set()
        await self.release[n - 1].wait()
        return n


def test_ten_requests_during_one_calculation_share_one_more():
    async def main():
        calc, c = SharedCalc(_inline), Counter()
        first = asyncio.create_task(calc.get("repos", c))
        await c.started[0].wait()
        waiting = [asyncio.create_task(calc.get("repos", c)) for _ in range(10)]
        await _turns()
        assert c.calls == 1  # the next one waits for the running one
        c.release[0].set()
        await c.started[1].wait()
        c.release[1].set()
        assert await first == 1  # the first caller got its own calculation
        assert await asyncio.gather(*waiting) == [2] * 10  # and nobody got the running one's result
        assert c.calls == 2

    asyncio.run(main())


def test_different_keys_are_not_mixed():
    async def main():
        calc, a, b = SharedCalc(_inline), Counter(), Counter()
        ta = asyncio.create_task(calc.get("attention:a", a))
        tb = asyncio.create_task(calc.get("attention:b", b))
        await a.started[0].wait()
        await b.started[0].wait()  # a different key runs at the same time
        a.release[0].set()
        b.release[0].set()
        assert (await ta, await tb) == (1, 1)
        assert (a.calls, b.calls) == (1, 1)

    asyncio.run(main())


def test_a_change_made_while_a_calculation_runs_is_in_the_next_answer():
    async def main():
        data = {"v": "old"}
        gate = asyncio.Event()
        read: list[str] = []

        async def calc_fn():
            seen = data["v"]  # read first, like a calculation that has already read the data
            read.append(seen)
            if len(read) == 1:
                await gate.wait()
            return seen

        calc = SharedCalc(_inline)
        first = asyncio.create_task(calc.get("repos", calc_fn))
        while not read:
            await asyncio.sleep(0)
        data["v"] = "new"  # the change
        after = asyncio.create_task(calc.get("repos", calc_fn))  # sent after the change
        await _turns()
        gate.set()
        assert await first == "old"
        assert await after == "new"

    asyncio.run(main())


def test_an_error_reaches_the_waiters_and_is_not_kept():
    async def main():
        calc = SharedCalc(_inline)
        release = asyncio.Event()
        calls = []

        async def fails():
            calls.append(1)
            await release.wait()
            raise ValueError("boom")

        async def fine():
            calls.append(2)
            return "ok"

        first = asyncio.create_task(calc.get("k", fails))
        await _turns()
        waiting = [asyncio.create_task(calc.get("k", fails)) for _ in range(3)]
        await _turns()
        release.set()
        with pytest.raises(ValueError):
            await first
        # the second calculation runs the same function: it fails as well, for all three who shared it
        results = await asyncio.gather(*waiting, return_exceptions=True)
        assert all(isinstance(r, ValueError) for r in results)
        assert len(calls) == 2
        assert await calc.get("k", fine) == "ok"  # nothing is kept: the next request calculates again

    asyncio.run(main())


def test_a_cancelled_caller_does_not_stop_the_others():
    async def main():
        calc, c = SharedCalc(_inline), Counter()
        first = asyncio.create_task(calc.get("k", c))
        await c.started[0].wait()
        other = asyncio.create_task(calc.get("k", c))
        await _turns()
        first.cancel()
        c.release[0].set()
        await c.started[1].wait()
        c.release[1].set()
        assert await other == 2

    asyncio.run(main())


# -- the hub's two lists ----------------------------------------------------------------------


@pytest.fixture
def hub(client):
    return client.app.state.hub


def test_the_attention_list_is_shared_per_repo_argument(hub, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    calls: list[str | None] = []
    real = attention_mod.build

    def spy(h, repo=None):
        calls.append(repo)
        if len(calls) == 1:
            entered.set()
            assert release.wait(30)
        return real(h, repo)

    monkeypatch.setattr(attention_mod, "build", spy)

    async def main():
        first = asyncio.create_task(hub.attention_shared(None))
        while not entered.is_set():
            await asyncio.sleep(0)
        same = [asyncio.create_task(hub.attention_shared(None)) for _ in range(10)]
        await _turns()
        assert calls == [None]
        release.set()
        results = await asyncio.gather(first, *same)
        assert len(results) == 11
        assert calls == [None, None]  # exactly one more
        assert len({id(r) for r in results[1:]}) == 1  # all 10 got the one result
        await hub.attention_shared("some-repo")
        assert calls == [None, None, "some-repo"]  # another argument is another calculation

    asyncio.run(main())


def test_the_repo_list_is_shared(hub, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    calls: list[int] = []
    real = type(hub).summaries

    def spy(self):
        calls.append(1)
        if len(calls) == 1:
            entered.set()
            assert release.wait(30)
        return real(self)

    monkeypatch.setattr(type(hub), "summaries", spy)

    async def main():
        first = asyncio.create_task(hub.summaries_shared())
        while not entered.is_set():
            await asyncio.sleep(0)
        same = [asyncio.create_task(hub.summaries_shared()) for _ in range(10)]
        await _turns()
        assert len(calls) == 1
        release.set()
        results = await asyncio.gather(first, *same)
        assert len(calls) == 2
        assert len({id(r) for r in results[1:]}) == 1

    asyncio.run(main())
