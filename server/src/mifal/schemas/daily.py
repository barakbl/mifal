"""Schemas: the per-repo daily stand-up (docs/daily.md)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from .daily_recap import DailyRecap

DailyStatus = Literal["starting", "running", "summarizing", "summary_failed", "done", "interrupted"]
EntryKind = Literal["scrum_master", "agent_report", "agent_failed", "user", "system"]
ItemStatus = Literal["proposed", "ticket", "watch", "dropped"]


class DailyParticipant(BaseModel):
    """An agent with an active ticket or run, and what it works on."""

    key: str
    agent_file: str
    agent_name: str
    node_name: str
    role: str
    #: the ticket number; None for a run without one (explore)
    ticket: int | None = None
    title: str = ""
    run_seq: int
    run_status: str
    #: the run is going on now (queued or running): its report is "progress so far"
    in_progress: bool = False


class DailyEntry(BaseModel):
    id: int
    at: str
    kind: EntryKind
    speaker: str = ""
    agent: str | None = None
    ticket: int | None = None
    in_progress: bool = False
    text: str
    data: dict[str, Any] = Field(default_factory=dict)


class DailyItem(BaseModel):
    """An action item. Stays `proposed` until a person decides."""

    id: str
    title: str
    body: str = ""
    why: str = ""
    status: ItemStatus = "proposed"
    #: set when `status` is `ticket`
    ticket: int | None = None
    board: str | None = None
    url: str | None = None


class DailyState(BaseModel):
    status: DailyStatus
    speaking: str | None = None
    waiting_for: list[str] = Field(default_factory=list)
    present: int = 0


class DailySummary(BaseModel):
    """One row of the history: date, duration and status."""

    id: int
    started_at: str
    ended_at: str | None = None
    duration_s: int | None = None
    status: DailyStatus
    ended_by: str | None = None
    started_by: str = ""
    participants: int = 0
    items: int = 0
    #: the window the recap covers (None for a daily from before the recap)
    since: str | None = None
    until: str | None = None
    #: the window is the last 7 days (no daily was done within them)
    window_capped: bool = False


class DailyView(DailySummary):
    summary: str = ""
    error: str | None = None
    cost_usd: float = 0.0
    participant_list: list[DailyParticipant] = Field(default_factory=list)
    entries: list[DailyEntry] = Field(default_factory=list)
    item_list: list[DailyItem] = Field(default_factory=list)
    users: list[dict[str, Any]] = Field(default_factory=list)
    recap: DailyRecap | None = None
    state: DailyState


class DailyList(BaseModel):
    items: list[DailySummary]
    total: int
    limit: int
    offset: int


class DailyPreview(BaseModel):
    participants: list[DailyParticipant]
    #: the daily that runs now, if any (show Join instead of Start)
    running: DailySummary | None = None
    #: why Start is refused now: `no_participants`, `daily_running` or `usage_limit`; None when it can start
    blocked: str | None = None
    #: the "Since last daily" window and facts (counts and tickets)
    recap: DailyRecap | None = None


class StartDailyRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=80)
    name: str = Field(default="", max_length=80)


class DailyUserRequest(BaseModel):
    """Join, leave or end: who."""

    user_id: str = Field(min_length=1, max_length=80)
    name: str = Field(default="", max_length=80)


class DailyMessageRequest(DailyUserRequest):
    text: str = Field(min_length=1, max_length=4000)


class DailyItemRequest(BaseModel):
    action: Literal["ticket", "watch", "drop"]
    #: `ticket`: the board (workflow) the ticket is created on; None = the first active one
    board: str | None = None
    title: str | None = Field(default=None, max_length=200)
    body: str | None = Field(default=None, max_length=4000)


# ---- what the agents answer (flat, for the structured output) ----------------------------------


class AskedAgent(BaseModel):
    #: a participant's `key`
    agent: str
    question: str


class ChallengeAnswerOut(BaseModel):
    """A person's answer on a challenge the Challenger named, said in the stand-up. Code applies it to the card."""

    id: int
    action: Literal["accept", "dismiss"]
    reason: str = ""


class ScrumTurnOut(BaseModel):
    """The scrum master's turn: what it says, who it asks next, and whether the daily is over. `answers` only when a
    person said accept or dismiss (with a reason) on a challenge the Challenger named."""

    say: str
    ask: list[AskedAgent] = Field(default_factory=list)
    end: bool = False
    answers: list[ChallengeAnswerOut] = Field(default_factory=list)


class AgentReportOut(BaseModel):
    report: str
    blockers: str = ""
    next: str = ""


class ChallengerReportOut(AgentReportOut):
    """The Challenger's report: the same as any participant's, plus the ids of the challenges it names (at most 3 are kept)."""

    challenges: list[int] = Field(default_factory=list)


class ActionItemOut(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = ""
    why: str = ""


class ScrumSummaryOut(BaseModel):
    summary: str = Field(min_length=1)
    action_items: list[ActionItemOut] = Field(default_factory=list)
