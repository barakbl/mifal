"""Shared builders for the test_runner_* modules."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mifal.runtime.ports import AgentRequest
from mifal.schemas import TraceEntry


def agent_request(tmp_path: Path, **kw: Any) -> AgentRequest:
    cwd = tmp_path / "wt"
    cwd.mkdir(exist_ok=True)
    step_dir = tmp_path / "step"
    step_dir.mkdir(exist_ok=True)
    base: dict[str, Any] = dict(
        step_dir=step_dir, cwd=cwd, role="coder", agent_file="agent-coder.md", node_name="Coder",
        system_prompt="sys", prompt="# Issue #7: Add thing\n\nbody", model="m", tools=["Read"],
        max_turns=5, timeout_s=30, max_budget_usd=1.0, ticket="7", attempt=1,
    )
    base.update(kw)
    return AgentRequest(**base)


class Collector:
    def __init__(self) -> None:
        self.entries: list[TraceEntry] = []

    def __call__(self, e: TraceEntry) -> None:
        self.entries.append(e)

    def kinds(self) -> list[str]:
        return [e.kind for e in self.entries]
