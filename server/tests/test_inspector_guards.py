"""Issue #882: `inspector.watch` respects the umbrellas toggle; a pending replan starts a run only at the replan boundary."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from api_helpers import set_features
from test_inspector_actions import umbrella_with_waiting_sibling

from mifal.home import open_home
from mifal.runtime import inspector


def test_watch_is_a_no_op_with_the_umbrellas_toggle_off(tmp_path, monkeypatch):
    async def main():
        h, _spy, _b, _a, _u = await umbrella_with_waiting_sibling(tmp_path)
        seen: list[Any] = []
        monkeypatch.setattr(inspector, "_watch_one", lambda rt, record: seen.append(record.ticket))
        inspector.watch(h.rt)
        assert seen, "control: with the toggle on the open umbrella run is watched"
        seen.clear()
        set_features(open_home(), umbrellas=False)
        inspector.watch(h.rt)
        assert seen == []
        await h.rt.stop()

    asyncio.run(main())


def test_a_pending_replan_starts_a_run_only_when_the_run_stopped_at_the_boundary(tmp_path, monkeypatch):
    async def main():
        h, _spy, _b, _a, _u = await umbrella_with_waiting_sibling(tmp_path)
        rt = h.rt
        started: list[int] = []

        async def fake_start(number: int, cancelled: object = None, umbrella: object = None) -> None:
            started.append(number)

        monkeypatch.setattr(rt, "_start_replan", fake_start)
        cases = [("7", SimpleNamespace(replanned=True), [7]),  # stopped at the replan boundary
                 ("8", SimpleNamespace(replanned=False), []),  # owner cancel or failed/finished on its own
                 ("9", None, [])]  # no executor left
        for ticket, executor, expect in cases:
            key = (ticket, 1)
            rt._executors[key] = executor  # noqa: SLF001
            rt._replans[key] = None  # noqa: SLF001
            started.clear()
            rt._run_done(key)  # noqa: SLF001
            await asyncio.gather(*list(rt._background))  # noqa: SLF001 - the side job the run end spawned
            assert key not in rt._replans, ticket  # noqa: SLF001 - the key is always discarded
            assert started == expect, ticket
        await h.rt.stop()

    asyncio.run(main())
