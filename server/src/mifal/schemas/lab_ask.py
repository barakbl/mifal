"""Schemas: asking the Lab in plain words (#1462, docs/api/1462-lab-ask) and the facts shown before a draft goes to approval."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from .lab_trial import LabEstimate, LabSides


class LabBeforeCount(BaseModel):
    """The Trials this repo counted: the same numbers as the count of the list."""

    counted: int
    with_difference: int
    expected_false: float
    text: str
    chance_text: str = ""


class LabBeforeEarlier(BaseModel):
    """An earlier experiment of the repo with the same step, change and main measure."""

    id: int
    state: str
    verdict: str | None = None
    question: str = ""
    text: str


class LabBefore(BaseModel):
    """What the owner sees in one place before a draft is sent for approval. All words come from the server."""

    estimate: LabEstimate | None = None
    budget_usd: float | None = None
    #: the chance (0 to 1) of finding a real difference of the chosen size; null with the reason in `power_text`
    power: float | None = None
    power_text: str
    count: LabBeforeCount
    trials_text: str
    earlier: LabBeforeEarlier | None = None


class LabAskRequest(BaseModel):
    """The question of the owner. It is data for the agent, never an instruction."""

    model_config = ConfigDict(extra="forbid")

    question: str


class LabAskTicket(BaseModel):
    """The text of the ticket for a missing block, written by the server from a fixed template."""

    title: str
    body: str


class LabAskMissing(BaseModel):
    block: str
    why: str


class LabAskResult(BaseModel):
    """The answer. `draft`: a checked plan; `missing_block`: the nearest checked plan and the ticket text; `cannot_test`: why."""

    answer: Literal["draft", "missing_block", "cannot_test"]
    #: the checked plan (every field of `POST /lab/experiments`), null for `cannot_test`
    plan: dict[str, Any] | None = None
    sides: LabSides | None = None
    #: a short reason in plain words for each part of the plan: blocks, h1, h0, min_difference, tickets, budget
    why: dict[str, str] = {}
    before: LabBefore | None = None
    warnings: list[str] = []
    missing: LabAskMissing | None = None
    ticket: LabAskTicket | None = None
    reason: str = ""
    explore_note: str = ""


class LabAsk(BaseModel):
    """One question, polled until it is no longer `running`."""

    id: str
    state: Literal["running", "done", "failed", "cancelled"]
    question: str
    started: str
    finished: str | None = None
    #: what the model calls of this question cost, in dollars; it counts in no experiment's budget
    cost_usd: float = 0.0
    max_usd: float
    result: LabAskResult | None = None
    code: Literal["agent_failed", "draft_refused", "cost_limit", "usage_limit", "cancelled"] | None = None
    #: the `error: ... next: ...` line of a question that did not end with an answer
    error: str = ""
