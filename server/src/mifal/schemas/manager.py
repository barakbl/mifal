"""Schemas: the board manager's problems and activity log (docs/manager.md)."""

from __future__ import annotations

from typing import Any, Literal, get_args

from pydantic import BaseModel, Field, field_validator, model_validator

ProblemKind = Literal[
    "question", "environment", "run_failed", "merge_failed", "needs_review",
    "red_ci", "stuck_step", "idle_card", "loop", "runaway_process", "track_record", "no_progress", "slow_check",
    "cause_watch",
]
ProblemState = Literal["open", "handling", "waiting_owner", "resolved", "ignored"]
#: why a run waits for a person (docs/manager.md): the manager names one in its decision
ManagerCause = Literal["skill", "missing_input", "not_doable_in_run", "environment", "disagreement", "other"]
ManagerEventKind = Literal["detected", "decision", "action", "owner_choice", "undo", "resolved", "error", "draft", "digest", "watch"]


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
    "rerun_failed_jobs", "retry_merge", "mark_reviewed", "rebase", "rebase_onto_base", "quarantine_test",
    "cancel_run", "wait", "stop_processes", "park", "reorder_ready", "reorder_merge_line", "close_issue",
    "open_ticket", "change_setting", "draft_answer", "answer", "note_sibling",
    "pause_run", "replan", "run_as_one", "demote",
    "keep_review_model", "review_back_to_sonnet", "ask_again_later", "teach_repo", "report_mifal", "open_cause_ticket",
]
ACTION_NAMES: tuple[str, ...] = tuple(get_args(ManagerAction))


_LINE_MAX = 120


def _lines(value: list[str]) -> list[str]:
    if len(value) > 2:
        raise ValueError("at most 2 lines")
    for line in value:
        if len(line) > _LINE_MAX:
            raise ValueError(f"a line is at most {_LINE_MAX} characters")
    return value


class ManagerExpect(BaseModel):
    """The recommended option's forecast, which the ledger checks (docs/manager.md, "Good, bad and ugly")."""

    #: by when the cause should be gone
    within_min: int = Field(ge=1, le=1440)
    #: what the person will see when it worked
    sign: str = Field(min_length=1, max_length=160)


class ManagerOption(BaseModel):
    action: ManagerAction
    #: `send_back` takes `{"note": "..."}`; the others take none
    params: dict[str, Any] = Field(default_factory=dict)
    label: str = Field(min_length=1, max_length=120)
    why: str = Field(default="", max_length=600)
    #: what it gets right, what it costs (a task, a budget line or a decision today could fix it), what could bite later
    good: list[str] = Field(default_factory=list)
    bad: list[str] = Field(default_factory=list)
    ugly: list[str] = Field(default_factory=list)
    #: only the recommended option keeps it (`ManagerDecision` drops it from the others)
    expect: ManagerExpect | None = None

    @field_validator("good", "bad", "ugly")
    @classmethod
    def _short_lines(cls, value: list[str]) -> list[str]:
        return _lines(value)


class ManagerOrigin(BaseModel):
    """Where the cause of tickets going in circles, or of nothing merging, lies (docs/manager.md, "Causes, tickets and the
    watch"). `unknown` is a good answer; a cause in mifal or the repo's checks needs evidence."""

    where: Literal["ticket", "checks", "mifal", "unknown"]
    text: str = Field(default="", max_length=600)
    evidence: list[str] = Field(default_factory=list, max_length=6)
    #: False = a guess (the card says so)
    sure: bool = False


class ManagerDecision(BaseModel):
    """What the manager agent answers (validated; see `runtime/manager/agent.py`)."""

    analysis: str = Field(min_length=1, max_length=1500)
    options: list[ManagerOption] = Field(min_length=2, max_length=4)
    #: an index into `options`
    recommended: int = Field(ge=0)
    confidence: float = Field(ge=0, le=1)
    escalate: bool = False
    #: why the run is stuck; optional so stored decisions and other kinds still load
    cause: ManagerCause | None = None
    #: only for a cause card (several tickets stuck at the same time): where the cause lies
    origin: ManagerOrigin | None = None
    #: the key of an earlier cause this one is the same as ("" or null = none)
    same_as: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def _recommended_exists(self) -> "ManagerDecision":
        if self.recommended >= len(self.options):
            raise ValueError("recommended must be an index into options")
        for i, option in enumerate(self.options):
            if i != self.recommended:
                option.expect = None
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


class PremortemBaseRate(BaseModel):
    """How many of the repo's last 90 finished runs showed a sign."""

    n: int
    k: int
    rate: float | None


class PremortemSignRow(BaseModel):
    """One sign of the Premortem scoreboard (docs/skills.md, "Premortem"). `lift` is the hit rate minus the base rate;
    null while the hit rate is `few` (under 5 scored risks: show the counts) or the repo has no base rate yet."""

    sign: str
    predicted: int
    hits: int
    false_alarms: int
    prevented: int
    pending: int
    blind_spots: int
    hit_rate: ScoreRate
    base_rate: PremortemBaseRate | None = None
    lift: float | None = None


class PremortemScoreboard(BaseModel):
    days: int
    tickets: int
    signs: list[PremortemSignRow]
