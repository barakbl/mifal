"""The wall around an agent's shell outside a workflow step (#1472, docs/security.md).

A step's agent runs inside the step's wall (`RunExecutor._execute`). The chat, setup, Board manager and other agents of a repo
are not steps, yet they have a shell (`git log`, `ls`, the brain search). `WalledAgents` wraps the repo's agent runner: a
request with a shell tool and no wall yet runs inside the repo's wall for that one call. One place, so no caller can forget it.
`on` and the wall cannot start: the call returns an error result with the refusal text (the callers already show `error`).
"""

from __future__ import annotations

import secrets
import shutil
from typing import Any

from ..config import Project
from . import leftovers, wall, wall_scope
from .ports import AgentRequest, AgentResult, TraceSink


def has_shell(tools: list[str]) -> bool:
    return any(t == "Bash" or t.startswith("Bash(") for t in tools)


def needs_wall(req: AgentRequest) -> bool:
    """A shell the repo's wall does not cover yet: not inside a step (its mark), not the Lab's (own doors and box)."""
    return (wall.current() is None and req.closed_doors is None and req.box is None
            and leftovers.RUN_VAR not in req.env and has_shell(req.tools))


class WalledAgents:
    """`inner.run`, with the repo's wall around it when the request has a shell and no wall yet."""

    def __init__(self, inner: Any, project: Project) -> None:
        self.inner = inner
        self.project = project

    def __getattr__(self, name: str) -> Any:  # `supports_images` and whatever else the runner offers
        return getattr(self.inner, name)

    async def run(self, req: AgentRequest, on_trace: TraceSink) -> AgentResult:
        if not needs_wall(req):
            return await self.inner.run(req, on_trace)
        from ..settings import load_settings

        name = f"session-{secrets.token_hex(5)}"
        folder = None
        try:
            async with wall_scope.around(
                load_settings(self.project).agent_wall, self.project.home, name,
                warn=lambda text: wall.log.warning("%s", text),
                on_report=lambda line: wall.log.warning("agent session: %s", line),  # a chat has no run to show it in
            ) as w:
                folder = w.dir if w is not None else None
                return await self.inner.run(req, on_trace)
        except wall_scope.WallRefused as refused:
            return AgentResult(status="error", error=str(refused))
        finally:
            if folder is not None:
                shutil.rmtree(folder, ignore_errors=True)
