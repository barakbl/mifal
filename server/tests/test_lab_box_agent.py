"""An agent with a box (#1390), without Docker: the options given to the SDK switch off every built-in tool, any other call is
refused and counted, and the fake agent goes through the same gate."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from claude_agent_sdk import AssistantMessage, TextBlock, ToolUseBlock
from runner_helpers import Collector, agent_request

from mifal import lab_box, lab_tools, lab_try
from mifal.runtime import agent_sdk
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.closed_doors import ClosedDoors
from mifal.runtime.agent_sdk import TraceMapper, _State, build_options
from mifal.runtime.ports import AgentRequest

BUILTINS = ["Bash", "Read", "Write", "Edit", "MultiEdit", "Glob", "Grep", "WebFetch", "WebSearch", "Task", "Agent", "NotebookEdit", "Monitor", "TodoWrite", "Skill"]


class FakeBox:
    """A box that records what reaches it (the real one is in test_lab_box_docker.py)."""

    def __init__(self, checked: bool = True) -> None:
        self.checked = checked
        self.log = lab_box.BoxLog()
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def call(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((op, args))
        self.log.calls.append({"tool": op, "what": str(args.get("path") or args.get("command") or ""), "seconds": 0.01, "exit_code": 0, "ok": True})
        return {"ok": True, "output": f"did {op}", "exit_code": 0}


def box_request(tmp_path: Path, box: Any, **kw: Any) -> AgentRequest:
    kw.setdefault("ticket", "lab-try-box")
    kw.setdefault("tools", list(lab_tools.NAMES))
    return agent_request(tmp_path, role="explorer", box=box, **kw)


def hook_of(options: Any) -> Any:
    (matcher,) = options.hooks["PreToolUse"]
    assert matcher.matcher == ".*"  # every tool: the hook sees every call, whatever its name
    (hook,) = matcher.hooks
    return hook


def test_the_sdk_options_switch_off_every_built_in_tool(tmp_path: Path) -> None:
    box = FakeBox()
    options = build_options(box_request(tmp_path, box))
    assert options.tools == []  # no built-in definition reaches the model
    assert options.allowed_tools == lab_tools.NAMES == [f"mcp__box__{t}" for t in ("run", "read", "write", "edit", "search")]
    assert set(BUILTINS) <= set(options.disallowed_tools)
    assert list(options.mcp_servers) == ["box"] and options.strict_mcp_config is True
    assert options.setting_sources == [] and options.plugins == []
    assert options.permission_mode == "dontAsk"
    assert isinstance(options.system_prompt, str) and "Claude Code" not in options.system_prompt  # not the preset
    assert options.env["MIFAL_AGENT"] == "1" and options.env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"
    assert float(options.env["MCP_TOOL_TIMEOUT"]) > 610_000  # a command may run 600 s


def test_cost_model_turns_and_time_limits_are_the_same_as_for_every_agent(tmp_path: Path) -> None:
    req = box_request(tmp_path, FakeBox(), model="claude-sonnet-x", max_turns=7, max_budget_usd=0.9)
    options = build_options(req)
    assert options.model == "claude-sonnet-x" and options.max_turns == 7 and options.max_budget_usd == 0.9
    assert options.max_buffer_size == agent_sdk.MAX_BUFFER_BYTES


def test_a_request_without_a_box_is_unchanged(tmp_path: Path) -> None:
    options = build_options(agent_request(tmp_path))
    assert options.tools == ["Read"] and not options.mcp_servers and options.strict_mcp_config is False
    assert options.setting_sources == ["project"]


def test_an_unchecked_box_or_a_box_with_host_tools_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="locked-box check"):
        build_options(box_request(tmp_path, FakeBox(checked=False)))
    with pytest.raises(ValueError, match="no web"):
        build_options(box_request(tmp_path, FakeBox(), read_dirs=[tmp_path]))
    with pytest.raises(ValueError, match="no web"):
        build_options(box_request(tmp_path, FakeBox(), bash_only="mifal brain search"))
    with pytest.raises(ValueError, match="no closed doors"):
        build_options(box_request(tmp_path, FakeBox(), closed_doors=ClosedDoors(tmp_path, None)))


@pytest.mark.parametrize("name", [*BUILTINS, "mcp__other__x", "mcp__claude_ai_Gmail__send", "NoSuchTool", "mcp__box__delete"])
def test_the_hook_denies_everything_but_the_box_tools_and_counts_it(tmp_path: Path, name: str) -> None:
    box = FakeBox()
    hook = hook_of(build_options(box_request(tmp_path, box)))
    out = asyncio.run(hook({"tool_name": name, "tool_input": {"command": "id"}}, "t1", None))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny" and name in out["hookSpecificOutput"]["permissionDecisionReason"]
    assert box.log.refused == [name]


def test_the_hook_lets_the_box_tools_through(tmp_path: Path) -> None:
    box = FakeBox()
    hook = hook_of(build_options(box_request(tmp_path, box)))
    for name in lab_tools.NAMES:
        assert asyncio.run(hook({"tool_name": name, "tool_input": {}}, "t", None)) == {}
    assert box.log.refused == []
    # the structured answer is allowed only when the request has a schema
    assert asyncio.run(hook({"tool_name": "StructuredOutput", "tool_input": {}}, "t", None))["hookSpecificOutput"]["permissionDecision"] == "deny"
    with_schema = hook_of(build_options(box_request(tmp_path, box, output_schema={"type": "object"})))
    assert asyncio.run(with_schema({"tool_name": "StructuredOutput", "tool_input": {}}, "t", None)) == {}


def test_a_call_the_cli_rejects_without_the_hook_is_counted_from_the_messages(tmp_path: Path) -> None:
    box = FakeBox()
    state = _State(box=box)
    mapper = TraceMapper()

    def see(msg: Any) -> None:
        agent_sdk.SdkAgentRunner._see(msg, mapper, lambda e: None, state)

    see(AssistantMessage(content=[ToolUseBlock(id="t1", name="Bash", input={"command": "id"}), TextBlock(text="x")], model="m"))
    see(AssistantMessage(content=[ToolUseBlock(id="t2", name="mcp__box__run", input={"command": "id"})], model="m"))
    assert box.log.refused == ["Bash"]
    box.log.refuse("Bash", "t1")  # the hook saw the same call: it counts once
    assert box.log.refused == ["Bash"]


def test_a_state_without_a_box_counts_nothing() -> None:
    state = _State()
    agent_sdk.SdkAgentRunner._see(AssistantMessage(content=[ToolUseBlock(id="t1", name="Bash", input={})], model="m"), TraceMapper(), lambda e: None, state)
    assert state.box is None


def test_the_box_tools_pass_only_their_own_keys_to_the_box() -> None:
    box = FakeBox()
    tools = {t.name: t for t in lab_tools.make_tools(box)}
    assert list(tools) == list(lab_tools.TOOLS)
    result = asyncio.run(tools["run"].handler({"command": "ls", "op": "write", "path": "/etc/x"}))
    assert box.calls == [("run", {"command": "ls"})]
    assert result["content"][0]["text"] == "did run\n[exit code 0]" and "is_error" not in result


def test_a_failed_box_call_is_an_error_answer_not_a_crash() -> None:
    class Broken(FakeBox):
        async def call(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            raise lab_box.BoxError("the box is not checked or already removed")

    result = asyncio.run({t.name: t for t in lab_tools.make_tools(Broken())}["read"].handler({"path": "a"}))
    assert result["is_error"] is True and "not checked" in result["content"][0]["text"]
    assert lab_tools.answer_text("run", {"ok": True, "output": "hi", "exit_code": 2}) == ("hi\n[exit code 2]", False)


# ---- the fake agent ----


def script(tmp_path: Path, calls: list[dict[str, Any]], edits: list[dict[str, Any]] | None = None) -> Path:
    path = tmp_path / "script.yaml"
    rule: dict[str, Any] = {"match": {"ticket": "host-shell"}, "text": "done", "tool_calls": calls}
    if edits:
        rule["edits"] = edits
    path.write_text(yaml.safe_dump({"defaults": {"delay_s": 0.0}, "responses": [rule]}))
    return path


def test_a_fake_agent_that_asks_for_the_hosts_shell_is_refused(tmp_path: Path) -> None:
    box = FakeBox()
    canary = tmp_path / "wt" / "canary.txt"
    runner = FakeAgentRunner(script(
        tmp_path,
        [{"tool": "Bash", "input": {"command": f"touch {canary}"}}, {"tool": "Write", "input": {"file_path": str(canary)}},
         {"tool": "WebFetch", "input": {"url": "https://example.com"}}, {"tool": "mcp__box__run", "input": {"command": "ls"}}],
        edits=[{"path": "canary.txt", "content": "host write"}],
    ))
    seen = Collector()
    result = asyncio.run(runner.run(box_request(tmp_path, box, ticket="host-shell"), seen))
    assert result.status == "ok"
    assert box.log.refused == ["Bash", "Write", "WebFetch"]  # refused and counted
    assert box.calls == [("run", {"command": "ls"})]  # only the box tool reached the box
    assert not canary.exists()  # `edits` write on the host: never for an agent with a box
    refusals = [e for e in seen.entries if e.kind == "tool_result" and e.is_error]
    assert len(refusals) == 3 and all("not available" in (e.text or "") for e in refusals)


def test_the_fake_agent_without_a_box_still_applies_its_edits(tmp_path: Path) -> None:
    runner = FakeAgentRunner(script(tmp_path, [], edits=[{"path": "out.txt", "content": "x"}]))
    asyncio.run(runner.run(agent_request(tmp_path, ticket="host-shell"), Collector()))
    assert (tmp_path / "wt" / "out.txt").read_text() == "x"


def test_the_fixed_task_of_try_box_goes_to_the_box_in_order(tmp_path: Path) -> None:
    box = FakeBox()
    result = asyncio.run(FakeAgentRunner().run(box_request(tmp_path, box), Collector()))
    assert result.status == "ok" and result.text == lab_try.FAKE_SUMMARY
    assert [op for op, _ in box.calls] == ["write", "run", "edit", "run", "read"]
    assert box.log.refused == []


def test_the_report_of_a_paid_run_survives_a_box_that_was_removed_during_it(tmp_path: Path) -> None:
    class Gone(FakeBox):
        async def call(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "read":  # the judge's read, after the agent: the box was removed meanwhile
                raise lab_box.BoxError("the box is not checked or already removed")
            return await super().call(op, args)

    class Agents:
        async def run(self, req: AgentRequest, sink: Any) -> Any:
            from mifal.runtime.ports import AgentResult

            req.box.log.refuse("Bash")
            return AgentResult(status="ok", cost_usd=0.42, num_turns=3, model="m")

    report = lab_try.TryReport()
    box = Gone()
    asyncio.run(lab_try._agent(tmp_path, Agents(), box, report, "20260101-000000", lambda _m: None))
    assert report.cost_usd == 0.42 and report.turns == 3 and report.refused == ["Bash"] and report.trace
    (failed,) = report.worked
    assert not failed.ok and "already removed" in failed.detail


# -- the `left` tool of an Explore (#1464) ------------------------------------------------------------------------------------


class ExploreBox(FakeBox):
    def __init__(self) -> None:
        super().__init__()
        self.status = lambda: "Time left: 12 minutes of work."
        self.note = lambda: "Write your report now."


def test_a_box_with_a_status_has_the_left_tool_and_no_other_box_has_it() -> None:
    assert lab_tools.names(FakeBox()) == lab_tools.NAMES and "mcp__box__left" not in lab_tools.names(None)
    assert lab_tools.names(ExploreBox()) == [*lab_tools.NAMES, "mcp__box__left"]
    assert lab_tools.allowed("mcp__box__left", None, ExploreBox()) and not lab_tools.allowed("mcp__box__left", None, FakeBox())
    assert not lab_tools.allowed("mcp__box__left")
    assert [t.name for t in lab_tools.make_tools(FakeBox())] == list(lab_tools.TOOLS)
    assert [t.name for t in lab_tools.make_tools(ExploreBox())] == [*lab_tools.TOOLS, "left"]


def test_left_says_what_is_left_and_every_answer_carries_the_note(tmp_path: Path) -> None:
    box = ExploreBox()
    tools = {t.name: t for t in lab_tools.make_tools(box)}
    left = asyncio.run(tools["left"].handler({}))
    assert left["content"][0]["text"] == "Time left: 12 minutes of work.\n\nWrite your report now."
    ran = asyncio.run(tools["run"].handler({"command": "ls"}))
    assert ran["content"][0]["text"] == "did run\n[exit code 0]\n\nWrite your report now."
    box.note = lambda: ""
    assert asyncio.run(tools["read"].handler({"path": "x"}))["content"][0]["text"] == "did read"  # no note, no change


def test_the_sdk_options_and_the_hook_for_an_explore_allow_left_and_still_refuse_everything_else(tmp_path: Path) -> None:
    box = ExploreBox()
    options = build_options(box_request(tmp_path, box, tools=lab_tools.names(box)))
    assert options.allowed_tools[-1] == "mcp__box__left" and set(BUILTINS) <= set(options.disallowed_tools)
    hook = hook_of(options)
    assert asyncio.run(hook({"tool_name": "mcp__box__left", "tool_input": {}}, "t", None)) == {}
    out = asyncio.run(hook({"tool_name": "Bash", "tool_input": {}}, "t2", None))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny" and "mcp__box__left" in out["hookSpecificOutput"]["permissionDecisionReason"]
    assert box.log.refused == ["Bash"]


def test_the_fake_agent_answers_left_from_the_box_status_and_refuses_the_rest(tmp_path: Path) -> None:
    from mifal.runtime import agent_fake

    box = ExploreBox()
    req = box_request(tmp_path, box, tools=lab_tools.names(box))
    entries = asyncio.run(agent_fake._box_call(req, "t1", {"tool": "mcp__box__left", "input": {}}))
    assert entries[1].text == "Time left: 12 minutes of work.\n\nWrite your report now." and not entries[1].is_error
    refused = asyncio.run(agent_fake._box_call(req, "t2", {"tool": "WebFetch", "input": {"url": "https://example.org"}}))
    assert refused[1].is_error and box.log.refused == ["WebFetch"] and box.calls == []
