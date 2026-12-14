"""#833: a running Tests step is saved as a test step before its command runs, so the saved record carries its progress."""

from __future__ import annotations

import asyncio

from engine_stubs import Harness, ScriptedChecks, wait_for

from mifal.runtime import progress
from mifal.runtime.ports import CheckRequest


class BlockingChecks(ScriptedChecks):
    """Holds the test check (the one with a progress file) until the test lets it go."""

    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.during: list[str] = []

    async def run(self, req: CheckRequest):
        if req.progress_file is not None:
            assert req.on_progress is not None
            req.on_progress({"total": 10, "done": 4, "failed": 0})
            self.started.set()
            await self.release.wait()
        return await super().run(req)


def test_a_running_test_step_is_saved_with_its_kind_and_shows_its_progress(tmp_path):
    async def main():
        h = Harness(tmp_path)
        h.checks = BlockingChecks()
        h.ports.checks = h.checks  # type: ignore[assignment]
        await h.rt.start()
        n = h.issue()
        task = asyncio.create_task(h.run_to_idle())
        try:
            await wait_for(h.checks.started.is_set)
            rec = h.record(n)  # the saved run.json: nothing else in the run has saved since the step started
            running = [s for s in rec.steps if s.status == "running"]
            assert [s.check_kind for s in running] == ["test"]
            live = progress.for_run(h.project.root, rec)
            assert live[running[0].id]["done"] == 4
        finally:
            h.checks.release.set()
            await task
        assert h.record(n).status == "succeeded"
        await h.rt.stop()

    asyncio.run(main())
