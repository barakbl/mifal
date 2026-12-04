"""`retro._persist` must not bring back a run that was deleted (#381)."""

from __future__ import annotations

import asyncio
import logging
import shutil

from engine_stubs import Harness

from mifal.runtime import retro

FAIL = [{"match": {"role": "planner"}, "error": "boom"}]


def _executor(h: Harness, n: int):
    class Env:
        index = h.rt.index
        bus = h.rt.bus

    class Ex:
        record = h.record(n)
        paths = h.paths
        env = Env()

    return Ex()


def test_persist_does_not_save_a_deleted_run(tmp_path, caplog):
    async def main():
        h = Harness(tmp_path, responses=FAIL)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        ex = _executor(h, n)
        shutil.rmtree(h.paths.run_dir(str(n), ex.record.seq))
        h.rt.index.remove_ticket(str(n))
        with caplog.at_level(logging.INFO):
            retro._persist(ex)
        assert not h.paths.run_dir(str(n), ex.record.seq).exists()
        assert h.rt.index.latest_for_issue(n) is None
        assert any("is gone" in r.getMessage() for r in caplog.records)
        await h.rt.stop()

    asyncio.run(main())


def test_persist_saves_its_own_copy_of_an_unparseable_run(tmp_path, caplog):
    async def main():
        h = Harness(tmp_path, responses=FAIL)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        ex = _executor(h, n)
        h.paths.run_json(str(n), ex.record.seq).write_text("{not json")
        with caplog.at_level(logging.WARNING):
            retro._persist(ex)
        assert any("saving its own copy" in r.getMessage() for r in caplog.records)
        assert h.rt.index.latest_for_issue(n) is not None
        await h.rt.stop()

    asyncio.run(main())
