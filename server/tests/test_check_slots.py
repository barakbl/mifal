"""Machine-wide check slots and the `pytest -n auto` worker cap (runtime/check_slots.py)."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import textwrap

from mifal.runtime import check_slots
from mifal.runtime.check_slots import check_slot, worker_env, xdist_workers


def test_slots_cap_concurrent_holders(tmp_path, monkeypatch):
    monkeypatch.setattr(check_slots, "POLL_S", 0.01)
    running, peak, waits = 0, 0, []

    async def job(i: int) -> None:
        nonlocal running, peak
        async with check_slot(tmp_path, 2, on_wait=lambda: waits.append(i)):
            running += 1
            peak = max(peak, running)
            await asyncio.sleep(0.05)
            running -= 1

    async def main() -> None:
        await asyncio.gather(*(job(i) for i in range(5)))

    asyncio.run(main())
    assert peak == 2
    assert len(waits) == 3  # each waiter is told once


def test_slot_is_released_when_the_body_raises(tmp_path):
    async def main() -> None:
        try:
            async with check_slot(tmp_path, 1):
                raise RuntimeError("boom")
        except RuntimeError:
            pass
        async with asyncio.timeout(1):
            async with check_slot(tmp_path, 1, on_wait=lambda: (_ for _ in ()).throw(AssertionError("waited"))):
                pass

    asyncio.run(main())


def test_no_directory_or_limit_means_no_limit(tmp_path):
    async def main() -> None:
        async with check_slot(None, 1), check_slot(None, 1):
            pass
        async with check_slot(tmp_path, 0), check_slot(tmp_path, 0):
            pass

    asyncio.run(main())
    assert not any(tmp_path.iterdir())


def test_slots_are_shared_with_another_process(tmp_path, monkeypatch):
    """A slot held by another mifal process (`mifal run` next to `mifal ui`) counts too."""
    monkeypatch.setattr(check_slots, "POLL_S", 0.01)
    holder = textwrap.dedent(f"""
        import fcntl, os, sys, time
        fd = os.open({str(tmp_path / "check-0.lock")!r}, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        print("held", flush=True)
        time.sleep(0.4)
    """)
    proc = subprocess.Popen([sys.executable, "-c", holder], stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout is not None and proc.stdout.readline().strip() == "held"
        waited = []

        async def main() -> None:
            async with check_slot(tmp_path, 1, on_wait=lambda: waited.append(True)):
                pass

        asyncio.run(main())
        assert waited == [True]
    finally:
        proc.wait(timeout=5)


def test_xdist_workers_share_the_cpus():
    assert xdist_workers(10) == 3
    assert xdist_workers(2) == 2
    assert xdist_workers(32) == 10


def test_worker_env_keeps_an_explicit_setting(monkeypatch):
    monkeypatch.delenv("PYTEST_XDIST_AUTO_NUM_WORKERS", raising=False)
    assert worker_env({}) == {"PYTEST_XDIST_AUTO_NUM_WORKERS": str(xdist_workers(os.cpu_count()))}
    assert worker_env({"PYTEST_XDIST_AUTO_NUM_WORKERS": "8"}) == {}
    monkeypatch.setenv("PYTEST_XDIST_AUTO_NUM_WORKERS", "6")
    assert worker_env({}) == {}


def test_a_check_gets_its_share_of_the_check_slots():
    assert xdist_workers(10, check_slots=2) == 5
    assert xdist_workers(10, check_slots=4) == 2
    assert xdist_workers(2, check_slots=2) == 2
    assert xdist_workers(10, check_slots=0) == 10  # no slot limit: never divide by zero
    assert xdist_workers(10) == 3  # an agent keeps cpus // 3


def test_worker_env_for_a_check_and_for_an_agent(monkeypatch):
    monkeypatch.delenv("PYTEST_XDIST_AUTO_NUM_WORKERS", raising=False)
    assert worker_env({}, check_slots=2, cpu_count=10) == {"PYTEST_XDIST_AUTO_NUM_WORKERS": "5"}
    assert worker_env({}, cpu_count=10) == {"PYTEST_XDIST_AUTO_NUM_WORKERS": "3"}
    assert worker_env({"PYTEST_XDIST_AUTO_NUM_WORKERS": "8"}, check_slots=2, cpu_count=10) == {}
    monkeypatch.setenv("PYTEST_XDIST_AUTO_NUM_WORKERS", "6")
    assert worker_env({}, check_slots=2, cpu_count=10) == {}
