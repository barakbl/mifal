"""Closed doors for an agent that works in a clean copy of the repo (#1387, docs/lab.md "The bench").

The replay of an old ticket must not reach the real repo (it holds the answer), its worktrees, `.mifal`, the brain or the home
folder, and has no web, no `gh` and no brain search. This is a `PreToolUse` hook that **denies by default**:

| Tool                        | Rule                                                                                    |
|-----------------------------|-----------------------------------------------------------------------------------------|
| Read, Grep, Glob            | only inside the copy (or the plan file); `..` and links out are refused                 |
| Write, Edit                 | only the plan file                                                                      |
| Bash                        | must pass `bash_check` and be proven read-only by `read_only_shell` (and no link leads out) |
| StructuredOutput            | allowed                                                                                 |
| anything else               | refused: web, `gh`, python, brain search, subagents, connectors                         |

Every refusal is counted (`refused`) and given a one-line reason. The guard is a tool hook, not an operating-system sandbox:
it is enough for the read-only Planner; a bench for a Coder, which runs free shell commands, needs a real sandbox."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .bash_guard import UNKNOWN_CWD
from .agent_sdk import _deny, bash_check, image_denial, path_denial
from .read_only_shell import is_read_only

_FILE_READ = ("Read", "Grep", "Glob")
_FILE_WRITE = ("Write", "Edit")
_GLOB_CHARS = "*?[{"


def _links_out(root: Path) -> list[Path]:
    """Symlinks inside `root` (not in `.git`) whose target leaves it."""
    out: list[Path] = []
    for here, dirs, files in os.walk(root, followlinks=False):
        if ".git" in dirs:
            dirs.remove(".git")
        for name in [*dirs, *files]:
            p = Path(here) / name
            if p.is_symlink():
                target = p.resolve()
                if target != root and root not in target.parents:
                    out.append(p)
    return out


class ClosedDoors:
    """The guard for one request: `copy` is the clean repo (the agent's cwd), `plan_path` the one file it may write."""

    def __init__(self, copy: Path, plan_path: Path | None = None) -> None:
        self.copy = copy
        self.plan_path = plan_path
        self.refused = 0
        self.reasons: list[str] = []
        self._shell: Path | None = copy.resolve()
        self._root = copy.resolve()
        self._links = _links_out(self._root)

    def _refuse(self, reason: str) -> str:
        self.refused += 1
        self.reasons.append(reason)
        return reason

    def _glob_prefix(self, tool_input: dict[str, Any]) -> str | None:
        """The fixed prefix of a Glob pattern, resolved against the copy: it must stay inside."""
        pattern = tool_input.get("pattern")
        if not isinstance(pattern, str):
            return None
        if ".." in Path(pattern).parts:
            return f"Glob pattern {pattern!r} climbs out of the working directory."
        head = pattern
        for ch in _GLOB_CHARS:
            head = head.split(ch, 1)[0]
        base = Path(os.path.expanduser(str(tool_input.get("path") or ".")))
        start = base if base.is_absolute() else self._root / base
        target = (start / head.rpartition("/")[0]) if not Path(head).is_absolute() else Path(head.rpartition("/")[0] or "/")
        resolved = target.resolve()
        if resolved != self._root and self._root not in resolved.parents:
            return f"Glob pattern {pattern!r} leads out of the working directory."
        return None

    def denial(self, name: str, tool_input: dict[str, Any]) -> str | None:
        """The reason a call is refused, or None when it may go on. Counts nothing: `check` does."""
        if name == "StructuredOutput":
            return None
        if name in _FILE_READ or name in _FILE_WRITE:
            if name in _FILE_WRITE and self.plan_path is None:
                return f"{name} is closed here: the replay writes nothing."
            reason = path_denial(name, tool_input, self._root, (), self.plan_path)
            if reason is None and name == "Glob":
                reason = self._glob_prefix(tool_input)
            return reason or image_denial(name, tool_input, self._root)
        if name == "Bash":
            if self._links:
                return f"Bash is closed here: {self._links[0].name} is a link that leads out of the copy."
            command = str(tool_input.get("command", ""))
            reason, _after = bash_check(command, self._root, None, None, self._shell)
            if reason:
                return reason
            if self._shell is None or self._shell is UNKNOWN_CWD or not is_read_only(command, self._root, self._shell):
                return "only read-only commands inside the copy may run here (git log, git diff, cat, grep, ls ...)."
            # a `cd` may not have run (`false && cd x`): the shell is always checked from the copy root, where any path that
            # stays inside from the root also stays inside from a folder below it
            return None
        return f"{name} is closed here: only the files of the copy, read-only shell commands and the answer are open."

    def check(self, name: str, tool_input: Any) -> str | None:
        """`denial`, and a refusal is counted."""
        reason = self.denial(name, tool_input if isinstance(tool_input, dict) else {})
        return self._refuse(reason) if reason else None

    def make_hook(self) -> Any:
        async def hook(input_data: Any, tool_use_id: str | None, context: Any) -> dict[str, Any]:
            name = str(input_data.get("tool_name", ""))
            tool_input = input_data.get("tool_input") or {}
            try:
                reason = self.check(name, tool_input)
            except Exception:  # noqa: BLE001 - a guard that cannot read a call refuses it (fail closed)
                reason = self._refuse("the closed doors could not read this call")
            if reason:
                return _deny(reason)
            if name == "Bash":  # proven read-only: allowed outright (Claude Code refuses `cd x && git diff` on its own)
                return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow"}}
            return {}

        return hook
