from __future__ import annotations

import asyncio
import threading

from engine_stubs import Harness, slow, wait_for

from mifal.runtime.engine import Runtime
from mifal.runtime.slots import RunSlots
from mifal.schemas import RepoSettings
from mifal.settings import save_repo_settings


def test_two_runtimes_share_one_slot(tmp_path):
    async def main():
        slots = RunSlots(lambda: 1)
        hs = [Harness(tmp_path / n, defaults={}, responses=[slow("Planner", 0.3)]) for n in ("a", "b")]
        rts = []
        for h, name in zip(hs, ("a", "b")):
            rt = Runtime(h.project, h.engine, h.bus, ports=h.ports, slots=slots, loops=("scheduler",), repo_id=name)  # type: ignore[arg-type]
            rt.comment_debounce_s, rt.watch_interval_s, rt.tick_s = 0.0, 0.05, 0.05
            rts.append(rt)
            h.rt = rt
        peak = 0
        for rt in rts:
            await rt.start()
        for h in hs:
            h.issue("one")
            h.issue("two")
        for h in hs:
            await h.rt.sync_now()

        def done() -> bool:
            nonlocal peak
            peak = max(peak, slots.running())
            return all(not h.rt.index.active() for h in hs)

        await wait_for(done, timeout=60)
        # a run's record says "succeeded" before its task ends (the executor still flushes the issue comment), so
        # the slot comes back a moment later: wait for the tasks, not just the index
        await wait_for(lambda: done() and slots.running() == 0 and not any(h.rt._run_tasks for h in hs), timeout=30)
        assert peak == 1
        recs = [h.record(n) for h in hs for n in (1, 2)]
        assert all(r.status == "succeeded" for r in recs)
        assert slots.running() == 0
        for rt in rts:
            await rt.stop()

    asyncio.run(main())


def _runtime(h: Harness, slots: RunSlots, repo_id: str) -> Runtime:
    rt = Runtime(h.project, h.engine, h.bus, ports=h.ports, slots=slots, loops=("scheduler",), repo_id=repo_id)  # type: ignore[arg-type]
    rt.comment_debounce_s, rt.watch_interval_s, rt.tick_s = 0.0, 0.05, 0.05
    h.rt = rt
    return rt


def test_stop_with_runs_in_flight_returns_every_slot(tmp_path):
    """Stopping a runtime (hub stop, rename/relocate reopen, missing) must not leak the slots its runs held."""

    async def main():
        slots = RunSlots(lambda: 5)
        h = Harness(tmp_path / "a", defaults={}, responses=[slow("Planner", 30)])
        save_repo_settings(h.project, RepoSettings(max_concurrent=2))  # the default is one run per repo
        rt = _runtime(h, slots, "a")
        await rt.start()
        h.issue("one")
        h.issue("two")
        await rt.sync_now()
        await wait_for(lambda: slots.held("a") == 2, timeout=30)
        await rt.stop()
        assert slots.running() == 0 and slots.waiting() == []
        # the restarted runtime (same key, as after a hub reopen) resumes both runs under the cap
        await rt.start()
        await wait_for(lambda: slots.held("a") == 2, timeout=30)
        await rt.stop()
        assert slots.running() == 0

    asyncio.run(main())


def test_unlaunchable_run_returns_its_slot(tmp_path):
    async def main():
        slots = RunSlots(lambda: 1)
        h = Harness(tmp_path / "a", defaults={})
        rt = _runtime(h, slots, "a")
        await rt.start()
        await rt.pause()
        h.issue("one")
        await rt.sync_now()
        rec = await wait_for(lambda: next(iter(rt.index.active()), None), timeout=30)
        h.paths.run_workflow(rec.ticket, rec.seq).write_text("nodes: [")  # corrupt snapshot -> _launch fails
        await rt.resume()
        await wait_for(lambda: h.record(1).status == "failed", timeout=30)
        assert slots.running() == 0
        await rt.stop()

    asyncio.run(main())


def test_sync_during_the_failed_launch_relabel_does_not_queue_the_issue_again(tmp_path):
    """The run fails before it starts and its labels change in the background: a sync pass in that gap still sees
    the trigger label and no active run. It must leave the issue alone, not queue a second run."""

    async def main():
        slots = RunSlots(lambda: 1)
        h = Harness(tmp_path / "a", defaults={})
        rt = _runtime(h, slots, "a")
        await rt.start()
        await rt.pause()
        h.issue("one")
        await rt.sync_now()
        rec = await wait_for(lambda: next(iter(rt.index.active()), None), timeout=30)
        h.paths.run_workflow(rec.ticket, rec.seq).write_text("nodes: [")  # corrupt snapshot -> _launch fails
        entered, release = threading.Event(), threading.Event()
        real_remove = h.gh.remove_labels

        def held_remove(number, labels):
            entered.set()
            release.wait(10)
            real_remove(number, labels)

        h.gh.remove_labels = held_remove  # type: ignore[method-assign]
        await rt.resume()
        await wait_for(lambda: h.record(1, 1).status == "failed", timeout=30)
        await asyncio.to_thread(entered.wait, 10)
        await rt.sync_now()  # the relabel is still in flight: GitHub still has the trigger label
        release.set()
        await wait_for(lambda: "mifal:ready" not in h.gh.labels_of(1), timeout=30)
        await rt.sync_now()
        assert h.paths.list_seqs("1") == [1]
        await rt.stop()

    asyncio.run(main())


def test_paused_repo_stops_waiting_and_unblocks_others(tmp_path):
    async def main():
        slots = RunSlots(lambda: 1)
        a = Harness(tmp_path / "a", defaults={}, responses=[slow("Planner", 0.5)])
        b = Harness(tmp_path / "b", defaults={})
        rta, rtb = _runtime(a, slots, "a"), _runtime(b, slots, "b")
        await rta.start()
        a.issue("one")
        await rta.sync_now()
        await wait_for(lambda: slots.held("a") == 1, timeout=30)
        await rtb.start()
        b.issue("two")
        await rtb.sync_now()
        await wait_for(lambda: "b" in slots.waiting(), timeout=30)
        await rtb.pause()
        assert "b" not in slots.waiting()  # immediately, not on the next scheduler tick
        await rtb.resume()
        await wait_for(lambda: not rta.index.active() and not rtb.index.active(), timeout=30)
        await wait_for(lambda: slots.running() == 0, timeout=30)
        await rta.stop()
        await rtb.stop()

    asyncio.run(main())
