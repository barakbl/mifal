"""Schemas: the board manager's problems and activity log (docs/manager.md)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

ProblemKind = Literal[
    "question", "environment", "run_failed", "merge_failed", "needs_review",
    "red_ci", "stuck_step", "idle_card", "loop",
]
ProblemState = Literal["open", "handling", "waiting_owner", "resolved", "ignored"]
ManagerEventKind = Literal["detected", "decision", "action", "owner_choice", "undo", "resolved", "error"]


class ManagerProblem(BaseModel):
    key: str
    kind: str
    ticket: int | None = None
    first_seen: str
    last_seen: str
    state: str
    auto_actions: int = 0
    last_decision_id: int | None = None
    summary: str = ""
    link: str = ""


class ManagerEvent(BaseModel):
    id: int
    at: str
    kind: str
    problem_key: str | None = None
    ticket: int | None = None
    text: str = ""
    link: str = ""
