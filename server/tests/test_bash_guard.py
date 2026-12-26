"""The Bash guard resolves paths and reads commands instead of matching text (#717)."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from mifal.runtime.agent_sdk import bash_check, bash_denial, make_pre_tool_use_hook
from mifal.runtime.bash_guard import UNKNOWN_CWD, strip_quoted_heredocs


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """`<repo>/.mifal/runtime/7/worktree` with server/src/mifal, web, docs; `.mifal/prod` beside it; a symlink to prod."""
    wt = tmp_path / "repo" / ".mifal" / "runtime" / "7" / "worktree"
    for d in ("server/src/mifal", "server/tests", "web", "docs"):
        (wt / d).mkdir(parents=True)
    (tmp_path / "repo" / ".mifal" / "prod").mkdir()
    os.symlink(tmp_path / "repo" / ".mifal" / "prod", wt / "link")
    return wt


def deny(cmd: str, wt: Path, at: str = "") -> str | None:
    return bash_denial(cmd, wt, shell_cwd=wt / at if at else None)


HEREDOC = "python3 - <<'EOF'\nopen('../..'); print('gh pr list; git push; .mifal/prod; cd ..')\nEOF"


@pytest.mark.parametrize("cmd", [
    "ls ../../../docs", "cd ../web && npm test", "uv run pytest x ; cd ../../../web && npm run lint",
    "ls ../../../docs | head", HEREDOC, "cat > ../../tests/t.py <<'EOF'\nsee ../.. and gh pr and git push\nEOF",
    "git stash push -u", "pytest tests/test_adapters_gh_cli.py", "echo \"gh pr list\"", "grep -rn \"git push\" docs",
    "git status", "git -C . log", "ls ../../../docs; ls", "bash -c \"ls ../../../docs\"",
])
def test_allowed_from_server_src_mifal(cmd: str, tree: Path) -> None:
    assert deny(cmd, tree, "server/src/mifal") is None, cmd


@pytest.mark.parametrize("cmd", [
    "ls ../../../../..", "ls ../../../../prod", "cat ../../../../../prod/x", "cd ../../../../.. && ls", "ls ../../../..",
    "ls $PWD/../..", "cd $(pwd)/..", "cat .mifal/p*/x", "cat .mifal/prod/x",
    "cd .. ; cd .. ; cd .. ; cd .. ; ls", "cd ../../../.. && cat prod/x", "D=../../../..; ls $D", "ls ../../../..$X",
    "cat > .mifal/prod/f <<'EOF'\nx\nEOF", "cat <<EOF\n$PWD/../..\nEOF", "ls ../../../*",
])
def test_private_or_out_of_worktree_denied(cmd: str, tree: Path) -> None:
    got = deny(cmd, tree, "server/src/mifal")
    assert got is not None and ("private to the operator" in got or "leaves your worktree" in got or "cannot be resolved" in got), cmd
    assert "absolute path" in got and "Edit" in got, cmd


@pytest.mark.parametrize("cmd", ["cat link/x", "cd link && ls", "ls ./link/../link"])
def test_symlink_into_prod_denied(cmd: str, tree: Path) -> None:
    got = deny(cmd, tree)
    assert got is not None and ("private to the operator" in got or "leaves your worktree" in got), cmd


@pytest.mark.parametrize("cmd, word", [
    ("gh pr list", "gh CLI"), ("git push origin x", "git push"), ("git -C . push", "git push"),
    ("git -c a=b push", "git push"), ("env gh x", "gh CLI"), ("bash -c \"gh pr list\"", "gh CLI"),
    ("bash -c \"git push origin x\"", "git push"), ("echo x | gh api", "gh CLI"), ("ls && git push --force", "git push"),
    ("/usr/bin/gh pr list", "gh CLI"), ("sh -c 'cd web && gh pr view'", "gh CLI"), ("echo $(gh pr list)", "gh CLI"),
    ("bash <<'EOF'\ngh pr list\nEOF", "gh CLI"), ("cat <<EOF\n$(gh pr list)\nEOF", "gh CLI"),
    ("echo 'unterminated gh pr", "gh CLI"),
    ("if true; then gh pr list; fi", "gh CLI"), ("for b in x; do git push origin $b; done", "git push"),
    ("{ gh pr list; }", "gh CLI"), ("! gh pr list", "gh CLI"), ("timeout 30 gh pr list", "gh CLI"),
    ("find . -exec gh {} \\;", "gh CLI"), ("while true; do gh x; done", "gh CLI"),
    ("cat <<'EOF' | bash\ngh pr list\nEOF", "gh CLI"), ("cat <<'EOF' | sh -s\ngit push origin x\nEOF", "git push"),
    ("echo \"<<'EOF'\"\ngh pr list\nEOF", "gh CLI"), ("echo hi # <<'EOF'\ngh pr list\nEOF", "gh CLI"),
])
def test_gh_and_push_denied_as_commands(cmd: str, word: str, tree: Path) -> None:
    got = deny(cmd, tree)
    assert got is not None and word in got, cmd


def test_private_path_behind_a_fake_heredoc_marker_is_denied(tree: Path) -> None:
    got = deny(f"echo \"<<'EOF'\"\ncat {tree.parent.parent.parent}/.mifal/prod/secret\nEOF", tree)
    assert got is not None and "private to the operator" in got


@pytest.mark.parametrize("cmd", [
    "cd ../web && npm run lint 2>&1 | tail; ls ../docs", "cd ../web && npm test > /dev/null 2>&1; ls ../docs",
    "cd ../web && (ls ..) && ls ../docs", "(cd ../web && ls); ls ../docs",
])
def test_pipe_or_redirect_after_cd_keeps_the_directory_known(cmd: str, tree: Path) -> None:
    got = bash_check(cmd, tree, shell_cwd=tree / "server")
    assert got[0] is None, cmd


def test_a_cd_in_a_pipe_or_after_or_leaves_the_directory_unknown(tree: Path) -> None:
    for cmd in ("cd ../web | cat", "false || cd ../web", "cd ../web &"):
        reason, after = bash_check(cmd, tree, shell_cwd=tree / "server")
        assert reason is None and after is UNKNOWN_CWD, cmd


def test_unquoted_heredoc_is_scanned_quoted_one_is_not(tree: Path) -> None:
    assert strip_quoted_heredocs("cat <<'EOF' > f\nx\nEOF\nls") == "cat  > f\nls"
    assert strip_quoted_heredocs("cat <<EOF\nx\nEOF") == "cat <<EOF\nx\nEOF"
    assert strip_quoted_heredocs("cat <<'EOF'\nno end") == "cat <<'EOF'\nno end"
    assert strip_quoted_heredocs("bash <<'EOF'\ngh x\nEOF") == "bash <<'EOF'\ngh x\nEOF"
    assert deny("cat <<'EOF'\n.mifal/prod/x\nEOF", tree) is None
    assert deny("cat <<'EOF'\nno terminator ../../../../..", tree) is not None


def test_cwd_is_tracked_across_calls_by_the_hook(tree: Path) -> None:
    hook = make_pre_tool_use_hook(tree)

    def run(cmd: str) -> bool:
        out = asyncio.run(hook({"tool_name": "Bash", "tool_input": {"command": cmd}}, None, None))
        return out.get("hookSpecificOutput", {}).get("permissionDecision") == "deny"

    assert run("ls ../../../docs")  # from the worktree root that climbs out
    assert not run("cd server/src/mifal")
    assert not run("ls ../../../docs")
    assert not run("cd ../../../web")
    assert run("ls ../../../docs")  # now in web/: one level is the worktree, three leave it
    assert not run("cd /tmp")  # leaves the worktree: the shell's place is unknown afterwards
    assert run("ls ..")
    assert not run(f"cd {tree}/docs")
    assert not run("ls ..")


def test_a_cd_the_guard_cannot_follow_makes_climbs_refused(tree: Path) -> None:
    assert bash_check("cd $SOMEWHERE", tree)[1] is UNKNOWN_CWD
    assert bash_check("ls", tree, shell_cwd=UNKNOWN_CWD)[0] is None
    assert bash_denial("ls ..", tree, shell_cwd=UNKNOWN_CWD) is not None
    assert bash_check("(cd web && npm test)", tree)[1] is UNKNOWN_CWD  # a subshell: not followed
    assert bash_check("cd web && ls ..", tree)[0] is None
    assert bash_check("cd web", tree)[1] == tree.resolve() / "web"


def test_no_worktree_known_judges_the_text() -> None:
    assert bash_denial("cd ..") is not None
    assert bash_denial("ls ../../x") is not None
    assert bash_denial("git stash push -u") is None
    assert bash_denial("git push") is not None


def test_a_climb_out_of_the_worktree_says_so_not_that_prod_is_private(tree: Path) -> None:
    got = deny("ls ../../../../..", tree, "server/src/mifal")
    assert got is not None and got.startswith("This path leaves your worktree.") and "private to the operator" not in got


def test_the_owner_key_is_closed_to_the_shell_and_the_file_tools(tmp_path: Path) -> None:
    from mifal.runtime.agent_sdk import path_denial

    got, _ = bash_check("cat ~/.mifal/owner.key", tmp_path)
    assert got is not None and "owner.key" in got
    denied = path_denial("Read", {"file_path": str(tmp_path / "owner.key")}, tmp_path)
    assert denied is not None and "owner.key" in denied


def test_tailscale_serve_status_and_the_process_list_are_closed_to_the_shell(tmp_path: Path) -> None:
    for cmd in ("tailscale serve status", "/usr/local/bin/tailscale status --json", "cd x && tailscale serve --bg 8443 http://x", "ps auxww | grep tailscale", "ps -ef", "ps -ef|grep tailscale", "echo $(ps -ef)", "ps -ef>out"):
        got, _ = bash_check(cmd, tmp_path)
        assert got is not None and "tailscale" in got, cmd
    for cmd in ("echo tailscale is a vpn", "git status", "ls serve", "grep -rn tailscale server/ && git status", 'git commit -m "fix tailscale status output"', "docker ps -f name=db", "docker ps -af"):
        got, _ = bash_check(cmd, tmp_path)
        assert got is None or "tailscale" not in got, cmd
