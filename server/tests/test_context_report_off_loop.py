"""#1328: the context report is built in a worker thread, and the history cache is safe for steps that end together."""

from __future__ import annotations

import asyncio
import threading
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

from mifal.runtime import context_report
from mifal.runtime.executor import CONTEXT_JSON, RunExecutor


def _fake(tmp_path: Path):
    ex = RunExecutor.__new__(RunExecutor)
    ex.paths = SimpleNamespace(root=tmp_path / "runtime", project=SimpleNamespace(root=tmp_path))
    ex.redactor = SimpleNamespace(write_text=lambda p, text: Path(p).write_text(text, encoding="utf-8"))
    return ex


def _call(ex, step_dir: Path, step_id: str = "s"):
    brief = SimpleNamespace(sections=[])
    result = SimpleNamespace(session=None, model="m")
    step = SimpleNamespace(id=step_id)
    return ex._record_context(step, step_dir, brief, 100, result, "coder", "Coder")


def test_the_event_loop_runs_while_the_report_is_built(tmp_path, monkeypatch):
    async def main():
        ex = _fake(tmp_path)
        d = tmp_path / "runtime" / "1" / "runs" / "1" / "steps" / "04"
        d.mkdir(parents=True)
        loop = asyncio.get_running_loop()
        reached, release = asyncio.Event(), threading.Event()
        real = context_report.scan

        def scan(*a, **kw):
            loop.call_soon_threadsafe(reached.set)
            release.wait()
            return real(*a, **kw)

        monkeypatch.setattr(context_report, "scan", scan)
        task = asyncio.create_task(_call(ex, d))
        await reached.wait()
        other = asyncio.Event()
        loop.call_soon(other.set)
        await other.wait()  # the loop turns while the report is being built
        assert not task.done()
        release.set()
        await task
        assert (d / CONTEXT_JSON).exists()

    asyncio.run(main())


def test_two_steps_that_end_together_both_get_their_report(tmp_path):
    async def main():
        ex = _fake(tmp_path)
        dirs = []
        for n in ("a", "b"):
            d = tmp_path / "runtime" / "1" / "runs" / "1" / "steps" / n
            d.mkdir(parents=True)
            dirs.append(d)
        await asyncio.gather(*(_call(ex, d, d.name) for d in dirs))
        assert all((d / CONTEXT_JSON).exists() for d in dirs)

    asyncio.run(main())


def test_a_failing_report_does_not_fail_the_step(tmp_path, monkeypatch):
    def boom(*a, **kw):
        raise RuntimeError("no")

    monkeypatch.setattr(context_report, "build", boom)
    asyncio.run(_call(_fake(tmp_path), tmp_path))  # returns normally


def test_scans_and_cache_sweeps_in_parallel_do_not_fail(tmp_path):
    root = tmp_path / "runtime"
    ex = _fake(tmp_path)
    for n in range(5):
        d = root / "1" / "runs" / "1" / "steps" / f"s{n}"
        d.mkdir(parents=True)
        asyncio.run(_call(ex, d, f"s{n}"))
    now = context_report.now_utc() + timedelta(seconds=1)
    errors: list[BaseException] = []

    def scan():
        try:
            for _ in range(30):
                assert len(context_report.scan(root, now=now)) == 5
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=scan, name="run-scan-test") for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
