"""#359: bounded pytest temp, the low-disk guard, the ENOSPC retry, the temp sweeper and free space in status and health."""

from __future__ import annotations

import asyncio
import errno
import getpass
import logging
import os
import time
from pathlib import Path

import pytest
from engine_stubs import Harness, ScriptedChecks, wait_for

from mifal import disk
from mifal.runtime.ports import CheckRequest


def run(coro):
    return asyncio.run(coro)


# ---- bounded pytest temp ---------------------------------------------------------------------------------------


def test_basetemp_is_under_the_parent_and_gone_after_a_pass(tmp_path):
    with disk.bounded_pytest_temp(tmp_path, {"PYTEST_ADDOPTS": "-q"}) as env:
        assert "-q" in env["PYTEST_ADDOPTS"]
        opt = [p for p in env["PYTEST_ADDOPTS"].split() if p.startswith("--basetemp=")][0]
        base = Path(opt.removeprefix("--basetemp="))
        assert tmp_path in base.parents
        assert Path(env["TMPDIR"]).is_dir() and tmp_path in Path(env["TMPDIR"]).parents
        (base / "x").mkdir(parents=True)
        (base / "x" / "big").write_text("data")
    assert not Path(env["TMPDIR"]).exists()


def test_basetemp_is_gone_after_a_failure(tmp_path):
    seen: list[Path] = []
    with pytest.raises(RuntimeError):
        with disk.bounded_pytest_temp(tmp_path) as env:
            seen.append(Path(env["TMPDIR"]))
            (seen[0] / "base").mkdir()
            raise RuntimeError("tests failed")
    assert not seen[0].exists()


def test_the_temp_folder_is_outside_any_repository_even_inside_a_checkout(tmp_path):
    """The step folder is under `.mifal/runtime/`, inside the repo's checkout: a test's temp project must still be
    outside any repository (as in /tmp), or tests like `git rev-parse --is-inside-work-tree` see the checkout."""
    import subprocess

    checkout = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(checkout)], check=True)
    step_dir = checkout / ".mifal" / "runtime" / "7" / "runs" / "1" / "steps" / "06-run-tests"
    with disk.bounded_pytest_temp(step_dir, {"GIT_CEILING_DIRECTORIES": "/elsewhere"}) as env:
        assert env["GIT_CEILING_DIRECTORIES"].split(os.pathsep)[0] == "/elsewhere"
        project = Path(env["TMPDIR"]) / "base" / "test_x0" / "proj"
        project.mkdir(parents=True)
        run_env = {**os.environ, **env}

        def inside() -> bool:
            out = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=project, env=run_env,
                                 capture_output=True, text=True)
            return out.returncode == 0 and out.stdout.strip() == "true"

        assert not inside()  # without the ceiling git would find `checkout`
        subprocess.run(["git", "init", "-q"], cwd=project, env=run_env, check=True)
        assert inside()  # a repository the test makes itself still works


class RecordingChecks(ScriptedChecks):
    """Records the basetemp the script would get, and whether it existed while the check ran."""

    def __init__(self) -> None:
        super().__init__()
        self.temp: Path | None = None
        self.existed = False

    async def run(self, req: CheckRequest):
        opts = req.env.get("PYTEST_ADDOPTS", "")
        part = [p for p in opts.split() if p.startswith("--basetemp=")]
        if part:
            self.temp = Path(req.env["TMPDIR"])
            self.temp.mkdir(parents=True, exist_ok=True)
            (self.temp / "junk").write_text("x" * 100)
            self.existed = self.temp.is_dir()
        return await super().run(req)


def test_a_check_step_gets_a_basetemp_in_its_step_dir_and_it_is_removed(tmp_path):
    async def main():
        h = Harness(tmp_path)
        h.checks = RecordingChecks()
        h.ports.checks = h.checks  # type: ignore[assignment]
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        assert h.checks.existed and h.checks.temp is not None
        assert h.paths.run_dir(str(n), 1) in h.checks.temp.parents
        assert not h.checks.temp.exists()
        await h.rt.stop()

    run(main())


# ---- the sweeper -----------------------------------------------------------------------------------------------


def test_the_sweeper_deletes_old_pytest_and_garbage_folders_and_keeps_current_and_recent(tmp_path):
    base = tmp_path / f"pytest-of-{getpass.getuser()}"
    base.mkdir()
    old = time.time() - 3 * 3600
    for name in ("pytest-1", "pytest-2", "garbage-abc"):
        (base / name).mkdir()
        (base / name / "f").write_text("x")
        os.utime(base / name, (old, old))
    (base / "pytest-3").mkdir()  # recent
    (base / "garbage-new").mkdir()  # recent
    (base / "other").mkdir()  # not ours to delete, however old
    os.utime(base / "other", (old, old))
    (base / "pytest-current").symlink_to(base / "pytest-2")  # points at an old folder: the link itself stays
    gone = disk.sweep_pytest_temp(tmp_path)
    assert {p.name for p in gone} == {"pytest-1", "pytest-2", "garbage-abc"}
    assert sorted(p.name for p in base.iterdir()) == ["garbage-new", "other", "pytest-3", "pytest-current"]


def test_the_sweeper_never_raises_without_a_folder(tmp_path):
    assert disk.sweep_pytest_temp(tmp_path / "nope") == []


def test_enospc_detection():
    assert disk.is_enospc(OSError(errno.ENOSPC, "No space left on device"))
    assert disk.is_enospc("OSError: [Errno 28] No space left on device: '/x/run.json.tmp'")
    assert disk.is_enospc("fatal: No space left on device")
    assert not disk.is_enospc(OSError(errno.ENOENT, "nope"))
    assert not disk.is_enospc("tests failed")


# ---- the guard -------------------------------------------------------------------------------------------------


@pytest.fixture
def free(monkeypatch):
    """Mocked free space in GB; `free.value = 50` raises it."""

    class Free:
        value = 50.0

    f = Free()
    monkeypatch.setattr(disk, "free_gb", lambda path: f.value)
    return f


def test_nothing_starts_below_the_limit_and_starts_when_space_is_back(tmp_path, free):
    async def main():
        h = Harness(tmp_path)
        free.value = 4.0
        n = h.issue()
        await h.rt.start()
        await h.rt.sync_now()
        await asyncio.sleep(0.5)
        assert h.rt.index.latest_for_issue(n) is None or h.rt.index.latest_for_issue(n).status == "queued"
        assert h.checks.calls == []
        assert h.rt._disk_wait == "Waiting for disk space: 4.0 GB free, needs 10 GB"
        free.value = 40.0
        await h.rt._disk_tick()
        await h.rt.run_until_idle(30)
        assert h.record(n).status == "succeeded"
        assert h.rt._disk_wait is None
        await h.rt.stop()

    run(main())


def test_the_merge_stage_does_not_queue_below_the_limit(tmp_path, free):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        free.value = 2.0

        class Req:
            number = 7
            base = "main"

        assert h.rt.queue_merge_stage(Req()) is False
        assert 7 not in h.rt._stages
        await h.rt.stop()

    run(main())


def test_a_check_waits_for_disk_space_and_then_runs(tmp_path, free, monkeypatch):
    async def main():
        monkeypatch.setattr(disk, "WAIT_POLL_S", 0.05)
        h = Harness(tmp_path)
        n = h.issue()
        await h.rt.start()
        await h.rt.sync_now()
        from mifal.runtime.executor import RunExecutor

        state = {"waiting": False, "polls": 0}
        original = RunExecutor._wait_for_disk

        async def wrapped(self, step):
            state["waiting"] = True
            try:
                await original(self, step)
            finally:
                state["waiting"] = False

        def free_gb(path):
            if state["waiting"]:  # the check looks: no space for the first polls
                state["polls"] += 1
                return 3.0 if state["polls"] < 3 else 40.0
            return 40.0

        monkeypatch.setattr(RunExecutor, "_wait_for_disk", wrapped)
        monkeypatch.setattr(disk, "free_gb", free_gb)
        await h.rt.run_until_idle(30)
        assert h.record(n).status == "succeeded"
        assert state["polls"] >= 3
        assert any("Waiting for disk space" in e.get("message", "") for e in h.events(n))
        await h.rt.stop()

    run(main())


def test_board_and_status_report_the_low_disk(tmp_path, free):
    from fastapi.testclient import TestClient  # noqa: F401 - the API route below uses the board builder directly

    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        from mifal.board import build_board

        free.value = 4.2
        board = build_board(h.project, h.engine, h.rt, "default")
        assert board.disk is not None
        assert board.disk.reason == "Waiting for disk space: 4.2 GB free, needs 10 GB"
        assert (board.disk.free_gb, board.disk.need_gb) == (4.2, 10)
        status = h.rt.status()
        assert status.disk_free_gb == 4.2 and status.disk_min_gb == 10
        free.value = 40.0
        assert build_board(h.project, h.engine, h.rt, "default").disk is None
        await h.rt.stop()

    run(main())


def test_health_shows_free_space(free):
    from fastapi.testclient import TestClient

    from mifal.app import create_app

    free.value = 12.5
    client = TestClient(create_app())
    body = client.get("/api/health").json()
    assert body["disk_free_gb"] == 12.5


def test_syncs_do_not_write_below_three_gb(tmp_path, free):
    async def main():
        h = Harness(tmp_path)
        h.issue()
        await h.rt.start()
        free.value = 2.0
        status = await h.rt.sync_now()
        assert status.sync_error and "disk almost full" in status.sync_error
        from mifal.db import IssueRow
        from sqlmodel import Session, select

        with Session(h.engine) as s:
            assert s.exec(select(IssueRow)).all() == []
        free.value = 5.0  # above the hard limit (the run guard is a separate, higher limit)
        status = await h.rt.sync_now()
        assert status.sync_error is None
        with Session(h.engine) as s:
            assert len(s.exec(select(IssueRow)).all()) == 1
        await h.rt.stop()

    run(main())


def test_one_warning_below_twice_the_limit(tmp_path, free, caplog):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        free.value = 15.0
        with caplog.at_level(logging.WARNING, logger="mifal.runtime.engine"):
            await h.rt._disk_tick()
            await h.rt._disk_tick()
        warnings = [r for r in caplog.records if "low disk space" in r.getMessage()]
        assert len(warnings) == 1
        free.value = 50.0
        await h.rt._disk_tick()
        free.value = 15.0
        with caplog.at_level(logging.WARNING, logger="mifal.runtime.engine"):
            await h.rt._disk_tick()
        assert len([r for r in caplog.records if "low disk space" in r.getMessage()]) == 2
        await h.rt.stop()

    run(main())


# ---- ENOSPC: environment failure, retried once ---------------------------------------------------------------


class FullDiskChecks(ScriptedChecks):
    def __init__(self, failures: int) -> None:
        super().__init__()
        self.failures = failures
        self.attempts = 0

    async def run(self, req: CheckRequest):
        self.attempts += 1
        if self.attempts <= self.failures:
            raise OSError(errno.ENOSPC, "No space left on device")
        return await super().run(req)


def test_a_run_that_hit_enospc_is_resumed_once_when_space_is_back(tmp_path, free):
    async def main():
        h = Harness(tmp_path)
        h.checks = FullDiskChecks(failures=1)
        h.ports.checks = h.checks  # type: ignore[assignment]
        n = h.issue()
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "failed" and rec.error.reason == "disk_full"
        assert disk.is_enospc(rec.error.message)
        free.value = 40.0
        await h.rt._disk_tick()
        await h.rt.run_until_idle(30)
        rec = h.record(n)
        assert rec.seq == 2 and rec.status == "succeeded", rec.error
        await h.rt.stop()

    run(main())


def test_a_second_enospc_failure_is_not_retried(tmp_path, free):
    async def main():
        h = Harness(tmp_path)
        h.checks = FullDiskChecks(failures=1000)
        h.ports.checks = h.checks  # type: ignore[assignment]
        n = h.issue()
        await h.rt.start()
        await h.run_to_idle()
        assert h.record(n).error.reason == "disk_full"
        await h.rt._disk_tick()  # the one retry
        await h.rt.run_until_idle(30)
        rec = h.record(n)
        assert rec.seq == 2 and rec.status == "failed" and rec.error.reason == "disk_full"
        await h.rt._disk_tick()
        await h.rt._disk_tick()
        await h.rt.run_until_idle(30)
        assert h.record(n).seq == 2  # nothing started a third run
        await h.rt.stop()

    run(main())


def test_no_retry_while_space_is_still_low(tmp_path, free):
    async def main():
        h = Harness(tmp_path)
        h.checks = FullDiskChecks(failures=1)
        h.ports.checks = h.checks  # type: ignore[assignment]
        n = h.issue()
        await h.rt.start()
        await h.run_to_idle()
        assert h.record(n).error.reason == "disk_full"
        free.value = 5.0
        await h.rt._disk_tick()
        await asyncio.sleep(0.3)
        assert h.record(n).seq == 1
        await h.rt.stop()

    run(main())
