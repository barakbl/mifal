"""The test suite's own speed switches (docs/ci.md, "Test speed")."""

# mifal: guard
from __future__ import annotations

import ast
import asyncio
import importlib
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import repo_template
import timing

ROOT = Path(__file__).resolve().parents[2]


FLAKY_OK = re.compile(r"#\s*flaky-ok:\s*\S")
SHORT_NUMBER = re.compile(r"[0-9a-f]{1,5}")
SLEEP_WHY = ("a sleep waits for a while, not for the thing: wait for the event, poll with a deadline (`wait_for`), "
             "or move a `timing.StillClock`; a line that needs it says `# flaky-ok: <reason>`")
NUMBER_WHY = ("a short number or word that must not be somewhere is found by chance in a random ID or time: check the field or "
              "text that matters, not a whole dump; a line that needs it says `# flaky-ok: <reason>`")
# File name -> how many of the habit it has today. A file may not get more, and a count that is too high fails too, so
# the lists only get shorter (docs/flaky-tests.md, "What made the tests flaky").
SLEEPS: dict[str, int] = {
    "chaos.py": 1, "engine_stubs.py": 3, "fake_toggle_service.py": 1, "flakeguard.py": 1, "smoke_fake_service.py": 2,
    "test_api_runtime.py": 1, "test_brain.py": 3, "test_chat_manager.py": 2, "test_chat_telegram.py": 3,
    "test_check_slots.py": 3, "test_ci_conflicts.py": 2, "test_ci_node.py": 3, "test_ci_stacked.py": 2,
    "test_close_failed.py": 3, "test_db_wal.py": 1, "test_dependencies.py": 2, "test_design_acceptance.py": 3,
    "test_design_build.py": 1, "test_design_spec_run.py": 2, "test_disk_guard.py": 2, "test_engine_control.py": 1,
    "test_engine_explore_misc.py": 1, "test_engine_feedback_observer.py": 1, "test_explore_sample_verify.py": 1,
    "test_fact_checks.py": 1, "test_github_transport.py": 1, "test_hub.py": 2, "test_idle_poll.py": 1,
    "test_issue_cli_api.py": 1, "test_leftovers.py": 1, "test_main_moved_clean.py": 1, "test_merge_manager.py": 2,
    "test_merge_stage.py": 5, "test_net_mutant_run.py": 1, "test_phase4_qa.py": 4, "test_phase5_runtime.py": 1,
    "test_prod.py": 1, "test_prod_verify_run.py": 2, "test_progress.py": 4, "test_review_stagger.py": 2,
    "test_runner_checks.py": 2, "test_runner_fake.py": 1, "test_self_update.py": 3, "test_smoke_card.py": 1,
    "test_stacked_runs.py": 3, "test_toggles.py": 1, "timing.py": 1,
}
SHORT_NUMBERS: dict[str, int] = {
    "test_brain_generated.py": 2, "test_design_spec_run.py": 1, "test_merge_line.py": 2, "test_tip_postmortem.py": 1,
}


def _is_zero(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and type(node.value) in (int, float) and node.value == 0


def _short_number(node: ast.AST) -> bool:
    value = getattr(node, "value", None) if isinstance(node, ast.Constant) else None
    if isinstance(value, bytes):
        value = value.decode("latin-1")
    return isinstance(value, str) and bool(SHORT_NUMBER.fullmatch(value)) and any(c.isdigit() for c in value)


def _habits(tree: ast.AST, source: str = "") -> list[tuple[int, str, str]]:
    """`(line, kind, why)` with kind `engine`, `sleep` or `number`; a `# flaky-ok: <reason>` on a line of the statement removes a hit."""
    lines = source.splitlines()
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    imported = {a.asname or a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module in ("time", "asyncio")
                for a in n.names if a.name == "sleep"}
    found: list[tuple[int, str, str]] = []

    def excused(node: ast.AST) -> bool:
        stmt = node
        while stmt in parents and not isinstance(stmt, ast.stmt):
            stmt = parents[stmt]
        if hasattr(stmt, "body"):  # a compound statement spans its whole body: only the node itself counts
            stmt = node
        first, last = stmt.lineno, getattr(stmt, "end_lineno", None) or stmt.lineno
        return any(FLAKY_OK.search(ln) for ln in lines[first - 1:last])

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", getattr(node.func, "attr", ""))
            given = {k.arg: k.value for k in node.keywords}
            if name == "Runtime" and "loops" not in given and None not in given:
                found.append((node.lineno, "engine", "Runtime(...) without `loops` runs all of them: name the ones the test needs"))
            for arg in ("background", "loops", "runtime_loops"):
                if name in ("Runtime", "Hub", "Harness", "create_app", "app_client") and getattr(given.get(arg), "value", None) is True:
                    found.append((node.lineno, "engine", f"{name}({arg}=True) moves the whole engine: name the loops the test needs"))
            func = node.func
            module = func.value.id if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) else ""
            zero = bool(node.args) and _is_zero(node.args[0])
            slept = (module == "time" and name == "sleep") or (module == "asyncio" and name == "sleep" and not zero) \
                or (isinstance(func, ast.Name) and func.id in imported and not zero)
            if slept and not excused(node):
                found.append((node.lineno, "sleep", SLEEP_WHY))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
            for side in (node.left, node.right):
                if isinstance(side, ast.Call) and getattr(side.func, "attr", "") in ("monotonic", "time", "perf_counter"):
                    found.append((node.lineno, "engine", "a real clock times a factor makes a stalled machine a factor worse: use timing.StillClock"))
        if isinstance(node, ast.Compare):
            under_not, up = False, parents.get(node)
            while up is not None and not under_not:
                under_not = isinstance(up, ast.UnaryOp) and isinstance(up.op, ast.Not)
                up = parents.get(up)
            sides = [node.left, *node.comparators]
            for i, op in enumerate(node.ops):
                left, right = sides[i], sides[i + 1]
                if isinstance(op, (ast.NotIn,) if not under_not else (ast.NotIn, ast.In)) and _short_number(left) \
                        and not isinstance(right, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
                    if not excused(node):
                        found.append((node.lineno, "number", NUMBER_WHY))
    return found


def _moving_or_racing(tree: ast.AST, source: str = "") -> list[tuple[int, str]]:
    """The habits that made most of the flaky tests (docs/flaky-tests.md, "What made the tests flaky")."""
    return [(line, why) for line, _kind, why in _habits(tree, source)]


def _over_or_under(counts: dict[str, int], listed: dict[str, int], what: str) -> list[str]:
    """Where a file has more of a habit than its list allows, or fewer (the list must then shrink)."""
    out = [f"{name}: {n} {what}, the list allows {listed.get(name, 0)}" for name, n in sorted(counts.items()) if n > listed.get(name, 0)]
    out += [f"{name}: the list says {n} {what} but there are {counts.get(name, 0)}: lower the count" for name, n in sorted(listed.items())
            if counts.get(name, 0) < n]
    return out


def _scan(folder: Path) -> tuple[list[str], dict[str, int], dict[str, int]]:
    engine: list[str] = []
    sleeps: dict[str, int] = {}
    numbers: dict[str, int] = {}
    for path in sorted(folder.glob("*.py")):
        source = path.read_text()
        for line, kind, why in _habits(ast.parse(source), source):
            if kind == "engine":
                engine.append(f"{path.name}:{line}: {why}")
            elif kind == "sleep":
                sleeps[path.name] = sleeps.get(path.name, 0) + 1
            else:
                numbers[path.name] = numbers.get(path.name, 0) + 1
    return engine, sleeps, numbers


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
    engine, sleeps, numbers = _scan(Path(__file__).parent)
    bad = engine + _over_or_under(sleeps, SLEEPS, "sleep(s)") + _over_or_under(numbers, SHORT_NUMBERS, "short number(s) that must be absent")
    assert bad == [], ("see docs/flaky-tests.md, \"What made the tests flaky\". " + SLEEP_WHY + ". " + NUMBER_WHY + ":\n"
                       + "\n".join(bad))


@pytest.mark.parametrize("code, hits", [
    ("Runtime(p, e, b)", 1), ("Runtime(p, e, b, loops=())", 0), ("Runtime(p, e, b, loops=True)", 1),
    ("app_client(p, d, background=True)", 1), ("app_client(p, d, loops=('scheduler',))", 0),
    ("f = lambda: time.monotonic() * 1000", 1), ("end = time.monotonic() + 5 * factor", 0),
])
def test_the_check_itself_sees_what_it_should(code: str, hits: int) -> None:
    assert len(_moving_or_racing(ast.parse(code))) == hits


@pytest.mark.parametrize("code, hits", [
    ("time.sleep(1)", 1), ("await asyncio.sleep(x)", 1), ("await asyncio.sleep(0)", 0), ("await asyncio.sleep(0.5)", 1),
    ("await clock.sleep(30)", 0), ("from time import sleep\nsleep(2)", 1), ("sleep(2)", 0),
    ('assert "83" not in json.dumps(pm)', 1),
    ('assert not [k for k, v in env.items() if "8765" in v]', 1),
    ('assert "83" in text', 0), ('assert "d" not in ids', 0), ('assert "83" not in ["83x"]', 0), ('assert "8765" not in (a, b)', 0),
    ('assert "12345678" not in text', 0), ('assert b"8765" not in raw', 1),
    ("time.sleep(1)  # flaky-ok: the child needs a real second", 0), ("time.sleep(1)  # flaky-ok", 1),
    ("time.sleep(1)  # flaky-ok:   ", 1), ('assert (\n    "83" not in text  # flaky-ok: ids here are fixed\n)', 0),
])
def test_the_check_sees_sleeps_and_short_numbers(code: str, hits: int) -> None:
    assert len(_moving_or_racing(ast.parse(code), code)) == hits


def test_a_file_may_not_get_more_of_a_habit_and_the_list_may_not_be_too_high(tmp_path: Path) -> None:
    (tmp_path / "test_a.py").write_text("import time\n\n\ndef test_x():\n    time.sleep(1)\n    time.sleep(2)\n")
    (tmp_path / "test_b.py").write_text("def test_y():\n    assert 1\n")
    _engine, sleeps, numbers = _scan(tmp_path)
    assert sleeps == {"test_a.py": 2} and numbers == {}
    assert _over_or_under(sleeps, {"test_a.py": 2}, "sleep") == []
    assert len(_over_or_under(sleeps, {"test_a.py": 1}, "sleep")) == 1  # one more than listed
    assert len(_over_or_under(sleeps, {"test_a.py": 3}, "sleep")) == 1  # one fewer than listed: lower the count
    assert len(_over_or_under(sleeps, {"test_a.py": 2, "test_gone.py": 1}, "sleep")) == 1  # a listed file with none
    assert len(_over_or_under(sleeps, {}, "sleep")) == 1  # a file that is not listed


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
