"""#1329: a step does not end while a command it started (moved by the shell limit, or running tests) still runs."""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from claude_agent_sdk import (
    AssistantMessage,
    ResultMessage,
    TaskNotificationMessage,
    TaskStartedMessage,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)
from runner_helpers import Collector, agent_request
from test_runner_sdk import result_msg

from mifal import profile
from mifal.runtime import agent_sdk
from mifal.runtime.agent_sdk import SdkAgentRunner
from mifal.runtime.brief import COMPLETE_TESTS_RULE, UNFINISHED_TESTS_BRIEF
from mifal.runtime.ports import UNFINISHED_TESTS_SUMMARY


class Client:
    """`first` ends with the first result (what `receive_response` yields); `rest` is what `receive_messages` yields."""

    first: list[Any] = []
    rest: list[Any] = []
    never_ends = False
    instances: list["Client"] = []

    def __init__(self, options: Any) -> None:
        self.events: list[str] = []
        self._abort = asyncio.Event()
        Client.instances.append(self)

    async def connect(self) -> None:
        self.events.append("connect")

    async def query(self, prompt: Any) -> None:
        self.events.append("query")

    async def receive_response(self) -> AsyncIterator[Any]:
        for m in self.first:
            yield m

    async def receive_messages(self) -> AsyncIterator[Any]:
        self.events.append("receive_messages")
        for m in self.rest:
            yield m
        if self.never_ends:
            await self._abort.wait()
            yield result_msg(subtype="error_during_execution", is_error=True, total_cost_usd=0.07, result=None)

    async def interrupt(self) -> None:
        self.events.append("interrupt")
        self._abort.set()

    async def disconnect(self) -> None:
        self.events.append("disconnect")


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> type[Client]:
    Client.first, Client.rest, Client.never_ends, Client.instances = [], [], False, []
    monkeypatch.setattr(agent_sdk, "ClaudeSDKClient", Client)
    return Client


def call(tool_id: str, name: str, command: str) -> AssistantMessage:
    return AssistantMessage(content=[ToolUseBlock(id=tool_id, name=name, input={"command": command})], model="m")


def started(task_id: str, tool_id: str, description: str) -> TaskStartedMessage:
    return TaskStartedMessage(
        subtype="task_started", data={}, task_id=task_id, description=description, uuid="u", session_id="s",
        tool_use_id=tool_id,
    )


def finished(task_id: str, tool_id: str) -> TaskNotificationMessage:
    return TaskNotificationMessage(
        subtype="task_notification", data={}, task_id=task_id, status="completed", output_file="o", summary="done",
        uuid="u", session_id="s", tool_use_id=tool_id,
    )


def moved(tool_id: str) -> UserMessage:
    text = "Command did not complete within its 120s timeout and was moved to the background"
    return UserMessage(content=[ToolResultBlock(tool_use_id=tool_id, content=text)])


def say(text: str) -> AssistantMessage:
    return AssistantMessage(content=[TextBlock(text=text)], model="m")


def run(tmp_path: Path, **kw: Any):
    c = Collector()
    return asyncio.run(SdkAgentRunner().run(agent_request(tmp_path, **kw), c)), c


def test_test_roles_get_the_longer_limit_and_never_above_the_maximum() -> None:
    assert profile.role_bash_default(120_000, 3_600_000, "coder") == profile.TEST_ROLE_BASH_MS >= 600_000
    assert profile.role_bash_default(120_000, 3_600_000, "repairer") == profile.TEST_ROLE_BASH_MS
    assert profile.role_bash_default(900_000, 3_600_000, "coder") == 900_000
    assert profile.role_bash_default(120_000, 3_600_000, "reviewer") == 120_000
    assert profile.role_bash_default(120_000, 3_600_000, None) == 120_000
    assert profile.role_bash_default(120_000, 300_000, "coder") == 300_000


def test_a_moved_test_command_holds_the_step_until_the_second_result(tmp_path: Path, client: type[Client]) -> None:
    client.first = [
        call("t1", "Bash", "uv run pytest tests/test_x.py"), started("k1", "t1", "pytest"), moved("t1"),
        say("Waiting on the test run."), result_msg(result="Waiting on the test run.", total_cost_usd=0.4, num_turns=2),
    ]
    client.rest = [finished("k1", "t1"), say("tests passed"), result_msg(result="tests passed", total_cost_usd=0.3, num_turns=1)]
    res, c = run(tmp_path)
    assert res.status == "ok" and res.text == "tests passed"
    assert res.cost_usd == pytest.approx(0.7) and res.num_turns == 3 and res.unfinished_tests == []
    assert client.instances[0].events[-1] == "disconnect"


def test_no_command_running_ends_at_the_first_result(tmp_path: Path, client: type[Client]) -> None:
    client.first = [call("t1", "Bash", "ls"), result_msg(total_cost_usd=0.4)]
    res, _ = run(tmp_path)
    assert res.status == "ok" and res.cost_usd == pytest.approx(0.4)
    assert "receive_messages" not in client.instances[0].events


def test_a_monitor_or_a_dev_server_does_not_hold_the_step(tmp_path: Path, client: type[Client]) -> None:
    client.first = [
        call("t1", "Monitor", "tail -f log"), started("k1", "t1", "watch the log"),
        call("t2", "Bash", "npm run dev"), started("k2", "t2", "dev server"),
        result_msg(),
    ]
    res, _ = run(tmp_path)
    assert res.status == "ok" and res.unfinished_tests == []
    assert "receive_messages" not in client.instances[0].events


def test_a_test_command_the_agent_backgrounded_itself_holds_the_step(tmp_path: Path, client: type[Client]) -> None:
    client.first = [call("t1", "Bash", "npx vitest run"), started("k1", "t1", "vitest"), result_msg()]
    client.rest = [finished("k1", "t1"), result_msg(total_cost_usd=0.1)]
    res, _ = run(tmp_path)
    assert "receive_messages" in client.instances[0].events and res.cost_usd == pytest.approx(0.52)


def test_an_error_result_ends_the_step_while_a_test_command_still_runs(tmp_path: Path, client: type[Client]) -> None:
    client.first = [call("t1", "Bash", "pytest"), started("k1", "t1", "pytest"), moved("t1"), result_msg()]
    client.rest = [result_msg(subtype="error_during_execution", is_error=True, total_cost_usd=0.1, result=None)]
    res, _ = run(tmp_path)
    assert res.status != "ok" and res.unfinished_tests == ["pytest"]
    assert client.instances[0].events[-1] == "disconnect"


def test_a_command_that_never_ends_stops_at_the_time_limit(tmp_path: Path, client: type[Client]) -> None:
    client.never_ends = True
    client.first = [call("t1", "Bash", "pytest"), started("k1", "t1", "pytest"), moved("t1"), result_msg()]
    res, c = run(tmp_path, timeout_s=0.3)  # type: ignore[arg-type]
    assert (res.status, res.limit) == ("limit", "agent_timeout")
    assert UNFINISHED_TESTS_SUMMARY in res.error and res.unfinished_tests == ["pytest"]
    assert any(e.text == agent_sdk.UNFINISHED_TESTS_TEXT and e.data == {"unfinished_tests": ["pytest"]} for e in c.entries)
    assert client.instances[0].events[-1] == "disconnect"


def test_the_coder_rule_and_the_next_brief_say_what_to_do() -> None:
    assert "wait for its completion notice" in COMPLETE_TESTS_RULE
    assert UNFINISHED_TESTS_SUMMARY.split()[0] in UNFINISHED_TESTS_BRIEF
