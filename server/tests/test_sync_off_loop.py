"""#1307: a sync pass's database writes run in a worker thread, so a write waiting for the lock stops no page."""

from __future__ import annotations

import asyncio
import sqlite3

from engine_stubs import Harness

from mifal.runtime.sync import Syncer


def test_the_event_loop_runs_while_upsert_waits_for_the_write_lock(tmp_path, monkeypatch):
    async def main():
        h = Harness(tmp_path)
        h.issue()
        loop = asyncio.get_running_loop()
        reached, other_task_ran = asyncio.Event(), asyncio.Event()
        real = Syncer._upsert

        def upsert(self, *args, **kw):
            loop.call_soon_threadsafe(reached.set)  # the next write waits for the lock
            return real(self, *args, **kw)

        monkeypatch.setattr(Syncer, "_upsert", upsert)
        lock = sqlite3.connect(h.project.db_path, timeout=0, isolation_level=None)
        lock.execute("BEGIN IMMEDIATE")
        try:
            sync = asyncio.create_task(Syncer(h.rt).run())
            await reached.wait()
            loop.call_soon(other_task_ran.set)
            await other_task_ran.wait()  # the loop still turns while the write waits
            assert not sync.done()
        finally:
            lock.execute("ROLLBACK")
            lock.close()
        await sync  # ends normally once the lock is free

    asyncio.run(main())

