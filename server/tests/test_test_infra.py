"""The test suite's own speed switches (docs/ci.md, "Test speed")."""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
from pathlib import Path

import pytest
import repo_template
import timing

ROOT = Path(__file__).resolve().parents[2]


def test_git_init_writes_no_sample_hooks(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path / "r")], check=True)
    assert not list((tmp_path / "r" / ".git").rglob("*.sample"))


def test_template_repos_have_no_sample_hooks(tmp_path: Path) -> None:
    repo_template.copy_repo(tmp_path / "proj", tmp_path / "origin.git")
    assert not list(tmp_path.rglob("*.sample"))


def test_cleanup_removes_the_templates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(repo_template, "_template", {})
    monkeypatch.setattr(repo_template, "_files_at_build", {})
    repo_template.copy_repo(tmp_path / "proj", None)
    base = repo_template._template["plain"]
    assert base.exists()
    repo_template.cleanup()
    assert not base.exists() and not repo_template._template


def test_time_factor(monkeypatch: pytest.MonkeyPatch) -> None:
    try:
        monkeypatch.setenv("MIFAL_TEST_TIME_FACTOR", "3")
        importlib.reload(timing)
        assert timing.limit(2) == 6 and timing.capped(45, 58) == 58 and timing.capped(10, 58) == 30
        monkeypatch.setenv("MIFAL_TEST_TIME_FACTOR", "junk")
        importlib.reload(timing)
        assert timing.limit(2) == 2
    finally:
        monkeypatch.undo()
        importlib.reload(timing)


def test_test_speed_parses_durations() -> None:
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import test_speed
    finally:
        sys.path.remove(str(ROOT / "scripts"))
    out = "slowest 20 durations\n12.50s call     tests/test_a.py::test_x\n0.30s setup    tests/test_b.py::test_y[1]\n"
    assert test_speed.parse_durations(out) == [
        {"seconds": 12.5, "phase": "call", "test": "tests/test_a.py::test_x"},
        {"seconds": 0.3, "phase": "setup", "test": "tests/test_b.py::test_y[1]"}]


@pytest.mark.skipif(sys.platform == "darwin", reason="the script only refuses on non-macOS")
def test_ramdisk_refuses_off_macos() -> None:
    r = subprocess.run(["bash", str(ROOT / "scripts" / "ramdisk.sh"), "create"], capture_output=True, text=True)
    assert r.returncode == 1 and "macOS" in r.stderr


def test_ramdisk_usage_error() -> None:
    if sys.platform != "darwin":
        pytest.skip("the usage check runs after the platform check")
    r = subprocess.run(["bash", str(ROOT / "scripts" / "ramdisk.sh"), "bogus"], capture_output=True, text=True)
    assert r.returncode == 2


class _FakeClock:
    """A clock that only moves when a test sleeps: a deadline is then counted in sleeps, not in real seconds."""

    def __init__(self) -> None:
        self.now = 0.0

    def time(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


def _slept_until_timeout(monkeypatch: pytest.MonkeyPatch, factor: str) -> tuple[float, str]:
    """(fake seconds `wait_for(…, timeout=10)` waited, its error) with `MIFAL_TEST_TIME_FACTOR` = factor."""
    import asyncio

    import engine_stubs

    clock = _FakeClock()
    try:
        monkeypatch.setenv("MIFAL_TEST_TIME_FACTOR", factor)
        importlib.reload(timing)
        monkeypatch.setattr(engine_stubs.asyncio, "get_running_loop", lambda: clock)
        monkeypatch.setattr(engine_stubs.asyncio, "sleep", clock.sleep)
        with pytest.raises(TimeoutError) as err:
            asyncio.run(engine_stubs.wait_for(lambda: False, timeout=10, interval=1, describe=lambda: "#7 running"))
        return clock.now, str(err.value)
    finally:
        monkeypatch.undo()
        importlib.reload(timing)


def test_wait_for_scales_with_the_time_factor_and_names_the_active_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    plain, _ = _slept_until_timeout(monkeypatch, "1")
    scaled, message = _slept_until_timeout(monkeypatch, "3")
    assert plain == 10 and scaled == 30
    assert "after 30" in message and "#7 running" in message


def test_run_to_idle_passes_the_scaled_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    from types import SimpleNamespace

    import engine_stubs

    seen: list[float] = []

    async def sync_now() -> None: ...

    async def run_until_idle(timeout: float, background: bool = False) -> None:
        seen.append(timeout)

    try:
        monkeypatch.setenv("MIFAL_TEST_TIME_FACTOR", "3")
        importlib.reload(timing)
        fake = SimpleNamespace(rt=SimpleNamespace(sync_now=sync_now, run_until_idle=run_until_idle))
        asyncio.run(engine_stubs.Harness.run_to_idle(fake, timeout=30))
        assert seen == [90]
    finally:
        monkeypatch.undo()
        importlib.reload(timing)


def test_run_until_idle_names_the_runs_still_active() -> None:
    import asyncio
    from types import SimpleNamespace

    from mifal.runtime.engine import Runtime

    run = SimpleNamespace(ticket="7", seq=2, status="running")
    fake = SimpleNamespace(
        index=SimpleNamespace(active=lambda: [run]), _run_tasks={"t": object()}, _requests_in_flight=set(),
        _run_finished=asyncio.Event(), _background=set(),
    )
    with pytest.raises(TimeoutError, match=r"#7 run 2 running"):
        asyncio.run(Runtime.run_until_idle(fake, timeout=0.01))
