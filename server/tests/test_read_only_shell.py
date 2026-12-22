"""Which shell commands a role that only reads may run without Claude Code's own permission (`runtime/read_only_shell.py`)."""

import asyncio
from pathlib import Path
from typing import Any

import pytest

from mifal.runtime.agent_sdk import build_options, connectors_off, make_pre_tool_use_hook
from mifal.runtime.ports import AgentRequest
from mifal.runtime.read_only_shell import is_read_only
from mifal.runtime.roles import READ_ONLY_TOOLS, WRITE_TOOLS


@pytest.fixture
def wt(tmp_path: Path) -> Path:
    """A worktree where mifal keeps them, with a secret next to it, a link out of it and a planted repository in it."""
    root = tmp_path / ".mifal" / "runtime" / "7" / "worktree"
    (root / "server" / "src").mkdir(parents=True)
    (root / "web").mkdir()
    (root / ".git").write_text("gitdir: elsewhere\n")
    (root / "server" / "a.py").write_text("x = 1\n")
    (root / "planted").mkdir()
    (root / "planted" / "HEAD").write_text("ref: refs/heads/main\n")
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "secret.txt").write_text("s\n")
    (root / "link").symlink_to(tmp_path / "outside")
    return root


@pytest.mark.parametrize("command", [
    "cd server && git diff abc123 -- a.py",
    "cd server/src && ls; grep -rn \"Challenger\" --include='*.py' -l . | head -5; wc -l ../a.py",
    "git diff abc123..HEAD --stat | cat",
    "git --no-pager log --oneline -5 2>/dev/null || true",
    "git show HEAD:server/a.py | sed -n '10,40p'",
    "sed -n 1960,2006p server/a.py; sed -n '1,5p;9p' server/a.py",
    "grep -n '/api/repos' server/a.py",
    "grep -nE \"foo|bar\\$\" server/a.py",
    "grep -n 'cost: $5' server/a.py",
    "rg -n --type py 'def x' server",
    "find server -name '*.py' -not -path '*/node_modules/*' | sort | uniq -c | head -n 20",
    "ls web\ncat server/a.py",
    "git diff abc123 -- server/a.py && grep -c x -- server/a.py",
    "cd web && cd ../server && cat a.py",
    "cat server/a.py 2>&1 | tail -n +2",
    "echo '---' && pwd",
])
def test_commands_that_only_read_are_proven(wt: Path, command: str) -> None:
    assert is_read_only(command, wt)


@pytest.mark.parametrize("command", [
    # writes, deletes, runs
    "rm -rf server", "cat server/a.py > b.txt", "cat server/a.py >> b.txt", "ls | tee b.txt", "touch x", "mv a b",
    "git commit -m x", "git checkout main", "git stash", "git branch new", "git -c core.pager=sh log", "git config a b",
    "git diff --output=b.txt", "git diff --outp b.txt", "git diff --ext-diff", "git grep -Osh x", "git grep --open-files x",
    "python -m pytest", "bash -c ls", "sh x.sh", "eval ls", "xargs rm", "ls | xargs cat", "awk '{print}' server/a.py",
    "env ls", "X=1 git diff", "./server/a.py", "sudo ls", "sed -i '' 's/a/b/' server/a.py", "sed -n '1w b.txt' server/a.py",
    "sed 's/a/b/' server/a.py", "sort -o b.txt server/a.py", "uniq server/a.py b.txt", "tail -f server/a.py",
    "find . -delete", "find . -exec rm {} +", "find . -fprint b.txt", "rg --pre sh x", "grep --filter='*:sh' x .",
    # expansions this check does not follow
    "cat $HOME/.ssh/config", "cat \"$F\"", "echo `id`", "echo $(id)", "ls {a,b}", "ls *(e:'id':)", "cat <(id)", "=ls", "cat ~/x",
    "cat <<EOF\nx\nEOF", "ls & rm x", "ls |& cat", "ls 'open",
    # out of the worktree, or something private in it
    "cat /etc/passwd", "cat ../../../../outside/secret.txt", "cat link/secret.txt", "cd link && cat secret.txt", "ls /etc/*",
    "git diff --no-index a /etc/passwd", "grep -f /etc/passwd x", "grep -e x /etc/passwd", "grep x /etc/passwd",
    "cd / && ls", "cd .. && ls", "cat server/.env", "cat --x=/etc/passwd",
    "grep -- -x /etc/passwd", "grep -n -- x /etc/passwd", "rg -- -x /etc/passwd", "cat -- -x", "rg --files /etc",
    "grep -R x .", "rg -L x .", "find -L . -name x", "diff -r server link", "grep -A 1 x /etc/passwd",
    "cd server || cat ../../a", "ls && cd web && cat ../../a", "cd web | cat a", "cd planted && git status", "cd nowhere && ls",
    # not a command
    "", "&&", "ls &&", "ls ;; ls", "| ls",
])
def test_anything_else_is_left_to_claude_code(wt: Path, command: str) -> None:
    assert not is_read_only(command, wt)


def test_the_shell_keeps_its_folder_between_commands(wt: Path) -> None:
    assert is_read_only("cat ../web/x.ts", wt, wt / "server")
    assert not is_read_only("cat ../x", wt, wt)
    assert not is_read_only("ls", wt, wt.parent)


def _hook(wt: Path, **kw: Any) -> Any:
    hook = make_pre_tool_use_hook(wt, nonomatch=False, **kw)

    def ask(command: str) -> str | None:
        out = asyncio.run(hook({"tool_name": "Bash", "tool_input": {"command": command}}, None, None))
        return out.get("hookSpecificOutput", {}).get("permissionDecision")

    return ask


def test_the_hook_allows_a_proven_command_and_says_nothing_about_the_rest(wt: Path) -> None:
    ask = _hook(wt, reads_shell=True)
    assert ask("cd server && git diff abc123") == "allow"
    assert ask("cat a.py") == "allow"  # the shell is in server/ now
    assert ask("python -m pytest") is None  # Claude Code refuses it, as before
    assert ask("git push") == "deny" and ask("cat ../../../../x") == "deny"  # the guard comes first
    assert _hook(wt)("cd server && git diff abc123") is None  # other roles: nothing changes


def _request(wt: Path, tools: list[str], **kw: Any) -> AgentRequest:
    return AgentRequest(
        step_dir=wt.parent / "step", cwd=wt, role="reviewer", agent_file="agent-reviewer.md", node_name="Code review",
        system_prompt="s", prompt="p", model="m", tools=tools, max_turns=1, timeout_s=1, max_budget_usd=1.0, output_schema=None,
        **kw,
    )


@pytest.mark.parametrize(("tools", "decision"), [
    (READ_ONLY_TOOLS, "allow"), (["Read", "Bash(git log:*)"], None),  # an agent file that allows less keeps less
])
def test_only_the_full_read_only_tool_list_gets_it(wt: Path, tools: list[str], decision: str | None) -> None:
    hook = build_options(_request(wt, tools)).hooks["PreToolUse"][0].hooks[0]
    out = asyncio.run(hook({"tool_name": "Bash", "tool_input": {"command": "cd server && ls"}}, None, None))
    assert out.get("hookSpecificOutput", {}).get("permissionDecision") == decision


def test_agents_do_not_get_the_owners_connectors(wt: Path) -> None:
    for tools in (READ_ONLY_TOOLS, WRITE_TOOLS):
        assert build_options(_request(wt, tools)).env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"
    assert connectors_off(["Read", "mcp__claude_ai_Gmail__search"]) == {}  # the agent file asks for one
