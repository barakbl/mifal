"""An agent may stop only what it started (#1490): the Bash guard's table of refused and allowed forms.

Nothing here runs a command: the guard only reads the text. Never run a real `pkill` or `killall` in a test."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from mifal.runtime.agent_sdk import bash_denial, make_pre_tool_use_hook, tool_denial
from mifal.runtime.stop_guard import STOP_DENIAL

OWN = 4242  # the pid of a program of the agent's own step in these tests


def owns(pid: int) -> bool:
    return pid == OWN


def refused(cmd: str, wt: Path, check=owns) -> bool:
    reason = bash_denial(cmd, wt, owns_pid=check)
    return reason is not None and reason.startswith(STOP_DENIAL)


@pytest.mark.parametrize("cmd", [
    # the incident: a search by the words of a brief
    'pkill -f "playwright test"', "pkill -f playwright", "pkill playwright", "/usr/bin/pkill -9 node", "sudo pkill node",
    "killall node", "killall -9 Google\\ Chrome", "skill -9 node", "fuser -k 8765/tcp", "fuser -km 8765/tcp",
    "npx kill-port 8765", "npx fkill :8765", "fkill node",
    # quotes, variables, runners
    "'pkill' -f x", '"killall" node', "FOO=1 pkill -f x", "k=pkill; $k -f x", "K=killall && $K node",
    "timeout 5 pkill -f x", "nohup pkill -f x &", "find . -name x -exec pkill {} \\;", "env X=1 killall node",
    "echo x | xargs pkill", "command pkill x", "builtin kill -1",
    # kill of a number that comes from a search
    "kill $(pgrep -f playwright)", 'kill -9 "$(pgrep -f playwright)"', "kill `pgrep -f playwright`", "kill -9 `lsof -ti :8765`",
    "kill $(lsof -ti :8765)", "kill $(ps aux | grep node | awk '{print $2}')", "kill -KILL $(pidof node)",
    "pgrep -f x | xargs kill", "lsof -ti :8765 | xargs kill -9", "ps -ef | grep x | awk '{print $2}' | xargs -r kill",
    "for p in $(pgrep node); do kill $p; done", "pgrep node | while read p; do kill -9 $p; done",
    "kill $(cat /tmp/other.pid)", "kill $PID", "kill ${PID}",
    # every program, a group, nothing, a name
    "kill -1", "kill -9 -1", "kill -9 0", "kill 1", "kill 0", "kill -- -1", "kill -9 -4242", "kill", "kill node", "kill -s TERM",
    "kill -9 -- -4242",
    # a number that is not the agent's own
    "kill 9999", "kill -9 9999", "kill -TERM 9999 4242", "kill 4242 9999",
    # inside another command
    'sh -c "pkill -f x"', "bash -c 'killall node'", "sh -c \"sh -c 'pkill x'\"", 'eval "pkill -f x"', 'bash -c "kill $(pgrep x)"',
    "trap 'pkill -f x' EXIT", 'trap "kill -9 $(pgrep x)" EXIT', "cd web && pkill -f vite", "(pkill -f x)", "{ pkill -f x; }",
    "if true; then pkill x; fi", "true || killall node", "echo done; pkill -f x",
    "python3 -c \"import os; os.system('pkill -f x')\"", "node -e \"require('child_process').execSync('killall node')\"",
    "perl -e 'system(\"pkill x\")'",
    # a shell or an interpreter behind a runner, a substitution inside quotes
    "timeout 5 bash -c 'pkill -f \"playwright test\"'", "setsid sh -c 'killall node'", "find . -exec sh -c 'pkill x' \\;",
    "timeout 10 bash -c 'kill $(pgrep node)'", "nohup sh -c 'pkill -f x' &", "timeout 5 python3 -c \"import os; os.system('pkill x')\"",
    'echo "$(pkill -f x)"', 'out="$(killall node)"', 'echo "$(echo $(pkill x))"', 'echo "`pkill -f x`"', 'x="a $(kill -1) b"',
    # what follows `$(jobs -p)` is looked at too
    "kill $(jobs -p) 9999", "kill $(jobs -p) $(pgrep node)", "kill `jobs -p` 9999", "kill `jobs -p` `pgrep node`",
    "kill 9999 $(jobs -p)", "kill $(jobs -p) $", "kill -9 $(jobs -p) $(lsof -ti :8765)",
    # a name set from a search, even in a trap
    "PID=$(pgrep x); trap 'kill $PID' EXIT", "trap 'kill $(pgrep x)' EXIT",
    # a quote left open: read as text
    'echo "oops; pkill -f x',
])
def test_refused(cmd: str, tmp_path: Path) -> None:
    assert refused(cmd, tmp_path), cmd


@pytest.mark.parametrize("cmd", [
    # reading and looking are not stopping
    "pgrep -f playwright", "pgrep -af x", "lsof -ti :8765", "lsof -i :8765", "top -l 1", "jobs", "jobs -p",
    "echo pkill", 'echo "pkill -f x"', "echo killall", "grep pkill docs/x.md", "grep -rn 'kill -9' .", "cat CLAUDE.md | grep pkill",
    'git commit -m "pkill and killall"', "git log --grep=kill", "man kill", "which pkill", "type killall", "command -v pkill",
    "ls killall.txt", "python3 -m pytest tests/test_kill.py", "npx playwright test", "uv run pytest -q", "mifal agent stop",
    "mifal agent stop playwright", "mifal agent stop --dry-run vite", "python3 -m mifal agent stop 4242",
    "python3 -c \"print('hello')\"", "node -e \"console.log(1)\"", "python3 script.py --kill-port",
    # kill of what the agent started
    "kill %1", "kill %%", "kill -9 %2", "kill -TERM %1", "kill -s TERM %1", "kill $!", "kill -9 $!", "kill ${!}", "sleep 100 & kill $!",
    "npx playwright test & kill $!", "npm run dev & pid=$!; sleep 5; kill $pid", "npm run dev & server=$!; kill -9 $server",
    "kill $(jobs -p)", "kill `jobs -p`", "jobs -p | xargs kill", "kill $(jobs -p) 2>/dev/null",
    "kill 4242", "kill -9 4242", "kill -TERM 4242", "kill -s KILL 4242", "kill 4242 4242",
    # signals that stop nothing
    "kill -l", "kill -l 9", "kill -L", "kill -0 $(pgrep -f x)", "kill -0 9999", "kill -s 0 9999",
    # a shell that runs allowed things
    'sh -c "kill %1"', 'bash -c "echo pkill"', "trap 'kill $!' EXIT", "trap 'echo bye' EXIT", 'eval "kill 4242"',
    "npm run dev & PID=$!; trap 'kill $PID' EXIT; npx playwright test", 'npm run dev & PID=$!; sh -c "kill $PID"',
    "sleep 9 & P=$!; trap \"kill -9 $P\" EXIT INT", 'echo "$(jobs -p)"', 'echo "$(date)" "$(echo hi)"', "timeout 5 bash -c 'echo hi'",
    "timeout 5 bash -c 'kill %1'", "wait", "wait $!", "sleep 1 && echo done",
])
def test_allowed(cmd: str, tmp_path: Path) -> None:
    assert bash_denial(cmd, tmp_path, owns_pid=owns) is None, cmd


@pytest.mark.parametrize("cmd", ["ps aux | grep node", "ps -ef"])
def test_looking_at_the_process_list_is_not_a_stop(cmd: str, tmp_path: Path) -> None:
    """The stop guard lets `ps` through. Another guard (#1471) refuses it for agents: it shows the secret path of the phone entry."""
    assert not refused(cmd, tmp_path), cmd


def test_a_pid_that_does_not_exist_is_the_callers_to_judge(tmp_path: Path) -> None:
    """The guard asks `owns_pid`: the caller says yes for a pid that is not there (the signal then does nothing)."""
    assert refused("kill 9999", tmp_path, check=lambda pid: False)
    assert not refused("kill 9999", tmp_path, check=lambda pid: True)


def test_without_owns_pid_a_plain_number_is_not_checked_but_a_search_still_is(tmp_path: Path) -> None:
    assert bash_denial("kill 9999", tmp_path) is None  # not checked: pure callers (closed doors read-only proof)
    assert bash_denial("kill $(pgrep x)", tmp_path) is not None
    assert bash_denial("pkill x", tmp_path) is not None
    assert bash_denial("kill -1", tmp_path) is not None


def test_the_refusal_says_what_to_do_instead(tmp_path: Path) -> None:
    reason = bash_denial('pkill -f "playwright test"', tmp_path, owns_pid=owns)
    assert reason is not None
    assert reason.startswith(STOP_DENIAL)
    assert "mifal agent stop" in reason and "mifal agent stop NAME" in reason
    assert "kill %1" in reason


def test_the_tool_denial_and_the_hook_refuse_it_too(tmp_path: Path) -> None:
    assert tool_denial("Bash", {"command": "killall node"}, tmp_path, owns_pid=owns) is not None
    assert tool_denial("Bash", {"command": "kill 4242"}, tmp_path, owns_pid=owns) is None
    hook = make_pre_tool_use_hook(tmp_path, owns_pid=owns)

    def call(command: str) -> dict:
        data = {"tool_name": "Bash", "tool_input": {"command": command}}
        return asyncio.run(hook(data, "id", None))

    refusal = call('pkill -f "playwright test"')
    assert refusal["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert STOP_DENIAL in refusal["hookSpecificOutput"]["permissionDecisionReason"]
    assert call("kill 9999")["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert call("kill 4242").get("hookSpecificOutput", {}).get("permissionDecision") != "deny"
    assert call("kill $!").get("hookSpecificOutput", {}).get("permissionDecision") != "deny"


# ---- #1570: only the word a runner really starts is a command ----------------------------------------------------


@pytest.mark.parametrize("cmd", [
    "grep -rl foo server | xargs grep -n kill", "find . -exec grep -n pkill {} +", "find . -name skill", "timeout 5 rg killall server",
    "xargs -n 1 grep kill", "xargs -I {} grep -n pkill {}", "xargs -0rn 1 grep killall", "xargs --max-args=1 grep skill",
    "timeout -k 5 10 grep -rn pkill .", "timeout --signal=KILL 5 grep kill x", "sudo timeout 5 rg killall server",
    "find . -name 'kill*' -print", "find . -execdir grep -l skill {} \\;", "echo x | xargs echo kill", "xargs -n1 -P4 grep -c pkill",
    "env X=1 timeout 5 grep killall .",
])
def test_a_search_for_the_word_is_not_a_stop(cmd: str, tmp_path: Path) -> None:
    assert not refused(cmd, tmp_path), cmd


@pytest.mark.parametrize("cmd", [
    "xargs pkill", "xargs -n 1 pkill", "xargs -I {} pkill {}", "xargs -0rn 1 killall", "xargs --max-args=1 pkill x", "xargs -r kill",
    "xargs -n 1 kill -9", "find . -exec pkill x {} \\;", "find . -name x -execdir killall node {} +", "find . -ok pkill x \\;",
    "timeout 5 pkill x", "timeout -k 5 10 pkill x", "timeout --kill-after=5 10 pkill x", "timeout -s KILL 10 killall node",
    "xargs timeout 5 pkill x", "sudo timeout 5 pkill x", "timeout 5 xargs pkill x", "timeout 5 find . -exec pkill x {} \\;",
    "env X=1 xargs killall node", "xargs sudo pkill x", "xargs sh -c 'pkill x'", "find . -exec sh -c 'pkill x' {} \\;",
    "xargs -n 1 bash -c 'killall node'", "timeout 5 sh -c 'pkill x'",
    # an option the guard does not know: both words after it are looked at
    "xargs --unknown pkill x", "xargs --unknown 1 pkill x", "timeout --unknown 5 pkill x", "xargs -Z pkill x", "xargs -Z 1 pkill x",
    "xargs -n 1 npx kill-port 3000",
])
def test_a_runner_that_starts_a_stop_is_still_refused(cmd: str, tmp_path: Path) -> None:
    assert refused(cmd, tmp_path), cmd


def test_the_refusal_names_the_same_stop_command_as_the_brief(tmp_path: Path) -> None:
    from mifal.runtime.brief import stop_rule
    from mifal.runtime.roles import agent_stop_command

    reason = bash_denial("pkill x", tmp_path, owns_pid=owns)
    assert reason is not None
    command = agent_stop_command()
    assert f'"{command}"' in reason and f'"{command} NAME"' in reason and f"`{command} NAME`" in stop_rule()
