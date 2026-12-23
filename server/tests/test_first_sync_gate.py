"""#1275: the first GitHub syncs after a start run two at a time; "Sync now" and resuming never wait."""

from __future__ import annotations

import asyncio
import logging

import pytest

from mifal.runtime.first_sync import FirstSyncGate


class FakeTimers:
    """`call_later` that fires when the test says so."""

    def __init__(self) -> None:
        self.pending: list[tuple[float, object]] = []

    def __call__(self, delay, fn):
        entry = [delay, fn, False]
        self.pending.append(entry)  # type: ignore[arg-type]

        class Handle:
            def cancel(self_inner):
                entry[2] = True

        return Handle()

    def fire_all(self) -> None:
        for _, fn, cancelled in list(self.pending):  # type: ignore[misc]
            if not cancelled:
                fn()  # type: ignore[operator]


async def _turns(n: int = 8) -> None:
    for _ in range(n):
        await asyncio.sleep(0)


class Syncs:
    """A first sync per repo, held by an event; records the most that ran together."""

    def __init__(self, gate: FirstSyncGate, fail: set[str] = frozenset()) -> None:  # type: ignore[assignment]
        self.gate, self.fail = gate, fail
        self.running: set[str] = set()
        self.peak = 0
        self.order: list[str] = []
        self.finished: list[str] = []
        self.hold = {}

    async def first_sync(self, key: str, resumed: bool = False) -> None:
        self.gate.expect(key)
        self.hold[key] = asyncio.Event()
        async with self.gate.place(key, resumed):
            self.running.add(key)
            self.order.append(key)
            self.peak = max(self.peak, len(self.running))
            try:
                await self.hold[key].wait()
                if key in self.fail:
                    raise RuntimeError("sync failed")
            finally:
                self.running.discard(key)
                self.finished.append(key)


def test_never_more_than_two_run_together_resuming_first_and_a_failure_does_not_stop_the_rest(caplog):
    caplog.set_level(logging.INFO, logger="mifal.runtime.first_sync")

    async def main():
        gate = FirstSyncGate(clock=iter([10.0, 14.5]).__next__, call_later=FakeTimers())
        gate.begin()
        syncs = Syncs(gate, fail={"b"})
        keys = ["a", "b", "c", "d", "e"]
        tasks = []
        for k in keys:  # `e` has a run to resume and arrives last
            tasks.append(asyncio.create_task(syncs.first_sync(k, resumed=(k == "e"))))
            await _turns()
        gate.seal()
        assert syncs.running == {"a", "b"}  # the first two took the places
        syncs.hold["a"].set()
        await _turns()
        assert "e" in syncs.running  # the one with a run to resume goes before c and d
        for k in ["b", "e", "c", "d"]:
            while k not in syncs.running:
                await _turns()
            syncs.hold[k].set()
            await _turns()
        results = await asyncio.gather(*tasks, return_exceptions=True)
        assert sorted(syncs.finished) == keys  # all five finish
        assert sum(isinstance(r, RuntimeError) for r in results) == 1  # the failing one stopped nobody
        assert syncs.peak == 2

    asyncio.run(main())
    done = [r.getMessage() for r in caplog.records if "first syncs done" in r.getMessage()]
    assert done == ["first syncs done in 4.5s since the start (5 repos)"]  # once, although one sync failed


def test_a_slow_sync_gives_its_place_back():
    async def main():
        timers = FakeTimers()
        gate = FirstSyncGate(call_later=timers)
        gate.begin()
        syncs = Syncs(gate)
        tasks = [asyncio.create_task(syncs.first_sync(k)) for k in "abc"]
        await _turns()
        assert syncs.running == {"a", "b"}
        timers.fire_all()  # the place time of a and b is over (their syncs still run)
        await _turns()
        assert "c" in syncs.running
        assert syncs.peak == 3  # the sync goes on; only its place came back
        for k in "abc":
            syncs.hold[k].set()
        await asyncio.gather(*tasks)

    asyncio.run(main())


def test_the_gate_waits_for_seal_and_logs_once(caplog):
    caplog.set_level(logging.INFO, logger="mifal.runtime.first_sync")

    async def main():
        gate = FirstSyncGate()
        gate.begin()
        syncs = Syncs(gate)
        t = asyncio.create_task(syncs.first_sync("a"))
        await _turns()
        syncs.hold["a"].set()
        await t
        assert not [r for r in caplog.records if "first syncs done" in r.getMessage()]  # not sealed yet
        gate.seal()
        gate.seal()
        late = asyncio.create_task(syncs.first_sync("late"))  # a repo added after the line: no wait, no second line
        await _turns()
        syncs.hold["late"].set()
        await late

    asyncio.run(main())
    assert len([r for r in caplog.records if "first syncs done" in r.getMessage()]) == 1


def test_a_stopped_runtime_does_not_hold_the_done_line(caplog):
    caplog.set_level(logging.INFO, logger="mifal.runtime.first_sync")
    gate = FirstSyncGate()
    gate.begin()
    gate.expect("gone")
    gate.seal()
    assert not caplog.records
    gate.forget("gone")
    assert len([r for r in caplog.records if "first syncs done" in r.getMessage()]) == 1


def test_without_begin_nothing_waits():
    async def main():
        gate = FirstSyncGate()
        async with gate.place("a"), gate.place("b"), gate.place("c"):
            pass

    asyncio.run(main())


def test_sync_now_does_not_wait_for_the_first_syncs(tmp_path):
    from engine_stubs import Harness, wait_for

    async def main():
        h = Harness(tmp_path, loops=("sync", "scheduler", "merge"))
        gate = FirstSyncGate(places=1, call_later=FakeTimers())
        gate.begin()
        rt = h.rt
        rt.first_sync_gate = gate
        holder = gate.place("other")
        await holder.__aenter__()  # the only place is taken by another repo's first sync
        try:
            await rt.start()
            gate.seal()
            await wait_for(lambda: len(gate._waiters) == 1)  # the first pass of the loop waits for a place
            assert rt._loops  # the scheduler and the merge line started as always
            h.issue()
            status = await rt.sync_now()  # "Sync now" does not wait
            assert status is not None
            assert len(gate._waiters) == 1  # and the first pass still waits
        finally:
            await holder.__aexit__(None, None, None)
            await rt.stop()

    asyncio.run(main())


@pytest.mark.parametrize("fail", [set(), {"a"}])
def test_the_follow_up_pass_waits_for_the_first_syncs_and_starts_when_one_failed(tmp_path, monkeypatch, fail):
    from engine_stubs import Harness

    from mifal import followup_triage

    async def main():
        rt = Harness(tmp_path).rt
        gate = FirstSyncGate(call_later=FakeTimers())
        rt.first_sync_gate = gate
        ran: list[int] = []

        async def fake_tick(r):
            ran.append(1)

        monkeypatch.setattr(followup_triage, "tick", fake_tick)
        gate.begin()
        syncs = Syncs(gate, fail=fail)
        task = asyncio.create_task(syncs.first_sync("a"))
        await _turns()
        gate.seal()
        await rt._follow_up_triage_tick()
        assert ran == [] and gate.active  # the first sync is still going
        syncs.hold["a"].set()
        await asyncio.gather(task, return_exceptions=True)
        assert not gate.active
        await rt._follow_up_triage_tick()
        assert ran == [1]

    asyncio.run(main())
