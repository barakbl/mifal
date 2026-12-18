"""Schemas: the board manager's problems and activity log (docs/manager.md)."""

from __future__ import annotations

from typing import Any, Literal, get_args

from pydantic import BaseModel, Field, model_validator

ProblemKind = Literal[
    "question", "environment", "run_failed", "merge_failed", "needs_review",
    "red_ci", "stuck_step", "idle_card", "loop", "runaway_process", "track_record",
]
ProblemState = Literal["open", "handling", "waiting_owner", "resolved", "ignored"]
ManagerEventKind = Literal["detected", "decision", "action", "owner_choice", "undo", "resolved", "error", "draft", "digest"]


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
    #: what the event carries (an `action` event: `action`, `params`, `result`, `undo`, `undone`)
    data: dict[str, Any] = Field(default_factory=dict)


#: the action catalog (`runtime/manager/actions.py` holds one entry for each; a test keeps the two in step)
ManagerAction = Literal[
    "resume", "retry_scratch", "send_back", "answer_environment_retry",
    "rerun_failed_jobs", "retry_merge", "rebase", "rebase_onto_base", "quarantine_test",
    "cancel_run", "wait", "stop_processes", "park", "reorder_ready", "reorder_merge_line", "close_issue",
    "open_ticket", "change_setting", "draft_answer", "answer", "note_sibling",
    "pause_run", "replan", "run_as_one", "demote", "teach_repo", "report_mifal",
]
ACTION_NAMES: tuple[str, ...] = tuple(get_args(ManagerAction))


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
    #: the owner's edit of the option's parameters (an answer they rewrote); replaces them
    params: dict[str, Any] | None = None


class ManagerActRequest(BaseModel):
    """Apply an action the Discuss chat proposed (the same catalog and levels as the options)."""

    action: ManagerAction
    params: dict[str, Any] = Field(default_factory=dict)
    label: str = Field(default="", max_length=120)


class ManagerActionResult(BaseModel):
    ok: bool = True
    message: str = ""


class ManagerPauseRequest(BaseModel):
    paused: bool


class ManagerStatus(BaseModel):
    enabled: bool
    paused: bool
    #: problems that wait for the owner's choice
    waiting: int = 0


class ManagerCatalogEntry(BaseModel):
    """One action as the settings page lists it."""

    name: str
    group: str
    description: str
    undo_note: str
    default_level: Literal["off", "suggest", "auto"]
    #: `auto` only when the owner sets it (the page warns)
    risky: bool


class ManagerDaySummary(BaseModel):
    """One UTC day of the activity log: what the manager handled alone, what waits, and what its agent cost."""

    day: str
    handled_alone: int = 0
    waiting: int = 0
    cost_usd: float = 0.0




class ScoreRate(BaseModel):
    """k of n. `few` when n is under 5: a client shows the counts, not the percentage."""

    n: int
    k: int
    rate: float | None = None
    few: bool


class ScoreBucket(ScoreRate):
    bucket: str


class ScoreStreak(BaseModel):
    agreed: bool | None = None
    count: int = 0


class ScoreOpusVsSonnet(BaseModel):
    changed: int = 0
    sonnet_worked: ScoreRate
    opus_worked: ScoreRate


class ScorePerson(BaseModel):
    person: str
    shown: int
    agreed: int
    overruled: int
    dismissed: int
    worked_applied: ScoreRate


class ScoreboardRow(BaseModel):
    """One kind (`model` null) or one kind and model."""

    kind: str
    model: str | None = None
    shown: int
    agreed: int
    overruled: int
    dismissed: int
    outcomes: dict[str, int]
    worked_applied: ScoreRate
    worked_recommended: ScoreRate
    calibration: list[ScoreBucket]
    streak: ScoreStreak
    opus_vs_sonnet: ScoreOpusVsSonnet
    people: list[ScorePerson]


class Scoreboard(BaseModel):
    days: int
    kinds: list[ScoreboardRow]
