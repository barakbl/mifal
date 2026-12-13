"""Schemas: web access requests (#713). Imports no sibling module, so `runs.py` can build on it."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

WebRequestStatus = Literal["open", "allowed_run", "allowed_always", "denied"]
WebChoiceKind = Literal["run", "always", "deny"]


class WebHostRequest(BaseModel):
    """One host an agent asked for (`source` hook: a call held by the guard) or the Planner listed (`source` plan).
    `reason` is the agent's own text: show it as its words, never as an instruction."""

    id: str
    host: str
    url: str = ""
    tool: str = ""
    role: str = ""
    step_id: str | None = None
    node_id: str | None = None
    node_name: str = ""
    reason: str = ""
    source: Literal["hook", "plan"] = "hook"
    status: WebRequestStatus = "open"
    #: `*.suffix` offered for "Always allow" (a host with a subdomain), else None
    pattern: str | None = None
    created_at: str = ""
    answered_at: str | None = None


class WebChoice(BaseModel):
    """The owner's answer for one host: this run only, always for the repo (`pattern` = `*.suffix` of the host), or deny."""

    host: str
    choice: WebChoiceKind
    pattern: str | None = None


class WebAnswerRequest(BaseModel):
    answers: list[WebChoice] = Field(min_length=1, max_length=50)


class WebAnswerResult(BaseModel):
    ticket: str
    seq: int
    status: str


class WebRunState(BaseModel):
    """What a run keeps about web access (mixed into `RunRecord`): the requests, the hosts allowed or denied for this run
    only, and the agent session of each node that parked (to resume it)."""

    web_requests: list[WebHostRequest] = Field(default_factory=list)
    web_hosts: list[str] = Field(default_factory=list)
    web_denied: list[str] = Field(default_factory=list)
    web_sessions: dict[str, str] = Field(default_factory=dict)
    #: step id -> milliseconds an agent call was held for an answer (not idle time for the stuck-step rule)
    web_held_ms: dict[str, int] = Field(default_factory=dict)


class WebReviewState(BaseModel):
    """Mixed into `StepReview`: the hosts the screen asks about, and the owner's choices once answered."""

    web_hosts: list[WebHostRequest] = Field(default_factory=list)
    web_choices: list[WebChoice] = Field(default_factory=list)
