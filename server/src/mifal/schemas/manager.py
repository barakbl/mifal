"""Schemas: the board manager's problems and activity log (docs/manager.md)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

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


#: what the manager may suggest in this ticket; the action catalog (#412) adds the rest
ManagerAction = Literal["resume", "send_back", "retry_env", "rerun_ci", "retry_merge"]


class ManagerOption(BaseModel):
    action: ManagerAction
    #: `send_back` takes `{"note": "..."}`; the others take none
    params: dict[str, Any] = Field(default_factory=dict)
    label: str = Field(min_length=1, max_length=120)
    why: str = Field(default="", max_length=600)


class ManagerDecision(BaseModel):
    """What the manager agent answers (validated; see `runtime/manager/agent.py`)."""

    analysis: str = Field(min_length=1, max_length=1500)
    options: list[ManagerOption] = Field(min_length=2, max_length=4)
    #: an index into `options`
    recommended: int = Field(ge=0)
    confidence: float = Field(ge=0, le=1)
    escalate: bool = False

    @model_validator(mode="after")
    def _recommended_exists(self) -> "ManagerDecision":
        if self.recommended >= len(self.options):
            raise ValueError("recommended must be an index into options")
        return self


class ManagerApplyRequest(BaseModel):
    option: int = Field(ge=0)


class ManagerActionResult(BaseModel):
    ok: bool = True
    message: str = ""
