"""`mifal agent stop [NAME]` (#1490): an agent stops programs of its own step, and nothing else.

Real Python child processes carry the step's mark in their environment, as in `test_leftovers.py`. Apple's own `sleep` and
`sh` hide their environment from `ps` on macOS, so the programs are Python."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest
from typer.testing import CliRunner

from mifal import cli_agent
from mifal.cli import app
from mifal.runtime import leftovers
from mifal.runtime.leftovers import Proc

runner = CliRunner()
#: no real process has this pid as its parent, so no real child of this test counts as an agent
NOT_A_SERVER = 2**22 + 12345


@pytest.fixture
def step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """The mark of the agent that runs the command: unique to this test, so no real run on this machine matches."""
    mark = {"run": f"{os.getpid()}7/1", "step": "03-coder", "root": str(tmp_path / "repo")}
    monkeypatch.setenv("MIFAL_RUN", mark["run"])
    monkeypatch.setenv("MIFAL_STEP", mark["step"])
    monkeypatch.setenv("MIFAL_ROOT", mark["root"])
    monkeypatch.setattr(leftovers, "list_processes", leftovers.read_processes)
    monkeypatch.setattr(leftovers, "server_pid_of", lambda *a, **k: NOT_A_SERVER)
    monkeypatch.setattr(cli_agent, "GRACE_S", 1.0)
    return mark


@pytest.fixture
def programs():
    spawned: list[subprocess.Popen] = []
    yield spawned
    for p in spawned:
        if p.poll() is None:
            p.kill()
        p.wait(timeout=20)


def _spawn(programs: list, mark: dict[str, str], *, step: str | None = None, root: str | None = None, ignore_term: bool = False,
           ready: Path | None = None) -> tuple[subprocess.Popen, str]:
    """A marked Python program that sleeps; returns it and the word in its command that names it."""
    word = f"prog-{uuid.uuid4().hex[:10]}"
    code = f"import signal, time\n# {word}\n"
    if ignore_term:
        code += "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
    if ready is not None:
        code += f"open({str(ready)!r}, 'w').write('ready')\n"
    code += "time.sleep(1000)\n"
    env = {**os.environ, "MIFAL_RUN": mark["run"], "MIFAL_STEP": step or mark["step"], "MIFAL_ROOT": root or mark["root"]}
    proc = subprocess.Popen([sys.executable, "-c", code], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)
    programs.append(proc)
    return proc, word


def _poll(check, what: str, timeout: float = 20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        got = check()
        if got:
            return got
        time.sleep(0.05)  # flaky-ok: polling with a deadline
    raise AssertionError(f"timed out waiting for {what}")


def _listed(word: str) -> bool:
    return any(word in p.command for p in leftovers.scan())


def _json(args: list[str]) -> tuple[int, dict]:
    result = runner.invoke(app, ["agent", "stop", *args, "--json"])
    return result.exit_code, json.loads(result.stdout)


def test_it_stops_a_program_of_its_own_step(step, programs) -> None:
    proc, word = _spawn(programs, step)
    _poll(lambda: _listed(word), "the program to carry its mark")
    code, out = _json([word])
    assert code == 0, out
    assert [s["signal"] for s in out["stopped"]] == ["SIGTERM"]
    assert out["step"] == {"run": step["run"], "id": "03-coder"} and out["dry_run"] is False
    assert proc.wait(timeout=20) is not None  # gone
    assert out["stopped"][0]["pid"] == proc.pid and word in out["stopped"][0]["command"]


def test_it_stops_by_pid_too(step, programs) -> None:
    proc, word = _spawn(programs, step)
    _poll(lambda: _listed(word), "the program to carry its mark")
    result = runner.invoke(app, ["agent", "stop", str(proc.pid)])
    assert result.exit_code == 0, result.output
    assert f"stopped {proc.pid} (SIGTERM)" in result.stdout
    proc.wait(timeout=20)


def test_a_program_of_another_step_is_refused_and_stays_alive(step, programs) -> None:
    other, word = _spawn(programs, step, step="04-reviewer")
    elsewhere, word2 = _spawn(programs, step, root=str(Path(step["root"]).parent / "other-repo"))
    _poll(lambda: _listed(word) and _listed(word2), "both programs to carry their mark")
    code, out = _json([word])
    assert code == 5 and out["error"]["code"] == "not_yours", out
    assert "another step" in out["error"]["message"] and out["error"]["next"]
    result = runner.invoke(app, ["agent", "stop", word])
    assert result.exit_code == 5
    assert result.stderr.startswith("error: ") and " next: " in result.stderr  # the one-line error form
    # a program of the same step in another repo is not this step's either (the root is part of the mark)
    code2, out2 = _json([word2])
    assert code2 in (4, 5)
    assert other.poll() is None and elsewhere.poll() is None  # nobody was signalled


def test_a_pid_nobody_started_is_refused(step, programs) -> None:
    bare = {k: v for k, v in os.environ.items() if k not in ("MIFAL_RUN", "MIFAL_STEP", "MIFAL_ROOT")}  # no mark: nobody's program
    plain = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1000)"], env=bare, stdout=subprocess.DEVNULL)
    programs.append(plain)
    code, out = _json([str(plain.pid)])
    assert code == 5 and out["error"]["code"] == "not_yours", out
    assert plain.poll() is None


def test_a_program_that_ignores_sigterm_gets_sigkill(step, programs, tmp_path: Path) -> None:
    ready = tmp_path / "ready"
    proc, word = _spawn(programs, step, ignore_term=True, ready=ready)
    _poll(lambda: ready.exists() and _listed(word), "the program to ignore SIGTERM")
    code, out = _json([word])
    assert code == 0, out
    assert [s["signal"] for s in out["stopped"]] == ["SIGKILL"]
    assert proc.wait(timeout=20) == -9


def test_dry_run_signals_nothing(step, programs) -> None:
    proc, word = _spawn(programs, step)
    _poll(lambda: _listed(word), "the program to carry its mark")
    code, out = _json([word, "--dry-run"])
    assert code == 0 and out["dry_run"] is True and out["stopped"] == []
    assert [p["pid"] for p in out["programs"]] == [proc.pid]
    text = runner.invoke(app, ["agent", "stop", word, "--dry-run"])
    assert text.exit_code == 0 and f"would stop {proc.pid}" in text.stdout
    assert proc.poll() is None  # still running


def test_without_a_name_it_lists_the_programs_of_the_own_step_only(step, programs) -> None:
    mine, word = _spawn(programs, step)
    other, word2 = _spawn(programs, step, step="04-reviewer")
    _poll(lambda: _listed(word) and _listed(word2), "both programs to carry their mark")
    code, out = _json([])
    assert code == 0 and out["stopped"] == []
    listed = {p["pid"] for p in out["programs"]}
    assert mine.pid in listed and other.pid not in listed
    assert all({"pid", "command", "running_s"} <= set(p) for p in out["programs"])
    text = runner.invoke(app, ["agent", "stop"])
    assert text.exit_code == 0 and str(mine.pid) in text.stdout and str(other.pid) not in text.stdout
    assert mine.poll() is None and other.poll() is None


def test_it_lists_nothing_when_nothing_runs(step) -> None:
    result = runner.invoke(app, ["agent", "stop"])
    assert result.exit_code == 0 and "no program of your step is running" in result.stdout


def test_no_match_exits_4(step) -> None:
    code, out = _json(["no-such-program-1490"])
    assert code == 4 and out["error"]["code"] == "not_found"


def test_outside_an_agent_step_it_exits_2(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("MIFAL_RUN", "MIFAL_STEP", "MIFAL_ROOT"):
        monkeypatch.delenv(name, raising=False)
    result = runner.invoke(app, ["agent", "stop", "x"])
    assert result.exit_code == 2
    assert result.stderr.startswith("error: ") and " next: " in result.stderr


def test_an_agent_and_the_commands_own_parents_are_never_listed_or_stopped(step, monkeypatch: pytest.MonkeyPatch) -> None:
    """The agent is a marked process whose parent is the server; so are the CLIs of the step's research sub-agents."""
    run, st, root = step["run"], step["step"], step["root"]
    server = 4_000_001
    table = [
        Proc(4_000_010, server, run, st, root, 1.0, 100, "claude --output-format stream-json"),  # the agent
        Proc(4_000_011, server, run, st, root, 1.0, 100, "claude --output-format stream-json"),  # a research sub-agent
        Proc(4_000_012, 4_000_010, run, st, root, 1.0, 100, "node vite"),  # its program
        Proc(os.getppid(), 4_000_010, run, st, root, 1.0, 100, "the command's own parent"),
    ]
    sent: list[int] = []
    monkeypatch.setattr(leftovers, "list_processes", lambda: list(table))
    monkeypatch.setattr(leftovers, "server_pid_of", lambda *a, **k: server)
    monkeypatch.setattr(leftovers, "_send", lambda pid, sig: sent.append(pid) or False)
    result = runner.invoke(app, ["agent", "stop", "--json"])
    out = json.loads(result.stdout)
    assert [p["pid"] for p in out["programs"]] == [4_000_012]
    refused = runner.invoke(app, ["agent", "stop", "stream-json", "--json"])
    assert refused.exit_code == 5 and json.loads(refused.stdout)["error"]["code"] == "not_yours"
    assert sent == []


def test_own_programs_and_the_question_of_the_guard(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    run, st, root = "5/1", "03-coder", str(tmp_path)
    server = os.getpid()
    mine = os.getpid()  # a pid that exists: the guard's "exists" check
    table = [
        Proc(4_000_020, server, run, st, root, 1.0, 5, "claude"),
        Proc(4_000_021, 4_000_020, run, st, root, 1.0, 5, "npx playwright test"),
        Proc(4_000_022, 1, run, st, root, 1.0, 5, "node leftover"),
        Proc(4_000_023, 4_000_020, "6/1", st, root, 1.0, 5, "another run's program"),
    ]
    monkeypatch.setattr(leftovers, "list_processes", lambda: list(table))
    own = leftovers.own_programs(run, st, root, server)
    assert {p.pid for p in own} == {4_000_021, 4_000_022}
    owns = leftovers.owns_pid_for(run, st, root, server)
    monkeypatch.setattr(leftovers, "_exists", lambda pid: pid != 4_000_099)
    assert owns(4_000_021) and owns(4_000_022)  # its own programs
    assert not owns(4_000_020)  # the agent
    assert not owns(4_000_023)  # another run's
    assert not owns(mine)  # a process that is not marked
    assert owns(4_000_099)  # a pid that does not exist stops nothing
    assert not owns(1) and not owns(0)


def test_what_mifal_itself_stopped_is_remembered_for_a_short_while(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    proc = Proc(4_000_030, 1, "5/1", "03-coder", str(tmp_path), 1.0, 5, "claude")
    assert not leftovers.stopped_by_mifal(tmp_path, "5/1", "03-coder")
    leftovers.stop([proc], 0.0, alive=lambda pid: False, send=lambda pid, sig: True)
    assert leftovers.stopped_by_mifal(tmp_path, "5/1", "03-coder")
    assert leftovers.stopped_by_mifal(tmp_path, "5/1", "")  # the run as a whole
    assert not leftovers.stopped_by_mifal(tmp_path, "5/1", "04-reviewer")
    assert not leftovers.stopped_by_mifal(tmp_path, "6/1", "03-coder")
    assert not leftovers.stopped_by_mifal(tmp_path / "other", "5/1", "03-coder")
    assert not leftovers.stopped_by_mifal(tmp_path, "5/1", "03-coder", within_s=-1)
