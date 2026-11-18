from __future__ import annotations

import asyncio

from engine_stubs import Harness, slow, wait_for
from mifal.runtime.engine import Runtime
from mifal.runtime.slots import RunSlots


def test_two_runtimes_share_one_slot(tmp_path):
    async def main():
        slots = RunSlots(lambda: 1)
        hs = [Harness(tmp_path / n, defaults={}, responses=[slow("Planner", 0.3)]) for n in ("a", "b")]
        rts = []
        for h, name in zip(hs, ("a", "b")):
            rt = Runtime(h.project, h.engine, h.bus, ports=h.ports, slots=slots, repo_id=name)  # type: ignore[arg-type]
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
        assert peak == 1
        recs = [h.record(n) for h in hs for n in (1, 2)]
        assert all(r.status == "succeeded" for r in recs)
        assert slots.running() == 0
        for rt in rts:
            await rt.stop()

    asyncio.run(main())
