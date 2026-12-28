"""A command that takes too long, is cancelled or ends normally leaves nothing running (#1482).

A small fake Playwright starts a server in a process group of its own (as `webServer` does) and writes the server's pid to a
file once the server is ready. Real processes, no fixed sleeps: every wait polls for a file or a process with a deadline."""

from __future__ import annotations

import asyncio
import functools
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from mifal import design_spec_run, phone_audit
from mifal.runtime import leftovers, proc_group
from mifal.runtime.checks_runner import run_shell

SERVER = """
import os, signal, sys, time
ready, mode = sys.argv[1], sys.argv[2]
seen = []
def on_term(*_):
    seen.append(1)
    if mode == "ignore-first" and len(seen) == 1:
        return  # the first SIGTERM is ignored
    os._exit(0)
signal.signal(signal.SIGTERM, on_term)
open(ready + ".tmp", "w").write(str(os.getpid()))
os.replace(ready + ".tmp", ready)
while True:
    time.sleep(0.2)
"""

#: the fake Playwright: starts the server in a session of its own, then waits (it does not handle SIGTERM, like the real one) or exits
PLAYWRIGHT = """
import os, subprocess, sys, time
ready, mode, how = sys.argv[1], sys.argv[2], sys.argv[3]
quiet = {{"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}} if "quiet" in sys.argv else {{}}
subprocess.Popen([sys.executable, "-c", {server!r}, ready, mode], start_new_session=True, **quiet)
while not os.path.exists(ready):
    time.sleep(0.05)
if how == "exit":
    sys.exit(0)
while True:
    time.sleep(0.2)
""".format(server=SERVER)

GRACE_S = 1.5  # the server that ignores the first SIGTERM gets this long before SIGKILL


@pytest.fixture
def real_machine(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(leftovers, "list_processes", leftovers.read_processes)
    monkeypatch.setattr(leftovers, "read_table", lambda: leftovers._table(str(os.getuid())))


def _poll(check, what: str, timeout: float = 30.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        got = check()
        if got:
            return got
        time.sleep(0.02)  # flaky-ok: polling with a deadline
    raise AssertionError(f"timed out waiting for {what}")


def _server_pid(ready: Path) -> int:
    return int(ready.read_text())


def _gone(pid: int) -> bool:
    return not leftovers._alive(pid)


def _kill(ready: Path) -> None:
    try:
        os.kill(_server_pid(ready), signal.SIGKILL)
    except (OSError, ValueError):
        pass


def _script(tmp_path: Path) -> list[str]:
    f = tmp_path / "playwright.py"
    f.write_text(PLAYWRIGHT)
    return [sys.executable, str(f)]


@pytest.mark.parametrize("server", ["obeys", "ignore-first"])
@pytest.mark.parametrize("end", ["timeout", "cancel", "normal"])
def test_no_program_is_left_after_a_timeout_a_cancel_and_a_normal_end(real_machine, tmp_path: Path, end: str, server: str) -> None:
    ready = tmp_path / "ready"
    cmd = [*_script(tmp_path), str(ready), server, "exit" if end == "normal" else "wait"]
    # the clock jumps past the timeout once the server is up; the cancel flag turns true at the same moment
    clock = lambda: 1e9 if ready.exists() else 0.0  # noqa: E731
    kwargs: dict = {"clock": clock, "grace_s": GRACE_S}
    try:
        if end == "timeout":
            with pytest.raises(subprocess.TimeoutExpired):
                proc_group.run(cmd, tmp_path, dict(os.environ), timeout=5, **kwargs)
        elif end == "cancel":
            with pytest.raises(proc_group.Cancelled):
                proc_group.run(cmd, tmp_path, dict(os.environ), cancelled=ready.exists, **kwargs)
        else:
            assert proc_group.run(cmd, tmp_path, dict(os.environ), grace_s=GRACE_S) == 0  # no timeout: it ends by itself
        assert ready.exists()
        _poll(lambda: _gone(_server_pid(ready)), "the server to be gone")
    finally:
        if ready.exists():
            _kill(ready)


def test_a_program_that_cleared_its_environment_goes_too(real_machine, tmp_path: Path) -> None:
    """The server of the fake Playwright is found by the process tree as well as by the mark."""
    ready = tmp_path / "ready"
    child = tmp_path / "child.py"
    child.write_text(
        "import os, subprocess, sys\n"
        f"subprocess.Popen([sys.executable, '-c', {SERVER!r}, {str(ready)!r}, 'obeys'], env={{'PATH': os.environ['PATH']}})\n"
        "import time\nwhile True: time.sleep(0.2)\n"
    )
    clock = lambda: 1e9 if ready.exists() else 0.0  # noqa: E731
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            proc_group.run([sys.executable, str(child)], tmp_path, dict(os.environ), timeout=5, clock=clock, grace_s=GRACE_S)
        _poll(lambda: _gone(_server_pid(ready)), "the server to be gone")
    finally:
        if ready.exists():
            _kill(ready)


def test_the_mark_of_the_work_and_a_job_reach_the_command(tmp_path: Path) -> None:
    out = tmp_path / "env.txt"
    cmd = [sys.executable, "-c", f"import os; open({str(out)!r}, 'w').write(os.environ['MIFAL_MARK'] + ' ' + os.environ['MIFAL_JOB'] + ' ' + os.environ['MIFAL_RUN'] + ' ' + os.environ['MIFAL_STEP'])"]

    async def go() -> None:
        async with proc_group.work("12", 3, "design-check", tmp_path):
            assert proc_group.is_live("12/3", "design-check")
            await asyncio.to_thread(proc_group.run, cmd, tmp_path, dict(os.environ))
        assert not proc_group.is_live("12/3", "design-check")

    asyncio.run(go())
    mark, job, run, step = out.read_text().split()
    parsed = leftovers.parse_mark(mark)
    assert parsed is not None and parsed.owner_pid == os.getpid() and parsed.root == leftovers.path_id(tmp_path)
    assert job and run == "12/3" and step == "design-check"
    assert str(tmp_path) not in mark  # no path of the service leaks into a check


def test_a_cancelled_work_ends_the_thread_that_waits_for_its_command(real_machine, tmp_path: Path) -> None:
    ready = tmp_path / "ready"
    cmd = [*_script(tmp_path), str(ready), "obeys", "wait"]

    async def go() -> None:
        async with proc_group.work("12", 1, "design-check", tmp_path):
            task = asyncio.ensure_future(asyncio.to_thread(proc_group.run, cmd, tmp_path, dict(os.environ), None, grace_s=GRACE_S))
            while not ready.exists():
                await asyncio.sleep(0.02)  # flaky-ok: polling with a deadline of the test timeout
            work = proc_group.current()
            assert work is not None
        # leaving the work (as a cancelled task does) tells the waiting thread
        assert work.is_cancelled()
        with pytest.raises(proc_group.Cancelled):
            await task

    try:
        asyncio.run(go())
        _poll(lambda: _gone(_server_pid(ready)), "the server to be gone")
    finally:
        if ready.exists():
            _kill(ready)


def test_run_shell_that_is_cancelled_leaves_no_server(real_machine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ready = tmp_path / "ready"
    command = " ".join([*_script(tmp_path), str(ready), "ignore-first", "wait"])

    async def go() -> None:
        task = asyncio.ensure_future(run_shell(command, cwd=tmp_path, env={}, timeout_s=600))
        while not ready.exists():
            await asyncio.sleep(0.02)  # flaky-ok: polling with a deadline of the test timeout
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    monkeypatch.setattr(proc_group, "end_async", functools.partial(proc_group.end_async, grace_s=GRACE_S))
    try:
        asyncio.run(go())
        _poll(lambda: _gone(_server_pid(ready)), "the server to be gone")
    finally:
        if ready.exists():
            _kill(ready)


def test_run_shell_after_a_normal_end_stops_what_it_left_unless_it_keeps_running(real_machine, tmp_path: Path) -> None:
    for keep in (False, True):
        ready = tmp_path / f"ready-{keep}"
        # the server lets go of the pipes, as a daemon does (one that holds them is killed with the group, as before)
        command = " ".join([*_script(tmp_path), str(ready), "obeys", "exit", "quiet"])
        try:
            res = asyncio.run(run_shell(command, cwd=tmp_path, env={}, timeout_s=600, keep_running=keep))
            assert res.exit_code == 0
            if keep:  # a setup command may start a database that later checks need
                assert leftovers._alive(_server_pid(ready))
            else:
                _poll(lambda: _gone(_server_pid(ready)), "the server to be gone")
        finally:
            _kill(ready)


def test_a_phone_audit_that_times_out_leaves_no_server(real_machine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Through `run_audit`: its runner is `run_group`; `npx` is the fake Playwright."""
    ready = tmp_path / "ready"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    npx = bin_dir / "npx"
    npx.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{tmp_path / "playwright.py"}" "{ready}" ignore-first wait\n')
    npx.chmod(0o755)
    _script(tmp_path)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    web = tmp_path / "web"
    (web / "e2e").mkdir(parents=True)
    clock = lambda: 1e9 if ready.exists() else 0.0  # noqa: E731
    monkeypatch.setattr(proc_group, "run", functools.partial(proc_group.run, clock=clock, grace_s=GRACE_S))
    try:
        result = phone_audit.run_audit(web, timeout=5, has_webkit=lambda _w: False)
        assert result.timed_out
        _poll(lambda: _gone(_server_pid(ready)), "the server to be gone")
    finally:
        if ready.exists():
            _kill(ready)


def test_the_design_check_run_keeps_what_was_printed_before_a_timeout(real_machine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ready = tmp_path / "ready"
    cmd = [*_script(tmp_path), str(ready), "obeys", "wait"]
    clock = lambda: 1e9 if ready.exists() else 0.0  # noqa: E731
    monkeypatch.setattr(proc_group, "run", functools.partial(proc_group.run, clock=clock, grace_s=GRACE_S))
    try:
        with pytest.raises(subprocess.TimeoutExpired) as info:
            design_spec_run.run_captured(["sh", "-c", "echo before-hang; exec " + " ".join(cmd)], tmp_path, dict(os.environ), timeout=5)
        assert b"before-hang" in (info.value.output or b"")
        _poll(lambda: _gone(_server_pid(ready)), "the server to be gone")
    finally:
        if ready.exists():
            _kill(ready)


# ---- the commands the executor starts itself (#1482): fix proof, explore install, safety-net harness, contract app ------------


def _spawner(tmp_path: Path, ready: Path, how: str) -> str:
    """A shell command: the fake Playwright (a server in a session of its own); `how` is `exit` or `wait`."""
    f = tmp_path / "playwright.py"
    f.write_text(PLAYWRIGHT)
    return f"{sys.executable} {f} {ready} obeys {how} quiet"


def test_job_env_carries_the_mark_of_the_work_and_a_fresh_job(tmp_path: Path) -> None:
    async def go() -> tuple[dict, dict]:
        async with proc_group.work("7", 2, "05-ui", tmp_path, tmp_path / "home") as w:
            inside, _ = proc_group.job_env({"A": "1"})
            assert inside[leftovers.RUN_VAR] == "7/2" and inside[leftovers.STEP_VAR] == "05-ui"
            return inside, w.env

    inside, mark = asyncio.run(go())
    outside, job = proc_group.job_env({"A": "1"})
    assert inside[leftovers.MARK_VAR] == mark[leftovers.MARK_VAR] and inside[leftovers.JOB_VAR]
    assert leftovers.RUN_VAR not in outside and outside[leftovers.JOB_VAR] == job != inside[leftovers.JOB_VAR]


@pytest.mark.parametrize("end", ["timeout", "cancel", "normal"])
def test_the_fix_proof_shell_ends_the_server_it_started(real_machine, tmp_path: Path, end: str) -> None:
    from mifal.runtime import fix_proof

    ready = tmp_path / "ready"
    command = _spawner(tmp_path, ready, "exit" if end == "normal" else "wait")

    async def go() -> object:
        if end == "cancel":
            task = asyncio.ensure_future(fix_proof.run_shell(command, tmp_path, dict(os.environ), 300))
            await asyncio.get_running_loop().run_in_executor(None, lambda: _poll(ready.exists, "the server"))
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            return None
        return await fix_proof.run_shell(command, tmp_path, dict(os.environ), 0.1 if end == "timeout" else 300)

    try:
        got = asyncio.run(go())
        assert got == (0 if end == "normal" else None)
        if end != "timeout":  # the timeout of 0.1 s may come before the server is up
            _poll(lambda: _gone(_server_pid(ready)), "the server to be gone")
    finally:
        if ready.exists():
            _kill(ready)


def test_the_explore_install_ends_what_it_started_unless_it_is_a_worktree_setup(real_machine, tmp_path: Path) -> None:
    from mifal import explorer

    kept, ended = tmp_path / "kept", tmp_path / "ended"
    try:
        code, _out, error = asyncio.run(explorer.run_install(_spawner(tmp_path, kept, "exit"), tmp_path, {}, 60))
        assert (code, error) == (0, None)
        code, _out, error = asyncio.run(explorer.run_install(_spawner(tmp_path, ended, "exit"), tmp_path, {}, 60, keep_running=False))
        assert (code, error) == (0, None)
        _poll(lambda: _gone(_server_pid(ended)), "the server of the install to be gone")
        assert not _gone(_server_pid(kept))  # d5: a setup may leave a database for the checks that follow
    finally:
        for r in (kept, ended):
            if r.exists():
                _kill(r)


def test_the_net_harness_ends_the_server_it_started_after_a_normal_end(real_machine, tmp_path: Path) -> None:
    from mifal.runtime import net_node

    ready = tmp_path / "ready"
    try:
        code, _out = asyncio.run(net_node.run_harness(_spawner(tmp_path, ready, "exit"), tmp_path, []))
        assert code == 0
        _poll(lambda: _gone(_server_pid(ready)), "the server to be gone")
    finally:
        if ready.exists():
            _kill(ready)


def test_the_contract_app_and_its_own_group_server_stop_with_the_client(real_machine, tmp_path: Path) -> None:
    from mifal.runtime import contract_node

    ready = tmp_path / "ready"
    # the app answers on $PORT from a parent that also starts a server in a session of its own (what `webServer` does)
    app = tmp_path / "app.py"
    app.write_text(
        "import os, subprocess, sys, http.server\n"
        f"subprocess.Popen([sys.executable, '-c', {SERVER!r}, {str(ready)!r}, 'obeys'], start_new_session=True)\n"
        "http.server.HTTPServer(('127.0.0.1', int(os.environ['PORT'])), http.server.SimpleHTTPRequestHandler).serve_forever()\n"
    )

    async def go() -> None:
        async with contract_node.open_client({"command": f"{sys.executable} {app}", "ready_timeout_s": 30}, tmp_path):
            _poll(ready.exists, "the server of the app")  # flaky-ok: polling with a deadline

    try:
        asyncio.run(go())
        _poll(lambda: _gone(_server_pid(ready)), "the server of the app to be gone")
    finally:
        if ready.exists():
            _kill(ready)


def test_end_looks_once_more_and_stops_what_started_during_the_grace(real_machine, tmp_path: Path) -> None:
    """A program that appears after the first look (a teardown, a restarting server) is signalled by the second one."""
    ready = tmp_path / "ready"
    job = "job-second-look"
    up = tmp_path / "leader-up"
    leader = subprocess.Popen([sys.executable, "-c", (  # ignores SIGTERM, so the grace is waited out
        f"import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); open({str(up)!r}, 'w').write('1')\n"
        "while True: time.sleep(0.2)")], start_new_session=True)
    _poll(up.exists, "the leader")
    late: list[subprocess.Popen] = []

    def late_start(_s: float) -> None:  # the pause inside the grace: now the late server appears, with the job's mark
        if not late:
            late.append(subprocess.Popen(
                [sys.executable, "-c", SERVER, str(ready), "obeys"], start_new_session=True,
                env={**os.environ, leftovers.JOB_VAR: job}))
            _poll(ready.exists, "the late server")
        time.sleep(0.01)  # flaky-ok: a pause inside the grace loop, which has a deadline of its own

    try:
        proc_group.end(leader.pid, job, leader_running=lambda: leader.poll() is None, grace_s=1.0, sleep=late_start)
        leader.wait(timeout=30)
        _poll(lambda: _gone(_server_pid(ready)) if ready.exists() else False, "the late server to be gone")
    finally:
        for p in (leader, *late):
            if p.poll() is None:
                p.kill()
            p.wait(timeout=30)
