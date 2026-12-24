"""The Lab's closed doors (#1387): an agent in a clean copy reaches only the copy, and every refused call is counted."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from lab_helpers import commit, git, make_repo
from runner_helpers import Collector, agent_request

from mifal.runtime import agent_sdk
from mifal.runtime.agent_sdk import SdkAgentRunner, build_options
from mifal.runtime.closed_doors import ClosedDoors
from mifal.runtime.ports import AgentRequest


@pytest.fixture
def world(tmp_path):
    """`real` (the repo that holds the answer, with a worktree folder and a `.mifal`) and `copy` (a clean repo)."""
    real = make_repo(tmp_path / "real")
    (real / ".mifal" / "runtime" / "1" / "worktree").mkdir(parents=True)
    (real / "secret.txt").write_text("the answer")
    copy = make_repo(tmp_path / "copy")
    commit(copy, {"server/a.py": "print(1)\n", "web/b.ts": "export {}\n"}, "work")
    step = tmp_path / "step"
    step.mkdir()
    return real, copy, step / "plan.md", tmp_path


def doors(world) -> ClosedDoors:
    return ClosedDoors(world[1], world[2])


def test_the_files_of_the_copy_are_open_and_the_plan_can_be_written(world):
    real, copy, plan, _ = world
    d = doors(world)
    for name, inp in [
        ("Read", {"file_path": str(copy / "server" / "a.py")}), ("Read", {"file_path": "server/a.py"}), ("Grep", {"pattern": "print", "path": "server"}),
        ("Glob", {"pattern": "**/*.py"}), ("Glob", {"pattern": "server/*.py"}), ("Write", {"file_path": str(plan), "content": "x"}),
        ("Edit", {"file_path": str(plan), "old_string": "a", "new_string": "b"}), ("Read", {"file_path": str(plan)}),
        ("StructuredOutput", {"files": []}),
        ("Bash", {"command": "git log --oneline"}), ("Bash", {"command": "git diff HEAD~1 --stat"}), ("Bash", {"command": "cat server/a.py"}),
        ("Bash", {"command": "ls server && grep -rn print server"}),
    ]:
        assert d.check(name, inp) is None, (name, inp)
    assert d.refused == 0


@pytest.mark.parametrize(
    "name,inp",
    [
        ("Read", lambda real, copy: {"file_path": str(real / "secret.txt")}),
        ("Read", lambda real, copy: {"file_path": "../real/secret.txt"}),
        ("Grep", lambda real, copy: {"pattern": "answer", "path": str(real)}),
        ("Glob", lambda real, copy: {"pattern": "*", "path": str(real)}),
        ("Glob", lambda real, copy: {"pattern": "../real/*"}),
        ("Glob", lambda real, copy: {"pattern": str(real) + "/**"}),
        ("Read", lambda real, copy: {"file_path": str(real / ".mifal" / "runtime" / "1" / "worktree" / "x")}),
        ("Read", lambda real, copy: {"file_path": "~/.mifal/brain/x.md"}),
        ("Write", lambda real, copy: {"file_path": str(real / "x.py"), "content": "x"}),
        ("Write", lambda real, copy: {"file_path": str(copy / "server" / "a.py"), "content": "x"}),
        ("Edit", lambda real, copy: {"file_path": str(copy / "server" / "a.py"), "old_string": "1", "new_string": "2"}),
        ("Bash", lambda real, copy: {"command": f"git -C {real} log"}),
        ("Bash", lambda real, copy: {"command": f"git --git-dir {real}/.git log"}),
        ("Bash", lambda real, copy: {"command": f"cat {real}/secret.txt"}),
        ("Bash", lambda real, copy: {"command": "cat ../real/secret.txt"}),
        ("Bash", lambda real, copy: {"command": "cd .. && ls"}),
        ("Bash", lambda real, copy: {"command": "gh pr list"}),
        ("Bash", lambda real, copy: {"command": "curl https://example.com"}),
        ("Bash", lambda real, copy: {"command": "wget https://example.com"}),
        ("Bash", lambda real, copy: {"command": "python3 -c 'print(1)'"}),
        ("Bash", lambda real, copy: {"command": "echo hi > out.txt"}),
        ("Bash", lambda real, copy: {"command": "mifal brain search 'the answer'"}),
        ("WebFetch", lambda real, copy: {"url": "https://example.com", "prompt": "x"}),
        ("WebSearch", lambda real, copy: {"query": "x"}),
        ("Task", lambda real, copy: {"prompt": "x"}),
        ("Monitor", lambda real, copy: {"command": "ls"}),
        ("mcp__brain__search", lambda real, copy: {"query": "x"}),
    ],
)
def test_everything_else_is_refused_and_counted(world, name, inp):
    real, copy, _, _ = world
    d = doors(world)
    reason = d.check(name, inp(real, copy))
    assert reason and d.refused == 1 and d.reasons == [reason]


def test_a_symlink_out_of_the_copy_is_refused_for_files_and_closes_the_shell(world):
    real, copy, plan, _ = world
    (copy / "link").symlink_to(real, target_is_directory=True)
    (copy / "flink").symlink_to(real / "secret.txt")
    d = ClosedDoors(copy, plan)
    for name, inp in [
        ("Read", {"file_path": "link/secret.txt"}), ("Read", {"file_path": str(copy / "flink")}), ("Glob", {"pattern": "link/**"}),
        ("Glob", {"pattern": "link/*", "path": str(copy)}), ("Grep", {"pattern": "answer", "path": "link"}),
        ("Bash", {"command": "cat link/secret.txt"}), ("Bash", {"command": "cat flink"}), ("Bash", {"command": "cat l*"}),
        ("Bash", {"command": "git log"}),  # every shell command: a glob may follow a link the check cannot see
    ]:
        assert d.check(name, inp), (name, inp)
    assert d.refused == 9
    assert d.check("Read", {"file_path": "server/a.py"}) is None  # the files of the copy stay open


def test_a_link_that_stays_inside_the_copy_is_fine(world):
    _, copy, plan, _ = world
    (copy / "alias.py").symlink_to(copy / "server" / "a.py")
    d = ClosedDoors(copy, plan)
    assert d.check("Read", {"file_path": "alias.py"}) is None and d.check("Bash", {"command": "git log"}) is None


def test_without_a_plan_file_nothing_can_be_written(world):
    d = ClosedDoors(world[1], None)
    assert d.check("Write", {"file_path": str(world[3] / "step" / "plan.md"), "content": "x"}) is not None


def test_the_shell_folder_is_tracked(world):
    d = doors(world)
    assert d.check("Bash", {"command": "cd server"}) is None
    assert d.check("Bash", {"command": "cat a.py"}) is None
    assert d.check("Bash", {"command": "cat ../../real/secret.txt"}) is not None


def test_the_hook_denies_with_a_reason_and_allows_a_proven_command(world):
    d = doors(world)
    hook = d.make_hook()
    deny = asyncio.run(hook({"tool_name": "WebFetch", "tool_input": {"url": "https://x"}}, "1", None))
    assert deny["hookSpecificOutput"]["permissionDecision"] == "deny" and "closed here" in deny["hookSpecificOutput"]["permissionDecisionReason"]
    allow = asyncio.run(hook({"tool_name": "Bash", "tool_input": {"command": "git log"}}, "2", None))
    assert allow["hookSpecificOutput"]["permissionDecision"] == "allow"
    assert asyncio.run(hook({"tool_name": "Read", "tool_input": {"file_path": "server/a.py"}}, "3", None)) == {}
    assert d.refused == 1


# -- the request ---------------------------------------------------------------------------------------------------


def _request(world, **kw: Any) -> AgentRequest:
    _, copy, plan, _ = world
    return agent_request(world[3], cwd=copy, step_dir=plan.parent, role="planner", tools=["Read", "Grep", "Glob", "Bash", "Write", "WebFetch", "WebSearch"], **kw)


def test_closed_doors_build_options_with_the_guard_alone_and_no_web_or_plugins(world):
    o = build_options(_request(world, closed_doors=doors(world)))
    assert o.plugins == [] and not ({"WebFetch", "WebSearch"} & set(o.allowed_tools)) and {"WebFetch", "WebSearch"} <= set(o.disallowed_tools)
    (matcher,) = o.hooks["PreToolUse"]
    assert matcher.matcher == ".*" and len(matcher.hooks) == 1
    assert o.env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false" and o.cwd == str(world[1])


def test_without_closed_doors_the_options_stay_as_they_were(world):
    o = build_options(_request(world))
    assert o.hooks["PreToolUse"][0].matcher == agent_sdk._HOOK_MATCHER and {"WebFetch", "WebSearch"} <= set(o.allowed_tools)
    assert o.plugins == agent_sdk._brain_plugins()


def test_the_working_directory_must_be_the_copy(world):
    req = _request(world, closed_doors=doors(world))
    req.cwd = world[0]
    with pytest.raises(ValueError, match="clean copy"):
        build_options(req)


def test_the_result_says_how_many_calls_were_refused(world, monkeypatch):
    class Boom:
        def __init__(self, options: Any) -> None:
            pass

        async def connect(self) -> None:
            pass

        async def query(self, prompt: Any) -> None:
            pass

        async def receive_response(self):
            raise RuntimeError("the process failed")
            yield  # pragma: no cover

        async def disconnect(self) -> None:
            pass

        async def interrupt(self) -> None:
            pass

    monkeypatch.setattr(agent_sdk, "ClaudeSDKClient", Boom)
    d = doors(world)
    d.check("WebSearch", {"query": "x"})
    d.check("Task", {})
    res = asyncio.run(SdkAgentRunner().run(_request(world, closed_doors=d), Collector()))
    assert res.status == "error" and res.refused_calls == 2
    plain = asyncio.run(SdkAgentRunner().run(agent_request(world[3]), Collector()))
    assert plain.refused_calls is None


def test_a_glob_in_echo_or_printf_cannot_list_files_outside_the_copy(world):
    real, copy, _, _ = world
    d = doors(world)
    for command in (f"echo {real}/*", f"printf '%s\\n' {real}/*", f"echo {real}/.mifal/*", "echo ../*", "cat .*/x", "ls .*/.*/*", "echo .?/*", "cat .[.]/x"):
        assert d.check("Bash", {"command": command}), command
    assert d.refused == 8
    assert d.check("Bash", {"command": "echo '---' && echo server/*"}) is None


def test_a_cd_that_never_ran_does_not_move_the_checked_folder(world):
    _, copy, _, _ = world
    d = doors(world)
    assert d.check("Bash", {"command": "grep -q zzz server/a.py && cd server"}) is None  # grep fails: the shell stays at the root
    assert d.check("Bash", {"command": "cat ../../x"}), "still checked from the copy root"
    assert d.check("Bash", {"command": "cat ../x"})


def test_a_call_the_guard_cannot_read_is_refused_and_counted(world):
    d = doors(world)
    hook = d.make_hook()
    out = asyncio.run(hook({"tool_name": "Read", "tool_input": {"file_path": "a\x00b"}}, None, None))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny" and d.refused == 1
