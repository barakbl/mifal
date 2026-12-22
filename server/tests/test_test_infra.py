"""The test suite's own speed switches (docs/ci.md, "Test speed")."""

from __future__ import annotations

import ast
import asyncio
import importlib
import os
import subprocess
import sys
from pathlib import Path

import pytest
import repo_template
import timing

ROOT = Path(__file__).resolve().parents[2]


def _moving_or_racing(tree: ast.AST) -> list[tuple[int, str]]:
    """The two habits that made most of the flaky tests (docs/flaky-tests.md, "What made the tests flaky")."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", getattr(node.func, "attr", ""))
            given = {k.arg: k.value for k in node.keywords}
            if name == "Runtime" and "loops" not in given and None not in given:
                found.append((node.lineno, "Runtime(...) without `loops` runs all of them: name the ones the test needs"))
            for arg in ("background", "loops", "runtime_loops"):
                if name in ("Runtime", "Hub", "Harness", "create_app", "app_client") and getattr(given.get(arg), "value", None) is True:
                    found.append((node.lineno, f"{name}({arg}=True) moves the whole engine: name the loops the test needs"))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            for side in (node.left, node.right):
                if isinstance(side, ast.Call) and getattr(side.func, "attr", "") in ("monotonic", "time", "perf_counter"):
                    found.append((node.lineno, "a real clock times a factor makes a stalled machine a factor worse: use timing.StillClock"))
    return found


def test_undo_takes_back_the_tests_patches_and_not_the_suites(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A test that called `monkeypatch.undo()` halfway went on in a home shared by every worker, with the real brain."""
    from mifal.runtime import leftovers

    own = {name: os.environ[name] for name in ("MIFAL_HOME", "MIFAL_BRAIN_DIR", "MIFAL_CLAUDE_DIR")}
    assert all(value.startswith(str(tmp_path)) for value in own.values())
    monkeypatch.setenv("MIFAL_HOME", "elsewhere")
    monkeypatch.setattr(leftovers, "list_processes", lambda: ["the test's"])
    monkeypatch.undo()
    assert {name: os.environ[name] for name in own} == own and leftovers.list_processes() == []


def test_no_test_runs_the_whole_engine_or_a_multiplied_clock() -> None:
    bad = [f"{path.name}:{line}: {why}" for path in sorted(Path(__file__).parent.glob("*.py"))
           for line, why in _moving_or_racing(ast.parse(path.read_text()))]
    assert bad == [], "see docs/flaky-tests.md, \"What made the tests flaky\":\n" + "\n".join(bad)


@pytest.mark.parametrize("code, hits", [
    ("Runtime(p, e, b)", 1), ("Runtime(p, e, b, loops=())", 0), ("Runtime(p, e, b, loops=True)", 1),
    ("app_client(p, d, background=True)", 1), ("app_client(p, d, loops=('scheduler',))", 0),
    ("f = lambda: time.monotonic() * 1000", 1), ("end = time.monotonic() + 5 * factor", 0),
])
def test_the_check_itself_sees_what_it_should(code: str, hits: int) -> None:
    assert len(_moving_or_racing(ast.parse(code))) == hits


def test_a_still_clock_moves_only_when_the_test_lets_it() -> None:
    clock = timing.StillClock()
    start = clock.monotonic()

    async def main() -> None:
        await clock.sleep(30)
        assert clock.monotonic() == start  # polling costs no time
        clock.go(minutes=7)
        for _ in range(5):
            await clock.sleep(30)
        assert clock.monotonic() == start + 7 * 60  # and no more than the test allowed
        clock.go()
        await clock.sleep(3600)
        assert clock.monotonic() == start + 7 * 60 + 3600

    asyncio.run(main())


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
