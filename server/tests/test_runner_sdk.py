from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from claude_agent_sdk import (
    AssistantMessage,
    CLIConnectionError,
    CLINotFoundError,
    ProcessError,
    ResultMessage,
    SystemMessage,
    TextBlock,
    ThinkingBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)
from engine_stubs import wait_for
from runner_helpers import Collector, agent_request

from mifal.runtime import agent_sdk
from mifal.runtime.agent_sdk import (
    SdkAgentRunner,
    TraceMapper,
    bash_denial,
    build_options,
    flatten_tool_content,
    make_pre_tool_use_hook,
    path_denial,
    result_from_message,
    tokens_from_usage,
    tool_denial,
)
from mifal.runtime.ports import AgentRunner
from mifal.runtime.roles import DENIED_TOOLS, VERDICT_SCHEMA


def result_msg(**kw: Any) -> ResultMessage:
    base: dict[str, Any] = dict(
        subtype="success", duration_ms=1234, duration_api_ms=1000, is_error=False, num_turns=3, session_id="s1",
        stop_reason="end_turn", total_cost_usd=0.42, result="final text",
        usage={"input_tokens": 10, "output_tokens": 20, "cache_read_input_tokens": 30,
               "cache_creation_input_tokens": 40},
        terminal_reason="completed",
    )
    base.update(kw)
    return ResultMessage(**base)


# ---- hook decisions ----


def test_path_denial(tmp_path: Path) -> None:
    cwd = tmp_path / "wt"
    (cwd / "src").mkdir(parents=True)
    (cwd / ".mifal" / "x").mkdir(parents=True)
    ok = [("Read", {"file_path": "src/a.py"}), ("Edit", {"file_path": str(cwd / "src" / "a.py")}),
          ("Grep", {"pattern": "x"}), ("Grep", {"pattern": "x", "path": "src"}), ("Glob", {"pattern": "src/**/*.py"}),
          ("Write", {"file_path": "new/dir/f.txt"}), ("NotebookEdit", {"notebook_path": "n.ipynb"})]
    for tool, inp in ok:
        assert path_denial(tool, inp, cwd) is None, (tool, inp)
    bad = [("Read", {"file_path": "/etc/passwd"}), ("Read", {"file_path": "../secret"}),
           ("Edit", {"file_path": "src/../../x"}), ("Glob", {"pattern": "*", "path": "/"}),
           ("Glob", {"pattern": "/etc/*"}), ("Glob", {"pattern": "../*"}), ("Read", {"file_path": "~/.ssh/id_rsa"}),
           ("Write", {"file_path": ".mifal/config.yaml"}), ("Read", {"file_path": str(cwd / ".mifal" / "x")}),
           ("Grep", {"pattern": "x", "path": ".mifal"}), ("NotebookEdit", {"notebook_path": "/tmp/n.ipynb"})]
    for tool, inp in bad:
        reason = path_denial(tool, inp, cwd)
        assert reason and ("outside" in reason or ".mifal" in reason), (tool, inp)


def test_symlink_escape_denied(tmp_path: Path) -> None:
    cwd = tmp_path / "wt"
    cwd.mkdir()
    (tmp_path / "outside").mkdir()
    os.symlink(tmp_path / "outside", cwd / "link")
    assert path_denial("Read", {"file_path": "link/f"}, cwd)


def test_worktree_under_dot_mifal_is_allowed(tmp_path: Path) -> None:
    cwd = tmp_path / "proj" / ".mifal" / "runtime" / "7" / "worktree"
    cwd.mkdir(parents=True)
    assert path_denial("Read", {"file_path": "a.py"}, cwd) is None
    assert path_denial("Read", {"file_path": ".mifal/x"}, cwd)


@pytest.mark.parametrize("cmd", [
    "git push origin main", "git -C . push", "ls && git push --force", "gh pr create", "echo x | gh api user",
    "cd .mifal", "cd ../.mifal/runtime", "echo hi > .mifal/x", "echo hi >> ./.mifal/config.yaml",
    "cat a | tee .mifal/out",
])
def test_bash_denied(cmd: str) -> None:
    assert bash_denial(cmd)


@pytest.mark.parametrize("cmd", [
    "git status", "git log --oneline | head", "npm test", "echo high ", "ls github/", "pytest -q tests",
    "cat .mifal/context/repo.md", "highlight x",
])
def test_bash_allowed(cmd: str) -> None:
    assert bash_denial(cmd) is None


def test_tool_denial_dispatch(tmp_path: Path) -> None:
    assert tool_denial("Bash", {"command": "git push"}, tmp_path)
    assert tool_denial("Read", {"file_path": "/etc/hosts"}, tmp_path)
    assert tool_denial("WebFetch", {"url": "x"}, tmp_path) is None


def test_hook_output_format(tmp_path: Path) -> None:
    hook = make_pre_tool_use_hook(tmp_path)
    deny = asyncio.run(hook({"tool_name": "Read", "tool_input": {"file_path": "/etc/passwd"}}, "t1", {"signal": None}))
    out = deny["hookSpecificOutput"]
    assert out["hookEventName"] == "PreToolUse" and out["permissionDecision"] == "deny"
    assert "outside" in out["permissionDecisionReason"]
    allow = asyncio.run(hook({"tool_name": "Read", "tool_input": {"file_path": "a"}}, "t2", {"signal": None}))
    assert allow == {}


# ---- options ----


def test_build_options(tmp_path: Path) -> None:
    req = agent_request(tmp_path, tools=["Read", "Grep"], output_schema=VERDICT_SCHEMA, env={"A": "b"})
    o = build_options(req)
    assert o.system_prompt == {"type": "preset", "preset": "claude_code", "append": "sys"} and o.cwd == str(req.cwd) and o.model == "m"
    assert o.allowed_tools == ["Read", "Grep"] and o.tools == ["Read", "Grep"] and o.disallowed_tools == DENIED_TOOLS
    assert o.permission_mode == "dontAsk" and o.max_turns == 5 and o.max_budget_usd == 1.0
    assert o.setting_sources == ["project"] and o.env == {
        "A": "b", "MIFAL_AGENT": "1", "ENABLE_CLAUDEAI_MCP_SERVERS": "false"}
    assert o.output_format == {"type": "json_schema", "schema": VERDICT_SCHEMA}
    assert o.hooks and o.hooks["PreToolUse"][0].hooks
    assert build_options(agent_request(tmp_path)).output_format is None


# ---- message mapping ----


def test_trace_mapping() -> None:
    m = TraceMapper()
    p = m.prompt_entry("SYS", "PROMPT", "m", ["Read"])
    assert (p.kind, p.text, p.data) == ("prompt", "PROMPT", {"system_prompt": "SYS", "model": "m", "tools": ["Read"]})
    assert m.map(SystemMessage(subtype="init", data={"tools": []})) == []
    [sysm] = m.map(SystemMessage(subtype="compact", data={"n": 1}))
    assert sysm.kind == "system" and sysm.text == "compact" and sysm.data == {"n": 1}
    es = m.map(AssistantMessage(content=[
        ThinkingBlock(thinking="hmm", signature="sig"), TextBlock(text="hello"),
        ToolUseBlock(id="tu1", name="Bash", input={"command": "ls"})], model="m"))
    assert [e.kind for e in es] == ["thinking", "text", "tool_use"]
    assert es[2].tool == "Bash" and es[2].tool_use_id == "tu1" and es[2].input == {"command": "ls"}
    [r] = m.map(UserMessage(content=[ToolResultBlock(tool_use_id="tu1", content="a\nb", is_error=False)]))
    assert (r.kind, r.tool, r.text, r.is_error) == ("tool_result", "Bash", "a\nb", False)
    [r2] = m.map(UserMessage(content=[ToolResultBlock(tool_use_id="zz", content=[{"type": "text", "text": "x"}],
                                                      is_error=True)]))
    assert r2.tool is None and r2.text == "x" and r2.is_error is True
    assert m.map(UserMessage(content="plain user text")) == []
    [res] = m.map(result_msg())
    assert res.kind == "result" and res.data["cost_usd"] == 0.42 and res.data["num_turns"] == 3
    assert res.data["usage"] == {"input": 10, "output": 20, "cache_read": 30, "cache_write": 40}
    assert res.data["stop_reason"] == "end_turn" and res.data["terminal_reason"] == "completed"


def test_assistant_error_becomes_error_entry() -> None:
    [e] = TraceMapper().map(AssistantMessage(content=[], model="m", error="rate_limit"))
    assert e.kind == "error" and "rate_limit" in (e.text or "")


def test_flatten_and_tokens() -> None:
    assert flatten_tool_content(None) == "" and flatten_tool_content("s") == "s"
    assert flatten_tool_content([{"type": "text", "text": "a"}, {"type": "image"}]) == "a\n[image]"
    t = tokens_from_usage(None)
    assert (t.input, t.output, t.cache_read, t.cache_write) == (0, 0, 0, 0)


def test_result_mapping() -> None:
    ok = result_from_message(result_msg(structured_output={"verdict": "approve"}), "x", "m")
    assert (ok.status, ok.text, ok.structured, ok.cost_usd, ok.num_turns, ok.session_id) == (
        "ok", "final text", {"verdict": "approve"}, 0.42, 3, "s1")
    assert ok.tokens.cache_write == 40 and ok.model == "m" and ok.duration_ms == 1234
    assert result_from_message(result_msg(result=None), "last text", None).text == "last text"
    turns = result_from_message(result_msg(subtype="error_max_turns", is_error=True), "", None)
    assert (turns.status, turns.limit) == ("limit", "agent_turns") and turns.cost_usd == 0.42
    budget = result_from_message(result_msg(subtype="error_max_budget_usd", is_error=True), "", None)
    assert (budget.status, budget.limit) == ("limit", "run_cost")
    err = result_from_message(result_msg(subtype="error_during_execution", is_error=True, result=None,
                                         errors=["boom", "bang"]), "", None)
    assert err.status == "error" and "boom; bang" in err.error
    auth = result_from_message(result_msg(is_error=True, result="Invalid API key · Please run /login"), "", None)
    assert auth.status == "error" and "claude login" in auth.error
    so = result_from_message(result_msg(subtype="error_max_structured_output_retries", is_error=True), "", None)
    assert "structured output" in so.error


# ---- runner with a fake client ----


class FakeClient:
    messages: list[Any] = []
    hang = False
    instances: list["FakeClient"] = []

    def __init__(self, options: Any) -> None:
        self.options = options
        self.events: list[str] = []
        self._abort = asyncio.Event()
        FakeClient.instances.append(self)

    async def connect(self) -> None:
        self.events.append("connect")

    async def query(self, prompt: str) -> None:
        self.events.append(f"query:{prompt}")

    async def receive_response(self) -> AsyncIterator[Any]:
        for m in self.messages:
            yield m
            if isinstance(m, ResultMessage):
                return
        if self.hang:
            await self._abort.wait()
            yield result_msg(subtype="error_during_execution", is_error=True, terminal_reason="aborted_streaming",
                             total_cost_usd=0.07, result=None)

    async def interrupt(self) -> None:
        self.events.append("interrupt")
        self._abort.set()

    async def disconnect(self) -> None:
        self.events.append("disconnect")


@pytest.fixture
def fake_client(monkeypatch: pytest.MonkeyPatch) -> type[FakeClient]:
    FakeClient.messages, FakeClient.hang, FakeClient.instances = [], False, []
    monkeypatch.setattr(agent_sdk, "ClaudeSDKClient", FakeClient)
    return FakeClient


def run_sdk(req, collector: Collector | None = None):
    c = collector or Collector()
    return asyncio.run(SdkAgentRunner().run(req, c)), c


def test_protocol() -> None:
    assert isinstance(SdkAgentRunner(), AgentRunner)


def test_runner_happy_path(tmp_path: Path, fake_client: type[FakeClient]) -> None:
    fake_client.messages = [
        SystemMessage(subtype="init", data={}),
        AssistantMessage(content=[TextBlock(text="thinking aloud"), ToolUseBlock(id="1", name="Read", input={})],
                         model="claude-x"),
        UserMessage(content=[ToolResultBlock(tool_use_id="1", content="data")]),
        AssistantMessage(content=[TextBlock(text="all done")], model="claude-x"),
        result_msg(result=None, structured_output={"verdict": "approve", "summary": "ok"}),
    ]
    res, c = run_sdk(agent_request(tmp_path, output_schema=VERDICT_SCHEMA))
    assert res.status == "ok" and res.text == "all done" and res.structured == {"verdict": "approve", "summary": "ok"}
    assert res.model == "claude-x"
    assert c.kinds() == ["prompt", "text", "tool_use", "tool_result", "text", "result"]
    assert fake_client.instances[0].events == ["connect", "query:# Issue #7: Add thing\n\nbody", "disconnect"]


def test_runner_turn_limit(tmp_path: Path, fake_client: type[FakeClient]) -> None:
    fake_client.messages = [result_msg(subtype="error_max_turns", is_error=True)]
    res, c = run_sdk(agent_request(tmp_path))
    assert (res.status, res.limit) == ("limit", "agent_turns") and c.kinds()[-1] == "limit"


def test_runner_timeout_interrupts_and_keeps_cost(tmp_path: Path, fake_client: type[FakeClient]) -> None:
    fake_client.hang = True
    fake_client.messages = [AssistantMessage(content=[TextBlock(text="partial")], model="m")]
    res, c = run_sdk(agent_request(tmp_path, timeout_s=0.3))  # type: ignore[arg-type]
    assert (res.status, res.limit) == ("limit", "agent_timeout") and res.cost_usd == 0.07
    assert res.text == "partial" and "timed out" in res.error
    ev = fake_client.instances[0].events
    assert "interrupt" in ev and ev[-1] == "disconnect"
    assert "limit" in c.kinds()


def test_runner_cancellation_interrupts_and_reraises(tmp_path: Path, fake_client: type[FakeClient]) -> None:
    fake_client.hang = True

    async def main() -> list[str]:
        task = asyncio.create_task(SdkAgentRunner().run(agent_request(tmp_path), Collector()))
        await wait_for(lambda: fake_client.instances and any(e.startswith("query:") for e in fake_client.instances[0].events))
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return fake_client.instances[0].events

    ev = asyncio.run(main())
    assert "interrupt" in ev and ev[-1] == "disconnect"


def test_runner_never_raises_on_sdk_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Boom(FakeClient):
        async def connect(self) -> None:
            raise CLINotFoundError("Claude Code not found")

    monkeypatch.setattr(agent_sdk, "ClaudeSDKClient", Boom)
    res, c = run_sdk(agent_request(tmp_path))
    assert res.status == "error" and "claude login" in res.error and "not found" in res.error
    assert c.kinds()[-1] == "error"

    class Weird(FakeClient):
        async def query(self, prompt: str) -> None:
            raise RuntimeError("pipe broke")

    monkeypatch.setattr(agent_sdk, "ClaudeSDKClient", Weird)
    res, _ = run_sdk(agent_request(tmp_path))
    assert res.status == "error" and "pipe broke" in res.error


@pytest.mark.parametrize("code, signal", [
    (143, 15), (-15, 15), (137, 9), (-9, 9), (130, 2), (-2, 2), (129, 1),  # a signal ended the CLI
    (1, None), (0, None), (-1, None), (2, None), (255, None), (None, None),  # a plain failure; -1 is the SDK's "unknown"
])
def test_a_process_that_a_signal_ended_says_which(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code, signal) -> None:
    """#1490: the exit code of the CLI decides whether the step was stopped from outside."""
    class Dies(FakeClient):
        async def receive_response(self) -> AsyncIterator[Any]:
            yield SystemMessage(subtype="init", data={"session_id": "sess-1"})
            raise ProcessError("Command failed", exit_code=code)

    monkeypatch.setattr(agent_sdk, "ClaudeSDKClient", Dies)
    res, _ = run_sdk(agent_request(tmp_path))
    assert res.status == "error" and res.killed_by == signal
    assert res.session_id == "sess-1"  # the session to continue after a stop from outside


def test_the_exit_code_in_the_text_of_a_connection_error_counts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Dies(FakeClient):
        async def query(self, prompt: str) -> None:
            raise CLIConnectionError("Cannot write to terminated process (exit code: 143)")

    monkeypatch.setattr(agent_sdk, "ClaudeSDKClient", Dies)
    res, _ = run_sdk(agent_request(tmp_path))
    assert res.status == "error" and res.killed_by == 15


def test_an_error_that_is_no_signal_has_no_killed_by(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Weird(FakeClient):
        async def query(self, prompt: str) -> None:
            raise RuntimeError("pipe broke (exit code: 1)")

    monkeypatch.setattr(agent_sdk, "ClaudeSDKClient", Weird)
    res, _ = run_sdk(agent_request(tmp_path))
    assert res.status == "error" and res.killed_by is None


@pytest.mark.parametrize("code, signal", [(143, 15), (-15, 15), (1, None), (None, None)])
def test_an_error_result_and_then_a_signal_is_a_stop_from_outside(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code, signal) -> None:
    """The CLI sent `error_during_execution` and then ended: the exit code is read for a short while (#1490)."""
    from types import SimpleNamespace

    async def wait() -> int | None:
        return code

    class Ends(FakeClient):
        def __init__(self, options: Any) -> None:
            super().__init__(options)
            self._transport = SimpleNamespace(_process=SimpleNamespace(wait=wait, returncode=code))

    Ends.messages = [
        SystemMessage(subtype="init", data={"session_id": "sess-2"}),
        result_msg(subtype="error_during_execution", is_error=True, result=None),
    ]
    monkeypatch.setattr(agent_sdk, "ClaudeSDKClient", Ends)
    res, _ = run_sdk(agent_request(tmp_path))
    assert res.status == "error" and res.killed_by == signal


def test_a_time_limit_is_not_a_stop_from_outside(tmp_path: Path, fake_client: type[FakeClient]) -> None:
    fake_client.hang = True
    res, _ = run_sdk(agent_request(tmp_path, timeout_s=1))
    assert res.status == "limit" and res.limit == "agent_timeout" and res.killed_by is None


def test_runner_no_result_message(tmp_path: Path, fake_client: type[FakeClient]) -> None:
    fake_client.messages = [AssistantMessage(content=[TextBlock(text="hi")], model="m")]
    res, _ = run_sdk(agent_request(tmp_path))
    assert res.status == "error" and "without a result" in res.error and res.text == "hi"


@pytest.mark.skipif(os.environ.get("MIFAL_LIVE_SDK") != "1", reason="live Claude call; set MIFAL_LIVE_SDK=1")
def test_live_sdk_smoke(tmp_path: Path) -> None:
    req = agent_request(tmp_path, role="planner", model="claude-sonnet-5-5", prompt="Reply with the word OK.",
                        tools=["Read"], max_turns=3, max_budget_usd=0.5)
    res, c = run_sdk(req)
    assert res.status == "ok", res.error
    assert c.kinds()[0] == "prompt" and c.kinds()[-1] == "result"


def test_mifal_prod_is_private_to_the_operator(tmp_path: Path) -> None:
    """.mifal/prod/ (docs/prod.md): no file tool and no shell command may touch it, not even through read_dirs."""
    cwd = tmp_path / "repo" / ".mifal" / "runtime" / "7" / "worktree"
    prod = tmp_path / "repo" / ".mifal" / "prod"
    cwd.mkdir(parents=True)
    prod.mkdir(parents=True)
    (prod / "deploy.sh").write_text("secret")
    (tmp_path / "repo" / ".mifal" / "context").mkdir()
    target = str(prod / "deploy.sh")
    for tool, key in (("Read", "file_path"), ("Write", "file_path"), ("Edit", "file_path"), ("Glob", "path"),
                      ("Grep", "path")):
        for value in (target, str(prod), "../../../prod/deploy.sh", str(prod / ".." / "prod" / "prod.yaml")):
            reason = tool_denial(tool, {key: value, "pattern": "x"}, cwd, read_dirs=[tmp_path / "repo" / ".mifal"])
            assert reason is not None and "private to the operator" in reason, (tool, value)
    assert tool_denial("Glob", {"pattern": f"{prod}/*"}, cwd, read_dirs=[tmp_path / "repo"]) is not None
    # the read_dir itself stays readable elsewhere
    assert tool_denial("Read", {"file_path": str(tmp_path / "repo" / ".mifal" / "context")}, cwd,
                       read_dirs=[tmp_path / "repo" / ".mifal" / "context"]) is None
    for cmd in ("cat .mifal/prod/prod.yaml", f"cat {prod}/deploy.sh", "cat .mifal//prod/x",
                "cat '.mifal'/'prod'/x", "grep -r token .MIFAL/PROD"):
        got = tool_denial("Bash", {"command": cmd}, cwd)
        assert got is not None and ("private to the operator" in got or "leaves your worktree" in got), cmd


def test_mifal_sandbox_is_private_to_the_operator(tmp_path: Path) -> None:
    """.mifal/sandbox/ (docs/sandbox.md) is closed to the agents like .mifal/prod/."""
    cwd = tmp_path / "repo" / ".mifal" / "runtime" / "7" / "worktree"
    box = tmp_path / "repo" / ".mifal" / "sandbox" / "local"
    cwd.mkdir(parents=True)
    box.mkdir(parents=True)
    (box / "sandbox.yaml").write_text("kind: local")
    for tool, key in (("Read", "file_path"), ("Write", "file_path"), ("Edit", "file_path"), ("Glob", "path"),
                      ("Grep", "path")):
        for value in (str(box / "sandbox.yaml"), str(box), "../../../sandbox/local/sandbox.sh"):
            reason = tool_denial(tool, {key: value, "pattern": "x"}, cwd, read_dirs=[tmp_path / "repo" / ".mifal"])
            assert reason is not None and "private to the operator" in reason, (tool, value)
    assert tool_denial("Glob", {"pattern": f"{box}/*"}, cwd, read_dirs=[tmp_path / "repo"]) is not None
    for cmd in ("cat .mifal/sandbox/local/sandbox.yaml", f"cat {box}/sandbox.sh", "cat .mifal//sandbox/x",
                "cat '.mifal'/'sandbox'/x", "grep -r token .MIFAL/SANDBOX", "cat .mifal/sand*/local/sandbox.sh",
                "cat .mifal/s?ndbox/x"):
        got = tool_denial("Bash", {"command": cmd}, cwd)
        assert got is not None and "private to the operator" in got, cmd
    assert tool_denial("Bash", {"command": f"cd {cwd} && ls src"}, cwd) is None


def test_mifal_prod_not_reachable_from_the_worktree_by_shell(tmp_path: Path) -> None:
    """Relative climbs, `cd ..` chains, $PWD forms and globs reach `.mifal/prod/` without naming it."""
    cwd = tmp_path / "repo" / ".mifal" / "runtime" / "7" / "worktree"
    cwd.mkdir(parents=True)
    for cmd in ("cat ../../../prod/deploy.sh", "ls ../../..", "cat .mifal/pro?/x", "cat .mifal/p*/deploy.sh",
                "cat $PWD/../../../prod/x", "cd .. && cd .. && cat prod/x", "cat ${PWD}/../../../prod/x"):
        got = tool_denial("Bash", {"command": cmd}, cwd)
        assert got is not None and ("private to the operator" in got or "leaves your worktree" in got or "cannot be resolved" in got), cmd
    assert tool_denial("Bash", {"command": f"cd {cwd} && ls src"}, cwd) is None
    assert tool_denial("Bash", {"command": "cat ../notes.txt"}, cwd) is not None  # one level up leaves the worktree (#717)
    assert tool_denial("Bash", {"command": "mkdir -p a/b && cat a/../notes.txt"}, cwd) is None  # resolves inside it


def test_images_go_into_a_streaming_user_message_and_none_means_plain_text(tmp_path: Path) -> None:
    import base64

    from mifal.runtime.agent_sdk import _prompt_input

    req = agent_request(tmp_path)
    assert _prompt_input(req) == req.prompt  # no images: the prompt as text
    png = tmp_path / "a.png"
    png.write_bytes(b"\x89PNG-bytes")
    req.images = [png, tmp_path / "missing.png"]  # one cannot be read: it is left out

    async def first() -> dict[str, Any]:
        return await anext(_prompt_input(req))

    message = asyncio.run(first())
    content = message["message"]["content"]
    assert message["type"] == "user" and content[0] == {"type": "text", "text": req.prompt}
    assert content[1]["source"] == {"type": "base64", "media_type": "image/png", "data": base64.b64encode(b"\x89PNG-bytes").decode()}
    assert len(content) == 2
    req.images = [tmp_path / "missing.png"]
    assert _prompt_input(req) == req.prompt


def test_a_webp_picture_goes_out_as_image_webp_and_a_png_as_image_png(tmp_path: Path) -> None:
    """#1303: the pictures of `docs/design` are WebP; the API rejects them when they are sent as image/png."""
    from mifal.runtime.agent_sdk import _prompt_input

    req = agent_request(tmp_path)
    (tmp_path / "a.webp").write_bytes(b"RIFF....WEBP")
    (tmp_path / "b.png").write_bytes(b"\x89PNG")
    req.images = [tmp_path / "a.webp", tmp_path / "b.png"]

    async def first() -> dict[str, Any]:
        return await anext(_prompt_input(req))

    content = asyncio.run(first())["message"]["content"]
    assert [c["source"]["media_type"] for c in content[1:]] == ["image/webp", "image/png"]


def test_a_shared_part_is_its_own_cached_block_and_the_role_part_follows(tmp_path: Path) -> None:
    """#739: reviewers of a round share the first `prompt_shared` characters; they go in a block with a cache breakpoint."""
    from mifal.runtime.agent_sdk import _prompt_input

    shared = "# Issue #7\n\n## The change\n\ndiff\n\n"
    a = agent_request(tmp_path, prompt=shared + "## Your role\n\nCode.", prompt_shared=len(shared))
    b = agent_request(tmp_path, prompt=shared + "## Your role\n\nSecurity.", prompt_shared=len(shared))

    async def first(req: Any) -> dict[str, Any]:
        return await anext(_prompt_input(req))

    ca, cb = (asyncio.run(first(r))["message"]["content"] for r in (a, b))
    assert ca[0] == cb[0] == {"type": "text", "text": shared, "cache_control": {"type": "ephemeral", "ttl": "1h"}}
    assert ca[1] == {"type": "text", "text": "## Your role\n\nCode."} and cb[1]["text"] == "## Your role\n\nSecurity."
    assert "".join(c["text"] for c in ca) == a.prompt  # nothing is lost or repeated
    plain = agent_request(tmp_path)
    assert _prompt_input(plain) == plain.prompt  # no shared part: still plain text
    whole = agent_request(tmp_path, prompt_shared=len(plain.prompt))
    assert _prompt_input(whole) == whole.prompt  # nothing after the shared part: no split


def test_path_denial_lets_a_step_read_only_its_runs_shots_folder(tmp_path: Path) -> None:
    cwd = tmp_path / "wt"
    cwd.mkdir()
    runs = tmp_path / "runs"
    shots = runs / "6" / "spec-shots"
    (shots / "a--b").mkdir(parents=True)
    (runs / "7" / "spec-shots").mkdir(parents=True)
    (shots / "a--b" / "desktop-light.png").write_bytes(b"x")
    (runs / "6" / "run.json").write_text("{}")
    (tmp_path / "outside").mkdir()
    os.symlink(tmp_path / "outside", shots / "link")
    dirs = [shots]
    png = str(shots / "a--b" / "desktop-light.png")
    assert path_denial("Read", {"file_path": png}, cwd, dirs) is None
    assert path_denial("Glob", {"pattern": "*/*.png", "path": str(shots)}, cwd, dirs) is None
    for tool, inp in [
        ("Read", {"file_path": str(runs / "6" / "run.json")}),
        ("Read", {"file_path": str(runs / "7" / "spec-shots" / "x.png")}),
        ("Read", {"file_path": str(shots / ".." / "run.json")}),
        ("Read", {"file_path": str(shots / "link" / "f")}),
        ("Read", {"file_path": str(cwd / ".mifal" / "prod" / "x")}),
        ("Read", {"file_path": str(cwd / ".mifal" / "sandbox" / "x")}),
        ("Write", {"file_path": str(shots / "a--b" / "new.png")}),
        ("Edit", {"file_path": png}),
    ]:
        assert path_denial(tool, inp, cwd, dirs), (tool, inp)


def test_schema_enforcement_failed_is_an_answer_without_a_structured_part():
    from mifal.runtime.ports import SCHEMA_FAILED_MESSAGE

    r = result_from_message(result_msg(stop_reason="schema_enforcement_failed"), "", None)
    assert (r.status, r.structured, r.schema_failed, r.error) == ("ok", None, True, SCHEMA_FAILED_MESSAGE)
    assert "schema_enforcement_failed" in r.error


def test_every_request_sends_an_effort():
    from mifal.runtime.agent_sdk import effective_effort

    assert effective_effort(None, "claude-sonnet-5-6") == "medium"
    assert effective_effort("high", "claude-sonnet-5-6") == "high"
    assert effective_effort(None, "claude-haiku-5-5") is None
