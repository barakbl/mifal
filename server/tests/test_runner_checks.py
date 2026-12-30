from __future__ import annotations

from timing import capped, limit

import asyncio
import os
import textwrap
import time
from pathlib import Path

import pytest

from mifal.runtime.checks_runner import ScriptCheckRunner, parse_check_output
from mifal.runtime.ports import CheckRequest, CheckRunner
from mifal.runtime.redact import Redactor


def script(tmp_path: Path, body: str, name: str = "c.sh") -> Path:
    p = tmp_path / name
    p.write_text("#!/bin/sh\n" + textwrap.dedent(body))
    p.chmod(0o755)
    return p


def req(tmp_path: Path, s: Path, timeout_s: int = 20, env: dict[str, str] | None = None) -> CheckRequest:
    cwd = tmp_path / "wt"
    cwd.mkdir(exist_ok=True)
    return CheckRequest(script=s, cwd=cwd, step_dir=tmp_path / "step", timeout_s=timeout_s, env=env or {})


def run(r: CheckRequest, runner: ScriptCheckRunner | None = None):
    return asyncio.run((runner or ScriptCheckRunner(Redactor(env={}))).run(r))


def assert_gone(pid: int) -> None:
    """Poll until the process no longer exists (the group kill is a signal, not instant)."""
    deadline = time.monotonic() + limit(10)
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        if time.monotonic() > deadline:
            pytest.fail(f"pid {pid} still alive")
        time.sleep(0.05)


def test_protocol() -> None:
    assert isinstance(ScriptCheckRunner(), CheckRunner)


def test_pass_with_logs_and_exit_code(tmp_path: Path) -> None:
    s = script(tmp_path, """
        echo "building"; echo "warn" >&2
        echo '{"status": "pass", "summary": "all good", "details": {"n": 3}}'
    """)
    res = run(req(tmp_path, s))
    assert (res.status, res.summary, res.details, res.exit_code, res.error) == ("pass", "all good", {"n": 3}, 0, None)
    assert res.duration_ms >= 0
    assert "building" in (tmp_path / "step" / "stdout.log").read_text()
    assert (tmp_path / "step" / "stderr.log").read_text() == "warn\n"


def test_fail_status_nonzero_exit(tmp_path: Path) -> None:
    s = script(tmp_path, """echo '{"status":"fail","summary":"2 failing"}'; exit 3""")
    res = run(req(tmp_path, s))
    assert (res.status, res.exit_code, res.error) == ("fail", 3, None)


def test_last_valid_json_wins(tmp_path: Path) -> None:
    s = script(tmp_path, """
        echo '{"status":"fail","summary":"first"}'
        echo 'noise {"not": "a result"} more'
        echo '{"status":"pass","summary":"last", "details": {"x": {"y": [1,2]}}}'
        echo 'trailing garbage {'
    """)
    assert run(req(tmp_path, s)).summary == "last"


@pytest.mark.parametrize("body", ["echo hello", "echo '{\"status\": \"maybe\", \"summary\": \"x\"}'", "exit 1"])
def test_invalid_json_fails(tmp_path: Path, body: str) -> None:
    res = run(req(tmp_path, script(tmp_path, body)))
    assert res.status == "fail" and res.summary == "Check printed no valid JSON result"
    assert res.error == res.summary


def test_missing_or_non_executable_script(tmp_path: Path) -> None:
    res = run(req(tmp_path, tmp_path / "nope.sh"))
    assert res.status == "fail" and res.error and (tmp_path / "step" / "stderr.log").exists()
    p = tmp_path / "plain.sh"
    p.write_text("echo hi")
    assert run(req(tmp_path, p)).status == "fail"


def test_env_cwd_and_redacted_logs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INHERITED_FLAG", "yes")
    s = script(tmp_path, """
        echo "$MIFAL_TICKET $INHERITED_FLAG $(pwd -P)"
        echo "secret=$MY_API_TOKEN"
        echo '{"status":"pass","summary":"ok"}'
    """)
    r = req(tmp_path, s, env={"MIFAL_TICKET": "42", "MY_API_TOKEN": "tok-abcdefgh-123456"})
    res = run(r, ScriptCheckRunner(Redactor(env={"MY_API_TOKEN": "tok-abcdefgh-123456"})))
    out = (tmp_path / "step" / "stdout.log").read_text()
    assert res.status == "pass" and f"42 yes {r.cwd.resolve()}" in out
    assert "tok-abcdefgh" not in out and "secret=«redacted»" in out


@pytest.mark.timing
def test_timeout_kills_process_group(tmp_path: Path) -> None:
    pidfile = tmp_path / "child.pid"
    s = script(tmp_path, f"""
        sleep 60 &
        echo $! > {pidfile}
        echo started
        wait
    """)
    t = time.monotonic()
    res = run(req(tmp_path, s, timeout_s=1))
    assert time.monotonic() - t < limit(10)
    assert (res.status, res.error, res.summary, res.timed_out) == ("fail", "timeout after 1s", "Timed out after 1s", True)
    pid = int(pidfile.read_text())
    assert_gone(pid)
    assert "started" in (tmp_path / "step" / "stdout.log").read_text()


def test_cancellation_kills_group(tmp_path: Path) -> None:
    pidfile = tmp_path / "pid"
    s = script(tmp_path, f"sleep 60 &\necho $! > {pidfile}\nwait\n")

    async def main() -> None:
        task = asyncio.create_task(ScriptCheckRunner().run(req(tmp_path, s)))
        for _ in range(int(limit(10) / 0.05)):
            await asyncio.sleep(0.05)
            if pidfile.exists() and pidfile.read_text().strip():
                break
        assert pidfile.exists() and pidfile.read_text().strip(), "script never wrote its pid"
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(main())
    pid = int(pidfile.read_text())
    assert_gone(pid)


@pytest.mark.timing
def test_lingering_background_child_does_not_hang(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from mifal.runtime import checks_runner
    monkeypatch.setattr(checks_runner, "_DRAIN_TIMEOUT_S", 0.5)
    s = script(tmp_path, """
        sleep 60 &
        echo '{"status":"pass","summary":"ok"}'
    """)
    t = time.monotonic()
    res = run(req(tmp_path, s))
    assert res.status == "pass" and time.monotonic() - t < capped(45, 58)  # the child lives 60 s


@pytest.mark.timing
def test_lingering_background_child_does_not_hang_shell_or_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Same for worktree setup and the explorer's install: the command's own exit ends the wait, not its pipes."""
    from mifal.runtime import checks_runner
    from mifal.runtime.checks_runner import run_shell
    monkeypatch.setattr(checks_runner, "_DRAIN_TIMEOUT_S", 0.5)
    t = time.monotonic()
    res = asyncio.run(run_shell("sleep 60 & echo ready", cwd=tmp_path, env={}, timeout_s=20))
    assert res.exit_code == 0 and not res.timed_out and "ready" in res.output
    assert time.monotonic() - t < capped(45, 58)  # the child lives 60 s

    from mifal.explorer import run_install
    t = time.monotonic()
    code, output, error = asyncio.run(run_install("sleep 60 & echo installed", tmp_path, {}, 20))
    assert code == 0 and error is None and "installed" in output
    assert time.monotonic() - t < capped(45, 58)  # the child lives 60 s


def test_log_cap_keeps_tail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from mifal.runtime import checks_runner
    monkeypatch.setattr(checks_runner, "LOG_CAP_BYTES", 1000)
    s = script(tmp_path, """
        i=0; while [ $i -lt 500 ]; do echo "line-$i-padding-padding"; i=$((i+1)); done
        echo '{"status":"pass","summary":"big"}'
    """)
    res = run(req(tmp_path, s))
    log = (tmp_path / "step" / "stdout.log").read_text()
    assert res.summary == "big" and len(log.encode()) <= 1000 and "line-0-" not in log


def test_parse_check_output_unit() -> None:
    assert parse_check_output("") is None
    assert parse_check_output('{"status":"pass","summary":"s"}').summary == "s"
    assert parse_check_output('x {"status":"pass"} y') is None


def test_old_script_with_argument_list_too_long_names_the_cause(tmp_path: Path) -> None:
    from mifal.runtime.envcheck import classify_failure

    res = run(req(tmp_path, script(tmp_path, """
        echo "c.sh: line 9: /usr/bin/python3: Argument list too long" >&2
        exit 0
    """)))
    assert res.status == "fail" and "Argument list too long" in res.summary
    assert res.error == res.summary and res.category == "code"
    assert classify_failure(res) != "environment"
