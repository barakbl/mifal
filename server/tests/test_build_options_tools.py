"""#924: build_options passes the role's built-in tools as `tools=` so the model is not sent all ~25 definitions."""
from __future__ import annotations

from pathlib import Path

import pytest
from runner_helpers import agent_request

from mifal.runtime.agent_sdk import build_options
from mifal.runtime.roles import BACKGROUND_TOOLS, brain_search_tool, builtin_tools, tools_for


def test_patterns_map_to_base_names_and_mcp_is_dropped() -> None:
    assert builtin_tools(["Read", "Bash(git log:*)", "Bash(wget:*)", "mcp__x__y", "Grep", "Bash"]) == ["Read", "Bash", "Grep"]
    assert builtin_tools([]) == []


def test_empty_tools_gives_no_builtins(tmp_path: Path) -> None:
    assert build_options(agent_request(tmp_path, tools=[])).tools == []


@pytest.mark.parametrize("role", ["planner", "reviewer", "coder", "researcher", "explorer", "repairer", "checker"])
def test_every_granted_tool_is_in_tools(tmp_path: Path, role: str) -> None:
    granted = tools_for(role, None, brain=True)  # type: ignore[arg-type]
    o = build_options(agent_request(tmp_path, role=role, tools=granted))
    assert o.allowed_tools == granted and o.hooks and o.hooks["PreToolUse"]
    assert isinstance(o.tools, list)
    for t in granted:
        if not t.startswith("mcp__"):
            assert t.split("(")[0] in o.tools


def test_reviewer_is_small(tmp_path: Path) -> None:
    o = build_options(agent_request(tmp_path, role="reviewer", tools=tools_for("reviewer", None, brain=True)))
    assert len(o.tools) <= 6 and {"Read", "Grep", "Glob"} <= set(o.tools)
    assert brain_search_tool() in o.allowed_tools


def test_coder_keeps_background_tools(tmp_path: Path) -> None:
    o = build_options(agent_request(tmp_path, role="coder", tools=tools_for("coder", None)))
    assert set(BACKGROUND_TOOLS) <= set(o.tools) and {"Edit", "Write", "Bash"} <= set(o.tools)


def test_planner_keeps_write_and_edit(tmp_path: Path) -> None:
    o = build_options(agent_request(tmp_path, role="planner", tools=tools_for("planner", None)))
    assert {"Write", "Edit"} <= set(o.tools)


def test_web_tools_are_kept_when_granted(tmp_path: Path) -> None:
    o = build_options(agent_request(tmp_path, role="researcher", tools=["Read", "WebFetch", "WebSearch"]))
    assert o.tools == ["Read", "WebFetch", "WebSearch"]
