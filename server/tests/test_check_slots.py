"""Machine-wide check slots and the `pytest -n auto` worker cap (runtime/check_slots.py)."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import textwrap
from types import SimpleNamespace

from engine_stubs import wait_for

from mifal.runtime import check_slots
from mifal.runtime.check_slots import UNSLOTTED_KINDS, check_slot, performance_cores, worker_env, xdist_workers
from mifal.runtime.checks_runner import ScriptCheckRunner
from mifal.runtime.ports import CheckRequest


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


def test_a_waiter_abandoned_on_a_closed_loop_does_not_block_a_later_loop(tmp_path, monkeypatch):
    """#836: a loop stopped without cancelling its waiter leaves its token behind; another loop's waiter still gets in."""
    import fcntl

    monkeypatch.setattr(check_slots, "POLL_S", 0.01)
    held = os.open(tmp_path / "check-0.lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(held, fcntl.LOCK_EX)

    async def abandoned() -> None:
        async def wait() -> None:
            async with check_slot(tmp_path, 1):
                pass

        task = asyncio.ensure_future(wait())
        while not any(check_slots._waiters.values()):
            await asyncio.sleep(0.005)
        task._log_destroy_pending = False  # the loop is closed with the task pending, on purpose

    loop = asyncio.new_event_loop()
    loop.run_until_complete(abandoned())
    loop.close()
    assert any(check_slots._waiters.values())  # the stale token is still there

    async def later() -> None:
        async with asyncio.timeout(5):
            async with check_slot(tmp_path, 1):
                pass

    async def release_soon() -> None:
        await asyncio.sleep(0.05)
        fcntl.flock(held, fcntl.LOCK_UN)

    async def main() -> None:
        await asyncio.gather(later(), release_soon())

    try:
        asyncio.run(main())
    finally:
        os.close(held)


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
    """A slot held by another mifal process (`mifal run` next to `mifal serve`) counts too."""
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


PYTEST_VAR, VITEST_VAR, PLAYWRIGHT_VAR = "PYTEST_XDIST_AUTO_NUM_WORKERS", "VITEST_MAX_WORKERS", "PLAYWRIGHT_WORKERS"


def _clear(monkeypatch) -> None:
    monkeypatch.delenv(PYTEST_VAR, raising=False)
    monkeypatch.delenv(VITEST_VAR, raising=False)
    monkeypatch.delenv(PLAYWRIGHT_VAR, raising=False)


def test_worker_env_keeps_an_explicit_setting(monkeypatch):
    _clear(monkeypatch)
    n = str(xdist_workers(performance_cores()))
    assert worker_env({}) == {PYTEST_VAR: n, VITEST_VAR: n, PLAYWRIGHT_VAR: n}
    assert worker_env({PYTEST_VAR: "8", VITEST_VAR: "4", PLAYWRIGHT_VAR: "2"}) == {}
    monkeypatch.setenv(PYTEST_VAR, "6")
    monkeypatch.setenv(VITEST_VAR, "3")
    monkeypatch.setenv(PLAYWRIGHT_VAR, "1")
    assert worker_env({}) == {}


def test_the_playwright_workers_follow_the_share_and_an_own_setting_wins(monkeypatch):
    """#1348: a Playwright config reads `PLAYWRIGHT_WORKERS`; the repo's env and mifal's environment win over the share."""
    _clear(monkeypatch)
    assert worker_env({}, check_slots=2, cpu_count=10)[PLAYWRIGHT_VAR] == "5"  # the share of a check
    assert worker_env({}, cpu_count=10)[PLAYWRIGHT_VAR] == "3"  # an agent's
    assert PLAYWRIGHT_VAR not in worker_env({PLAYWRIGHT_VAR: "1"}, check_slots=2, cpu_count=10)
    monkeypatch.setenv(PLAYWRIGHT_VAR, "7")
    assert PLAYWRIGHT_VAR not in worker_env({}, check_slots=2, cpu_count=10)


def test_an_explicit_value_for_one_runner_does_not_hide_the_other(monkeypatch):
    _clear(monkeypatch)
    assert worker_env({PYTEST_VAR: "8"}, check_slots=2, cpu_count=10) == {VITEST_VAR: "5", PLAYWRIGHT_VAR: "5"}
    assert worker_env({VITEST_VAR: "1"}, check_slots=2, cpu_count=10) == {PYTEST_VAR: "5", PLAYWRIGHT_VAR: "5"}
    monkeypatch.setenv(VITEST_VAR, "7")
    assert worker_env({}, check_slots=2, cpu_count=10) == {PYTEST_VAR: "5", PLAYWRIGHT_VAR: "5"}


def test_a_check_gets_its_share_of_the_check_slots():
    assert xdist_workers(10, check_slots=2) == 5
    assert xdist_workers(10, check_slots=4) == 2
    assert xdist_workers(2, check_slots=2) == 2
    assert xdist_workers(10, check_slots=0) == 10  # no slot limit: never divide by zero
    assert xdist_workers(10) == 3  # an agent keeps cpus // 3


def test_worker_env_for_a_check_and_for_an_agent(monkeypatch):
    _clear(monkeypatch)
    assert worker_env({}, check_slots=2, cpu_count=10) == {PYTEST_VAR: "5", VITEST_VAR: "5", PLAYWRIGHT_VAR: "5"}
    assert worker_env({}, cpu_count=10) == {PYTEST_VAR: "3", VITEST_VAR: "3", PLAYWRIGHT_VAR: "3"}
    assert worker_env({PYTEST_VAR: "8"}, check_slots=2, cpu_count=10) == {VITEST_VAR: "5", PLAYWRIGHT_VAR: "5"}


def test_lint_and_typecheck_skip_the_slots_and_test_and_build_keep_them():
    assert UNSLOTTED_KINDS == {"lint", "typecheck", "ci"}


def test_a_cheap_check_runs_while_every_slot_is_held(tmp_path, monkeypatch):
    """`use_slot=False` (lint, typecheck) starts at once; a default request waits for the held slot."""
    monkeypatch.setattr(check_slots, "POLL_S", 0.01)
    slots = tmp_path / "locks"
    script = tmp_path / "ok.sh"
    script.write_text('#!/bin/sh\necho \'{"status":"pass","summary":"ok"}\'\n')
    script.chmod(0o755)
    runner = ScriptCheckRunner()

    def request(name: str, use_slot: bool, waited: list[str]) -> CheckRequest:
        d = tmp_path / name
        d.mkdir()
        return CheckRequest(
            script=script, cwd=tmp_path, step_dir=d, timeout_s=10, slots_dir=slots, max_parallel=1,
            on_wait=lambda: waited.append(name), use_slot=use_slot)

    async def main() -> None:
        waited: list[str] = []
        async with check_slot(slots, 1):
            async with asyncio.timeout(5):
                cheap = await runner.run(request("cheap", False, waited))
            assert cheap.status == "pass" and waited == []
            blocked = asyncio.create_task(runner.run(request("test", True, waited)))
            await wait_for(lambda: waited)
            assert not blocked.done() and waited == ["test"]
        async with asyncio.timeout(5):
            assert (await blocked).status == "pass"

    asyncio.run(main())


def test_time_factor_env_scales_with_load(monkeypatch):
    from mifal.runtime.check_slots import check_env, time_factor_env

    monkeypatch.delenv("MIFAL_TEST_TIME_FACTOR", raising=False)
    assert time_factor_env({}, load=3.0, cpu_count=10) == {}
    assert time_factor_env({}, load=25.0, cpu_count=10) == {"MIFAL_TEST_TIME_FACTOR": "3"}
    assert time_factor_env({}, load=500.0, cpu_count=10) == {"MIFAL_TEST_TIME_FACTOR": "6"}
    assert time_factor_env({"MIFAL_TEST_TIME_FACTOR": "2"}, load=500.0, cpu_count=10) == {}
    monkeypatch.setenv("MIFAL_TEST_TIME_FACTOR", "1")
    assert time_factor_env({}, load=500.0, cpu_count=10) == {}
    assert check_env({"MIFAL_TEST_TIME_FACTOR": "2"}, check_slots=2).get("MIFAL_TEST_TIME_FACTOR") is None


def test_on_acquired_reports_the_wait(tmp_path, monkeypatch):
    monkeypatch.setattr(check_slots, "POLL_S", 0.01)
    now = [100.0]  # the slots' clock: only the test moves it
    monkeypatch.setattr(check_slots, "time", SimpleNamespace(monotonic=lambda: now[0]))
    waited: list[float] = []

    async def main() -> None:
        queued = asyncio.Event()

        async def second() -> None:
            async with check_slot(tmp_path, 1, on_wait=queued.set, on_acquired=waited.append):
                pass

        async with check_slot(tmp_path, 1, on_acquired=waited.append):
            task = asyncio.create_task(second())
            await queued.wait()
            now[0] += 7.0
        await task

    asyncio.run(main())
    assert waited == [0.0, 7.0]
    seen: list[float] = []

    async def unlimited() -> None:
        async with check_slot(None, 0, on_acquired=seen.append):
            pass

    asyncio.run(unlimited())
    assert seen == [0.0]


def test_load_snapshot_tolerates_a_platform_without_load(monkeypatch):
    def boom() -> tuple[float, float, float]:
        raise OSError("no load average")

    monkeypatch.setattr(os, "getloadavg", boom)
    assert check_slots.load_snapshot()[0] is None
    monkeypatch.setattr(os, "getloadavg", lambda: (3.456, 1.0, 1.0))
    assert check_slots.load_snapshot()[0] == 3.46


def test_performance_cores_reads_the_mac_perf_level_and_falls_back(monkeypatch):
    import subprocess

    from mifal.runtime import check_slots

    performance_cores.cache_clear()
    monkeypatch.setattr(check_slots.sys, "platform", "darwin")
    out = subprocess.CompletedProcess([], 0, stdout="4\n")
    monkeypatch.setattr(check_slots.subprocess, "run", lambda *a, **k: out)
    assert performance_cores() == 4
    calls = []
    monkeypatch.setattr(check_slots.subprocess, "run", lambda *a, **k: calls.append(1) or out)
    assert performance_cores() == 4 and not calls  # cached: no second sysctl
    performance_cores.cache_clear()

    def boom(*a, **k):
        raise FileNotFoundError("sysctl")

    monkeypatch.setattr(check_slots.subprocess, "run", boom)
    monkeypatch.setattr(os, "cpu_count", lambda: 12)
    assert performance_cores() == 12
    performance_cores.cache_clear()
    monkeypatch.setattr(check_slots.sys, "platform", "linux")
    assert performance_cores() == 12
    performance_cores.cache_clear()


def test_default_workers_use_the_performance_cores(monkeypatch):
    monkeypatch.setattr("mifal.runtime.check_slots.performance_cores", lambda: 4)
    assert xdist_workers(None, 2) == 2 and xdist_workers(None, 1) == 4 and xdist_workers() == 2
