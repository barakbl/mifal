"""#718: agent Bash commands run with zsh's `nonomatch`, so `grep --include=*.py` is not an error."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from test_runner_brief import make_ctx

from mifal import doctor
from mifal.config import Project
from mifal.runtime.agent_sdk import NONOMATCH_PREFIX, make_pre_tool_use_hook, with_nonomatch
from mifal.runtime.brief import SHELL_RULES, build_brief

GREP = "grep -rn x --include=*.py ."


def _call(hook: Any, tool: str, **inp: Any) -> dict[str, Any]:
    return asyncio.run(hook({"tool_name": tool, "tool_input": inp}, "t", {"signal": None}))


def test_with_nonomatch_prefixes_once_and_leaves_empty() -> None:
    assert with_nonomatch("ls") == NONOMATCH_PREFIX + "ls"
    assert with_nonomatch(NONOMATCH_PREFIX + "ls") == NONOMATCH_PREFIX + "ls"
    assert with_nonomatch("") == "" and with_nonomatch("  ") == "  "


def test_hook_prefixes_bash_and_keeps_other_fields(tmp_path: Path) -> None:
    hook = make_pre_tool_use_hook(tmp_path)
    out = _call(hook, "Bash", command="ls", description="d")["hookSpecificOutput"]
    assert out["permissionDecision"] == "allow"
    assert out["updatedInput"] == {"command": NONOMATCH_PREFIX + "ls", "description": "d"}


def test_hook_leaves_other_tools_and_denials_alone(tmp_path: Path) -> None:
    hook = make_pre_tool_use_hook(tmp_path)
    assert _call(hook, "Read", file_path=str(tmp_path / "a.py")) == {}
    assert _call(hook, "Monitor", command="ls") == {}
    denied = _call(hook, "Bash", command="git push origin main")["hookSpecificOutput"]
    assert denied["permissionDecision"] == "deny"


def test_hook_never_allows_for_a_role_without_bare_bash(tmp_path: Path) -> None:
    """A role limited to `Bash(git log:*)` keeps its allow-list: the hook must not return an `allow` for `rm x`."""
    hook = make_pre_tool_use_hook(tmp_path, nonomatch=False)
    assert _call(hook, "Bash", command="rm x") == {}
    assert _call(hook, "Bash", command=GREP) == {}


def test_build_options_enables_nonomatch_only_with_bare_bash() -> None:
    src = Path(__file__).parents[1] / "src/mifal/runtime/agent_sdk.py"
    assert 'nonomatch="Bash" in req.tools' in src.read_text()


def _hooked(tmp_path: Path, command: str) -> str:
    return _call(make_pre_tool_use_hook(tmp_path), "Bash", command=command)["hookSpecificOutput"]["updatedInput"]["command"]


def _run(shell: str, command: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([shell, "-c", command], cwd=cwd, capture_output=True, text=True, timeout=30)


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "tree"
    root.mkdir()
    (root / "a.py").write_text("x = 1\n")
    return root


@pytest.mark.skipif(shutil.which("zsh") is None, reason="zsh not installed")
def test_zsh_fails_without_the_hook_and_works_with_it(tree: Path, tmp_path: Path) -> None:
    bare = _run("zsh", GREP, tree)
    assert bare.returncode != 0 and "no matches found" in bare.stderr
    hooked = _run("zsh", _hooked(tmp_path, GREP), tree)
    assert hooked.returncode == 0, hooked.stderr
    assert "a.py:1:x = 1" in hooked.stdout


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash not installed")
def test_bash_still_works_with_the_hook(tree: Path, tmp_path: Path) -> None:
    result = _run("bash", _hooked(tmp_path, GREP), tree)
    assert result.returncode == 0, result.stderr
    assert "a.py:1:x = 1" in result.stdout


@pytest.mark.parametrize("role", ["coder", "planner", "reviewer"])
def test_system_prompt_has_the_shell_rules(role: str, project: Project, tmp_path: Path) -> None:
    system = build_brief(make_ctx(project, tmp_path / "x", role=role)).system_prompt
    for rule in SHELL_RULES:
        assert rule in system
    assert "--include='*.py'" in system and "sed -i ''" in system


def test_doctor_reports_the_agent_shell(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SHELL", "/bin/zsh")
    check = doctor._check_agent_shell()
    assert check.id == "agent_shell" and check.status == "ok" and "zsh" in check.detail
    monkeypatch.setenv("SHELL", "/bin/bash")
    assert "bash" in doctor._check_agent_shell().detail
    assert "agent_shell" in [c.id for c in doctor.run_machine().checks]
