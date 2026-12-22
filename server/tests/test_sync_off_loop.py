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


def test_a_row_a_move_took_after_the_check_is_not_overwritten(tmp_path):
    """`_upsert` runs in a thread: a move that starts after its per-row check, before the commit, keeps its row."""
    from sqlmodel import Session

    from mifal.db import IssueRow

    h = Harness(tmp_path)
    number = h.issue()
    syncer = Syncer(h.rt)
    syncer._started = 0.0
    active = h.rt.active_graphs()
    syncer._upsert(h.gh.list_open_issues(200), active)  # the row exists, with its labels
    with Session(h.rt.engine) as s:
        before = s.get(IssueRow, number).labels_json
    h.gh.add_labels(number, ["mifal:extra"])  # GitHub now differs from the cached row
    checks: list[int] = []

    def may_touch(n: int, started: float) -> bool:
        checks.append(n)
        return len(checks) == 1  # free at the per-row check, taken by a move before the commit

    h.rt.sync_may_touch = may_touch  # type: ignore[method-assign]
    syncer._upsert(h.gh.list_open_issues(200), active)
    assert checks == [number, number]
    with Session(h.rt.engine) as s:
        assert s.get(IssueRow, number).labels_json == before
