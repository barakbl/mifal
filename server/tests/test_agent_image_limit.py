"""#751: the SDK's message buffer and the rule against reading a big image."""
from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from claude_agent_sdk import AssistantMessage, ToolUseBlock
from runner_helpers import Collector, agent_request

from mifal.runtime import agent_sdk
from mifal.runtime.agent_sdk import (
    IMAGE_READ_LIMIT_BYTES,
    MAX_BUFFER_BYTES,
    SdkAgentRunner,
    build_options,
    exception_message,
    make_pre_tool_use_hook,
    tool_denial,
)

DECODE_ERROR = "Failed to decode JSON: JSON message exceeded maximum buffer size of 1048576 bytes..."


def test_every_session_type_carries_the_buffer_size(tmp_path: Path) -> None:
    assert MAX_BUFFER_BYTES >= 16 * 1024 * 1024
    for role in ("coder", "planner", "reviewer", "research", "chat", "studio"):
        req = agent_request(tmp_path, tools=["Read"], role=role) if role != "coder" else agent_request(tmp_path)
        assert build_options(req).max_buffer_size == MAX_BUFFER_BYTES


def test_options_are_only_built_in_build_options() -> None:
    src = Path(agent_sdk.__file__).resolve().parents[2]
    users = [p for p in src.rglob("*.py") if re.search(r"\bClaudeAgentOptions\(", p.read_text())]
    assert users == [Path(agent_sdk.__file__).resolve()]
    assert len(re.findall(r"\bClaudeAgentOptions\(", Path(agent_sdk.__file__).read_text())) == 1


def _file(path: Path, size: int) -> Path:
    path.write_bytes(b"x" * size)
    return path


def test_a_big_image_read_is_refused_with_the_sips_hint(tmp_path: Path) -> None:
    big = _file(tmp_path / "shot.png", 1536 * 1024)
    step = tmp_path / "steps" / "04-coder"
    reason = tool_denial("Read", {"file_path": str(big)}, tmp_path, curl_dir=step)
    assert reason and "1536 KB" in reason and "sips -Z 1200" in reason
    assert str(step / "scratch" / "shot.png") in reason  # the copy goes to scratch, not next to the original


def test_a_small_image_a_big_text_file_and_a_missing_image_are_not_refused(tmp_path: Path) -> None:
    small = _file(tmp_path / "small.png", 200 * 1024)
    text = _file(tmp_path / "log.txt", 1536 * 1024)
    assert tool_denial("Read", {"file_path": str(small)}, tmp_path) is None
    assert tool_denial("Read", {"file_path": str(text)}, tmp_path) is None
    assert tool_denial("Read", {"file_path": "nope.png"}, tmp_path) is None
    big = _file(tmp_path / "big.PNG", IMAGE_READ_LIMIT_BYTES + 1)
    assert tool_denial("Read", {"file_path": "big.PNG"}, tmp_path)  # relative path, upper-case suffix
    assert tool_denial("Grep", {"path": str(big), "pattern": "x"}, tmp_path) is None  # only Read opens the image


def test_the_scratch_copy_can_be_written_and_read_back(tmp_path: Path) -> None:
    step = tmp_path / "runs" / "1" / "steps" / "04-coder"
    cwd = tmp_path / "wt"
    cwd.mkdir()
    req = agent_request(cwd, tools=["Read", "Bash"])
    req.step_dir = step
    scratch = step / "scratch"
    scratch.mkdir(parents=True)
    hook = build_options(req).hooks["PreToolUse"][0].hooks[0]  # the real hook: scratch is in its read_dirs
    out = asyncio.run(hook({"tool_name": "Read", "tool_input": {"file_path": str(_file(scratch / "x.png", 5))}}, "t", None))
    assert out == {}
    cmd = f"mkdir -p {scratch} && sips -Z 1200 shot.png --out {scratch}/x.png"
    assert tool_denial("Bash", {"command": cmd}, cwd, curl_dir=step) is None


def test_the_hook_denies_the_replayed_735_read(tmp_path: Path) -> None:
    (tmp_path / "web" / "e2e").mkdir(parents=True)
    shot = _file(tmp_path / "web" / "e2e" / "r-repo-follow-ups-360-light.png", 1100 * 1024)
    hook = make_pre_tool_use_hook(tmp_path, curl_dir=tmp_path / "step")
    out = asyncio.run(hook({"tool_name": "Read", "tool_input": {"file_path": str(shot)}}, "t1", None))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "sips -Z 1200" in out["hookSpecificOutput"]["permissionDecisionReason"]


def test_the_decode_error_names_the_limit_the_tool_and_the_file() -> None:
    msg = exception_message(Exception(DECODE_ERROR), "Read web/e2e/shot.png")
    assert "larger than the SDK's limit (1 MB) at Read web/e2e/shot.png" in msg
    assert "larger than the SDK's limit (1 MB)" in exception_message(Exception(DECODE_ERROR))
    assert exception_message(Exception("pipe broke")) == "Agent runtime error: pipe broke"


def test_the_runner_reports_the_decode_error_with_the_last_tool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Boom:
        def __init__(self, options: Any) -> None:
            pass

        async def connect(self) -> None:
            pass

        async def query(self, prompt: Any) -> None:
            pass

        async def receive_response(self) -> AsyncIterator[Any]:
            yield AssistantMessage(
                content=[ToolUseBlock(id="1", name="Read", input={"file_path": "web/shot.png"})], model="m",
            )
            raise RuntimeError(DECODE_ERROR)

        async def disconnect(self) -> None:
            pass

    monkeypatch.setattr(agent_sdk, "ClaudeSDKClient", Boom)
    c = Collector()
    res = asyncio.run(SdkAgentRunner().run(agent_request(tmp_path), c))
    assert res.status == "error" and "(1 MB) at Read web/shot.png" in res.error
    assert c.kinds()[-1] == "error"
