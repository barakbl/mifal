"""Processes an agent leaves running (#487): the marker, the scan, stopping them, describing them, and the runaway watcher."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from mifal.runtime import leftovers
from mifal.runtime.leftovers import Proc, Watcher


def _proc(pid: int, *, ppid: int = 1, run: str = "7/1", step: str = "03-coder", cpu: float = 90.0, cmd: str = "sleep 1") -> Proc:
    return Proc(pid, ppid, run, step, "/repo", cpu, 600, cmd)


def _poll(check, what: str, timeout: float = 20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        got = check()
        if got:
            return got
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


# ---- real processes -------------------------------------------------------------------------------------


@pytest.fixture
def real_scan(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(leftovers, "list_processes", leftovers.read_processes)


SLEEP = "import time; time.sleep(1000)"
#: starts a child and exits at once: the child is re-parented, as `( cmd & )` is. (Apple's own `sleep` and `sh` hide their
#: environment from `ps` on macOS, so the real-process tests use Python.)
ORPHAN = "import subprocess, sys; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(1003)'])"


def _spawn(argv: list[str], run: str, step: str, root: Path) -> subprocess.Popen:
    env = {**os.environ, **leftovers.marker_env(run.split("/")[0], int(run.split("/")[1]), step, root)}
    return subprocess.Popen(argv, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def test_a_step_leaves_nothing_running_once_it_ends(real_scan, tmp_path: Path) -> None:
    """A long-running process and a re-parented child are found by their marker and stopped; another step's are not."""
    run = f"{os.getpid()}9/1"  # unique to this test process: a real run on this machine never matches
    spawned: list[subprocess.Popen] = []
    try:
        direct = _spawn([sys.executable, "-c", SLEEP], run, "03-coder", tmp_path)
        other = _spawn([sys.executable, "-c", SLEEP], run, "04-reviewer", tmp_path)
        elsewhere = _spawn([sys.executable, "-c", SLEEP], run, "03-coder", tmp_path / "other-repo")
        spawned += [direct, other, elsewhere]
        parent = _spawn([sys.executable, "-c", ORPHAN], run, "03-coder", tmp_path)
        spawned.append(parent)
        parent.wait(timeout=20)  # the subshell is gone: its child is re-parented

        def reparented():
            found = [p for p in leftovers.scan(run, "03-coder", tmp_path) if "time.sleep(1003)" in p.command]
            return found if found and found[0].ppid != parent.pid else None

        child = _poll(reparented, "the re-parented sleep to show up")[0]
        found = {p.pid for p in leftovers.scan(run, "03-coder", tmp_path)}
        assert {direct.pid, child.pid} <= found
        assert other.pid not in found and elsewhere.pid not in found
        assert leftovers.scan(run, "03-coder", tmp_path)[0].run == run

        stopped = leftovers.reap(run, "03-coder", tmp_path)

        assert {p.pid for p in stopped} >= {direct.pid, child.pid}
        _poll(lambda: not leftovers.scan(run, "03-coder", tmp_path), "the step's processes to be gone")
        assert other.poll() is None and elsewhere.poll() is None  # not touched
        assert {p.pid for p in leftovers.scan(run, None, tmp_path)} == {other.pid}
    finally:
        for p in spawned:
            p.kill()
            p.wait()
        for p in leftovers.scan(run):
            try:
                os.kill(p.pid, signal.SIGKILL)
            except OSError:
                pass


def test_scan_skips_processes_without_a_marker(real_scan, tmp_path: Path) -> None:
    # The child is detached (own session, re-parented to init): a child of this test would be inferred as marked when the
    # suite itself runs inside a marked step (as it does under mifal), by its parent or its process group.
    env = {k: v for k, v in os.environ.items() if not k.startswith("MIFAL_RUN")}
    code = (
        "import subprocess, sys; "
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(1000)'], start_new_session=True, "
        "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
        "print(p.pid)"
    )
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=30, check=True)
    plain = int(out.stdout.strip())
    try:
        assert plain not in {p.pid for p in leftovers.scan()}
    finally:
        try:
            os.kill(plain, signal.SIGKILL)
        except OSError:
            pass


def test_scan_never_returns_our_own_pid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(leftovers, "list_processes", lambda: [_proc(os.getpid()), _proc(4242)])
    assert [p.pid for p in leftovers.scan()] == [4242]


def test_scan_returns_nothing_when_the_machine_cannot_be_read(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken() -> list[Proc]:
        raise OSError("no ps")

    monkeypatch.setattr(leftovers, "list_processes", broken)
    assert leftovers.scan() == []


# ---- stop with a fake process table --------------------------------------------------------------------------


def test_stop_sends_term_then_kill_to_what_stays() -> None:
    alive = {10, 11}
    sent: list[tuple[int, int]] = []
    now = [0.0]

    def send(pid: int, sig: int) -> bool:
        sent.append((pid, sig))
        if sig == signal.SIGKILL or pid == 10:
            alive.discard(pid)
        return True

    def sleep(s: float) -> None:
        now[0] += s

    stopped = leftovers.stop([_proc(10), _proc(11)], 1.0, alive=lambda pid: pid in alive, send=send, sleep=sleep, clock=lambda: now[0])

    assert [p.pid for p in stopped] == [10, 11]
    assert sent == [(10, signal.SIGTERM), (11, signal.SIGTERM), (11, signal.SIGKILL)]


def test_stop_skips_pid_1_and_processes_that_are_gone() -> None:
    sent: list[int] = []
    stopped = leftovers.stop(
        [_proc(1), _proc(5)], 0.0, alive=lambda pid: False, send=lambda pid, sig: sent.append(pid) or pid != 5, sleep=lambda s: None,
        clock=lambda: 0.0)
    assert sent == [5] and stopped == []


def test_reap_root_keeps_the_runs_it_is_told_to(monkeypatch: pytest.MonkeyPatch) -> None:
    table = [_proc(20, run="7/1"), _proc(21, run="8/1")]
    table = [Proc(p.pid, p.ppid, p.run, p.step, "/repo", p.cpu, 1, p.command) for p in table]
    monkeypatch.setattr(leftovers, "list_processes", lambda: table)
    killed: list[int] = []
    monkeypatch.setattr(leftovers, "_send", lambda pid, sig: killed.append(pid) or True)
    monkeypatch.setattr(leftovers, "_alive", lambda pid: False)

    stopped = leftovers.reap_root("/repo", keep_runs=["7/1"])

    assert [p.pid for p in stopped] == [21] and killed == [21]


# ---- describe ---------------------------------------------------------------------------------------------


def test_describe_groups_identical_commands() -> None:
    text = leftovers.describe([_proc(i, cmd="while :; do :; done") for i in range(6)], "Coder")
    assert text == "Stopped 6 processes the Coder left running: `while :; do :; done` ×6"


def test_describe_one_process_and_a_long_command() -> None:
    text = leftovers.describe([_proc(3, cmd="x" * 200)])
    assert text.startswith("Stopped 1 process the agent left running: `") and "…" in text and len(text) < 160


def test_marker_env_names_run_step_and_root(tmp_path: Path) -> None:
    assert leftovers.marker_env("487", 2, "03-coder", tmp_path) == {
        "MIFAL_RUN": "487/2", "MIFAL_STEP": "03-coder", "MIFAL_ROOT": str(tmp_path)}


# ---- the watcher ------------------------------------------------------------------------------------------


RUNNING = {("7/1", "03-coder")}


def test_watcher_flags_only_after_the_minimum_time() -> None:
    w = Watcher(min_s=180)
    assert w.tick(0.0, [_proc(30)], RUNNING) == []
    assert w.tick(179.0, [_proc(30)], RUNNING) == []
    flagged = w.tick(180.0, [_proc(30)], RUNNING)
    assert [(r.pid, r.ticket, r.seq, r.step) for r in flagged] == [(30, "7", 1, "03-coder")]
    assert w.tick(240.0, [_proc(30)], RUNNING) == []  # flagged once
    assert [r.pid for r in w.flagged()] == [30]


def test_watcher_ignores_children_of_a_live_parent_idle_processes_and_ended_steps() -> None:
    w = Watcher(min_s=0)
    procs = [_proc(31, ppid=500), _proc(32, cpu=5.0), _proc(33, step="04-other"), _proc(34, run="9/1")]
    w.tick(0.0, procs, RUNNING)
    assert w.tick(10.0, procs, RUNNING) == []
    assert w.flagged() == []


def test_watcher_restarts_the_clock_when_the_cpu_drops_and_drops_gone_pids() -> None:
    w = Watcher(min_s=100)
    w.tick(0.0, [_proc(40)], RUNNING)
    w.tick(60.0, [_proc(40, cpu=1.0)], RUNNING)  # quiet: the clock starts again
    assert w.tick(120.0, [_proc(40)], RUNNING) == []
    assert [r.pid for r in w.tick(220.0, [_proc(40)], RUNNING)] == [40]
    w.tick(230.0, [], RUNNING)
    assert w.flagged() == []


# ---- macOS: the environment of Apple's shells is hidden ---------------------------------------------------------


def _row(pid: int, ppid: int, pgid: int, cmd: str = "x") -> leftovers.Row:
    return leftovers.Row(pid, ppid, pgid, 0.0, 1, cmd)


def test_infer_marks_descendants_and_members_of_a_marked_group() -> None:
    marks = {"MIFAL_RUN": "7/1", "MIFAL_STEP": "03-coder", "MIFAL_ROOT": "/repo"}
    table = {
        100: _row(100, 1, 100),   # the agent CLI: marker visible
        101: _row(101, 100, 101),  # its shell (env hidden): a child
        102: _row(102, 101, 101),  # a loop the shell started
        103: _row(103, 1, 101),    # a loop whose shell ended: re-parented, same group
        104: _row(104, 1, 104),    # unrelated
        105: _row(105, 100, 50),   # a service group member is never inferred through the group
    }
    found = leftovers.infer(table, {100: marks}, own_pgid=50)
    assert set(found) == {100, 101, 102, 103, 105}  # 105 is a child of the CLI, so it is inferred by parent
    assert found[103] == marks and 104 not in found


def test_infer_never_uses_our_own_process_group() -> None:
    marks = {"MIFAL_RUN": "7/1"}
    table = {100: _row(100, 1, 50), 200: _row(200, 1, 50), 300: _row(300, 1, 60)}
    assert set(leftovers.infer(table, {100: marks}, own_pgid=50)) == {100}


def test_infer_never_takes_the_group_of_an_unmarked_leader() -> None:
    """The SDK starts every agent CLI without a new session: they share the group of the service (#1490). A reader whose
    own group is another one (the agent's shell has its own) must not mark the service or the other agents through it."""
    a = {"MIFAL_RUN": "7/1", "MIFAL_STEP": "03-coder", "MIFAL_ROOT": "/repo"}
    b = {"MIFAL_RUN": "8/1", "MIFAL_STEP": "03-coder", "MIFAL_ROOT": "/repo"}
    table = {
        10: _row(10, 1, 10, "mifal serve"),    # the service: unmarked, leads group 10
        100: _row(100, 10, 10, "claude"),      # a CLI of step A
        200: _row(200, 10, 10, "claude"),      # a CLI of step B
        300: _row(300, 10, 10, "claude"),      # an unmarked agent (merge stage, chat)
        400: _row(400, 10, 10, "python worker"),  # another child of the service
        900: _row(900, 100, 900, "mifal agent stop"),  # the reader, in a group of its own
    }
    found = leftovers.infer(table, {100: a, 200: b}, own_pgid=900)
    assert set(found) == {100, 200, 900}  # 900 is a child of the CLI
    assert found[100] == a and found[200] == b


def test_infer_still_uses_a_group_whose_leader_is_gone_or_marked() -> None:
    marks = {"MIFAL_RUN": "7/1", "MIFAL_STEP": "03-coder", "MIFAL_ROOT": "/repo"}
    table = {
        100: _row(100, 1, 100),   # a marked leader
        101: _row(101, 1, 100),   # a member whose parent ended
        200: _row(200, 1, 150),   # a member of a group whose leader (150) is gone
        201: _row(201, 1, 150),
    }
    found = leftovers.infer(table, {100: marks, 200: marks}, own_pgid=50)
    assert set(found) == {100, 101, 200, 201}


def test_a_command_that_only_names_the_marker_is_not_marked(monkeypatch: pytest.MonkeyPatch) -> None:
    me = os.getpid()
    table = {7001: leftovers.Row(7001, 1, 7001, 0.0, 1, "zsh -c echo MIFAL_RUN=1/1")}
    monkeypatch.setattr(leftovers, "_table", lambda uid: table)
    monkeypatch.setattr(leftovers, "_ps", lambda args: "7001 zsh -c echo MIFAL_RUN=1/1 HOME=/x")
    monkeypatch.setattr(leftovers, "_known", {})
    assert leftovers._read_ps() == [] and me != 7001
