"""Issue #829: the generic run hold (kind `stack` | `inspector`): it pauses a live run and Resume lets it go on; the stack
actions refuse an inspector hold and the stack's own healing leaves it alone."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from engine_stubs import Harness, wait_for

from mifal.runtime.runindex import now_iso
from mifal.schemas import StackHold


def make(tmp_path, responses: list[dict[str, Any]] | None = None) -> Harness:
    return Harness(tmp_path, defaults={}, responses=responses or [], runtime_settings={"max_concurrent": 2})


def hold(reason: str = "its plan builds on a changed file") -> StackHold:
    return StackHold(kind="inspector", reason=reason, since=now_iso(), umbrella=9, suggestion="inspector:9:pause:2:abc")


def test_an_inspector_hold_pauses_a_live_run_and_resume_goes_on(tmp_path):
    async def main():
        h = make(tmp_path, [{"match": {"role": "coder"}, "edits": [{"path": "f.txt", "content": "x\n"}], "delay_s": 3}])
        n = h.issue("slow ticket")
        await h.rt.start()
        await h.rt.sync_now()
        await wait_for(lambda: h.rt.index.latest_for_issue(n) is not None and h.record(n).status == "running"
                       and any(s.role == "coder" and s.status == "running" for s in h.record(n).steps))
        await h.rt.stack.hold_run(h.record(n), hold())
        rec = h.record(n)
        assert rec.status == "waiting" and rec.waiting_step is None and not h.rt._run_tasks
        assert rec.stack_hold is not None and rec.stack_hold.kind == "inspector" and rec.stack_hold.umbrella == 9
        assert rec.error is not None and rec.error.reason == "run_held"
        assert "mifal:failed" not in h.gh.labels_of(n)
        assert [e["message"] for e in h.events(n) if e["type"] == "run.held"] == ["its plan builds on a changed file"]
        assert rec.stack_hold.card_text() == "Paused by the umbrella inspector: its plan builds on a changed file"
        await h.rt.release_hold(n)
        assert h.record(n).stack_hold is None
        await wait_for(lambda: h.record(n).status == "succeeded")
        assert any(e["type"] == "run.released" for e in h.events(n, 1))
        await h.rt.stop()

    asyncio.run(main())


def test_the_stack_actions_refuse_an_inspector_hold_and_the_healing_ignores_it(tmp_path):
    async def main():
        h = make(tmp_path, [{"match": {"role": "coder"}, "edits": [{"path": "f.txt", "content": "x\n"}], "delay_s": 3}])
        n = h.issue("slow ticket")
        await h.rt.start()
        await h.rt.sync_now()
        await wait_for(lambda: h.rt.index.latest_for_issue(n) is not None and h.record(n).status == "running"
                       and any(s.role == "coder" and s.status == "running" for s in h.record(n).steps))
        await h.rt.stack.hold_run(h.record(n), hold())
        for call in (h.rt.stack_retry_blocker, h.rt.stack_unstack, h.rt.stack_cancel):
            with pytest.raises(ValueError, match="not paused on a failed blocker"):
                await call(n)
        await h.rt.stack.tick()  # a tick never resumes an inspector hold
        assert h.record(n).stack_hold is not None and h.record(n).status == "waiting"
        await h.rt.release_hold(n)
        with pytest.raises(ValueError, match="not paused by the umbrella inspector"):
            await h.rt.release_hold(n)  # nothing to release now
        await h.rt.stop()

    asyncio.run(main())


def test_a_stack_hold_is_refused_by_release_hold(tmp_path):
    async def main():
        h = make(tmp_path)
        n = h.issue("ticket")
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        rec.stack_hold = StackHold(blocker=1, reason="Blocker #1 failed", since=now_iso())
        from mifal.runtime.runindex import save_record

        save_record(h.paths, rec)
        h.rt.index.upsert(rec)
        with pytest.raises(ValueError, match="not paused by the umbrella inspector"):
            await h.rt.release_hold(n)
        assert h.record(n).stack_hold is not None
        await h.rt.stop()

    asyncio.run(main())
