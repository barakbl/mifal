"""One agent cannot stop another (#1490).

On 25 Dec 2026 `pkill -f "playwright test"` stopped four other agents: their instructions ("run `npx playwright test` as it is")
stood on the command line of their `claude` process, and `pkill -f` compares the whole command line.

Two fake agents run in two steps through the real `SdkAgentRunner` and the real SDK transport; a stub `claude` script
answers the SDK's `initialize` and waits. Its real command line is read with `ps`. The words are searched with `pgrep -f`, which
only lists: a test never runs a real `pkill` or `killall`."""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import stat
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

from mifal.runtime import leftovers
from mifal.runtime.agent_sdk import SdkAgentRunner, _owns_pid, build_options, make_pre_tool_use_hook, move_instructions
from mifal.runtime.stop_guard import STOP_DENIAL
from runner_helpers import Collector, agent_request

STUB = """#!{python}
import json, os, sys, time

if "-v" in sys.argv[1:2] or "--version" in sys.argv[1:2]:
    print("2.1.100 (Claude Code)")
    raise SystemExit(0)
record = os.path.join(os.environ["STUB_RECORD_DIR"], os.environ["MIFAL_STEP"] + ".json")
prompt_file = None
for flag in ("--append-system-prompt-file", "--system-prompt-file"):
    if flag in sys.argv:
        prompt_file = sys.argv[sys.argv.index(flag) + 1]
with open(record + ".tmp", "w") as fh:
    json.dump({{
        "argv": sys.argv, "pid": os.getpid(), "run": os.environ.get("MIFAL_RUN"),
        "prompt_file": prompt_file,
        "prompt_text": open(prompt_file).read() if prompt_file else None,
        "prompt_mode": oct(os.stat(prompt_file).st_mode & 0o777) if prompt_file else None,
    }}, fh)
os.replace(record + ".tmp", record)
for line in sys.stdin:
    try:
        msg = json.loads(line)
    except ValueError:
        continue
    if msg.get("type") == "control_request":
        print(json.dumps({{"type": "control_response", "response": {{
            "subtype": "success", "request_id": msg["request_id"], "response": {{"commands": []}}}}}}), flush=True)
"""


@pytest.fixture
def stub_claude(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    from claude_agent_sdk._internal.transport.subprocess_cli import SubprocessCLITransport

    script = tmp_path / "stub" / "claude"
    script.parent.mkdir()
    script.write_text(STUB.format(python=sys.executable))
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    records = tmp_path / "records"
    records.mkdir()
    monkeypatch.setattr(SubprocessCLITransport, "_find_cli", lambda self: str(script))
    monkeypatch.setenv("CLAUDE_AGENT_SDK_SKIP_VERSION_CHECK", "1")
    monkeypatch.setenv("STUB_RECORD_DIR", str(records))
    monkeypatch.setattr(leftovers, "list_processes", leftovers.read_processes)  # the real table: the guard asks it
    return records


def _request(tmp_path: Path, name: str, token: str, **kw):
    folder = tmp_path / name
    folder.mkdir()
    (folder / "step").mkdir()
    (folder / "wt").mkdir()
    return agent_request(
        folder, ticket=name, role="coder",
        system_prompt=f"## Runtime rules\n- Browser tests: run `npx playwright test {token}` as it is.\n",
        prompt=f"# Issue: {name}\n\nbody of the brief {token}",
        env={**leftovers.marker_env(name, 1, "03-coder", tmp_path), "MIFAL_STEP": name},
        **kw,
    )


def _wait_for(path: Path, what: str, timeout: float = 30.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            return json.loads(path.read_text())
        time.sleep(0.02)  # flaky-ok: polling for the stub's record with a deadline
    raise AssertionError(f"{what} did not start within {timeout}s")


def _command_line(pid: int) -> str:
    return subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(pid)], capture_output=True, text=True, check=False).stdout


def _search(pattern: str) -> set[int]:
    """What `pkill -f PATTERN` would match: `pgrep -f` lists it and signals nothing."""
    out = subprocess.run(["pgrep", "-f", pattern], capture_output=True, text=True, check=False).stdout
    return {int(p) for p in out.split()}


def _forms(pattern: str, token: str, pid2: int) -> list[str]:
    return [
        f'pkill -f "{pattern}"', f"pkill -f {shlex.quote(pattern)}", "pkill -f playwright", "killall node", f"pkill {token}",
        f"kill $(pgrep -f '{pattern}')", f"pgrep -f '{pattern}' | xargs kill", f"kill {pid2}", f"kill -9 {pid2}",
        f"sh -c 'pkill -f \"{pattern}\"'", "kill $(lsof -ti :8765)", f"pgrep -f '{pattern}'",
    ]


async def _two_agents(tmp_path: Path, token: str, records: Path, during):
    """Start both agents, call `during(reqs, seen)` while they run, then stop them."""
    runner = SdkAgentRunner()
    reqs = [_request(tmp_path, name, token) for name in ("first", "second")]
    sinks = [Collector(), Collector()]
    tasks = [asyncio.create_task(runner.run(r, s)) for r, s in zip(reqs, sinks)]
    try:
        seen = {}
        for name in ("first", "second"):
            seen[name] = await asyncio.to_thread(_wait_for, records / f"{name}.json", f"the agent {name}")
        await asyncio.to_thread(during, reqs, seen)
    finally:
        for t in tasks:
            t.cancel()
        for t in tasks:
            try:
                await t
            except asyncio.CancelledError:
                pass


def test_the_command_line_of_a_started_agent_holds_no_text_of_the_brief(tmp_path, stub_claude) -> None:
    token = f"zq1490-{uuid.uuid4().hex[:10]}"
    seen: dict[str, str] = {}

    async def go():
        runner = SdkAgentRunner()
        req = _request(tmp_path, "first", token)
        task = asyncio.create_task(runner.run(req, Collector()))
        try:
            record = await asyncio.to_thread(_wait_for, stub_claude / "first.json", "the agent")
            seen["live"] = _command_line(record["pid"])
            seen["file"] = record["prompt_file"]
            seen["text"] = record["prompt_text"]
            seen["mode"] = record["prompt_mode"]
            seen["argv"] = " ".join(record["argv"])
            seen["step_dir"] = str(req.step_dir)
        finally:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    asyncio.run(go())
    for text in (token, "playwright test", "Runtime rules", "Browser tests", "body of the brief"):
        assert text not in seen["live"], text
        assert text not in seen["argv"], text
    # the instructions came by a file in the step's folder, readable by the owner only, and it is gone afterwards
    assert seen["text"] is not None and f"npx playwright test {token}" in seen["text"]
    assert seen["mode"] == "0o600"
    assert Path(seen["file"]).parent == Path(seen["step_dir"])
    assert not Path(seen["file"]).exists()
    assert "--append-system-prompt-file" in seen["argv"]
    assert "--append-system-prompt " not in seen["argv"]


def test_nothing_the_first_agent_may_run_stops_the_second(tmp_path, stub_claude) -> None:
    token = f"zq1490-{uuid.uuid4().hex[:10]}"
    pattern = f"playwright test {token}"
    outcome: dict = {}

    def during(reqs, seen) -> None:
        outcome["pid2"] = seen["second"]["pid"]
        outcome["live2"] = _command_line(seen["second"]["pid"])
        outcome["matches"] = _search(pattern)
        # the guard of the first agent, with its own step's mark: what is it allowed to run?
        owns = _owns_pid(reqs[0])
        outcome["owns_second"] = owns(seen["second"]["pid"])
        outcome["owns_first_agent"] = owns(seen["first"]["pid"])
        hook = make_pre_tool_use_hook(reqs[0].cwd, owns_pid=owns)
        pid2 = outcome["pid2"]
        outcome["replies"] = {}
        for command in _forms(pattern, token, pid2):  # while the second agent is alive
            data = {"tool_name": "Bash", "tool_input": {"command": command}}
            outcome["replies"][command] = asyncio.run(hook(data, "t", None)).get("hookSpecificOutput", {})
        outcome["after"] = pid2 in _search(pattern)

    async def go():
        await _two_agents(tmp_path, token, stub_claude, during)

    asyncio.run(go())

    # layer 1: a search by the words of the brief finds no agent
    assert pattern not in outcome["live2"]
    assert outcome["pid2"] not in outcome["matches"]
    # layer 2: the second agent is not a program of the first one's step, whatever the pattern
    assert outcome["owns_second"] is False
    assert outcome["owns_first_agent"] is False

    for command, reply in outcome["replies"].items():
        if reply.get("permissionDecision") == "deny":
            assert STOP_DENIAL in reply["permissionDecisionReason"], command
        else:  # allowed: then it is no kill at all, and the second agent is still found by nothing
            assert "kill" not in command, command
    assert outcome["after"] is False


def test_a_resumed_session_and_a_box_agent_keep_their_instructions_off_the_command_line(tmp_path) -> None:
    token = f"zq1490-{uuid.uuid4().hex[:10]}"
    req = _request(tmp_path, "resumed", token, resume_session="session-1")
    options = build_options(req)
    path = move_instructions(options, req.step_dir)
    assert path is not None
    try:
        assert options.system_prompt == {"type": "preset", "preset": "claude_code"}  # no `append`: the text is not an argument
        assert options.extra_args["append-system-prompt-file"] == str(path)
        assert token in path.read_text()
        assert oct(os.stat(path).st_mode & 0o777) == "0o600"
        assert options.resume == "session-1"
    finally:
        path.unlink()

    plain = build_options(agent_request(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path, system_prompt=f"plain {token}"))
    plain.system_prompt = f"plain {token}"  # a plain string (a box agent sends its prompt as text)
    path = move_instructions(plain, tmp_path / "x")
    assert path is not None
    try:
        assert plain.system_prompt == {"type": "file", "path": str(path)}
        assert token in path.read_text()
    finally:
        path.unlink()


def test_no_instructions_means_no_file_and_no_flag(tmp_path) -> None:
    req = agent_request(tmp_path, system_prompt="")
    options = build_options(req)
    assert move_instructions(options, req.step_dir) is None
    assert "append" not in options.system_prompt
    assert "append-system-prompt-file" not in options.extra_args
