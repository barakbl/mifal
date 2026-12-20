"""Schemas: Surprise me (#1147): three grounded feature cards, kept as ideas or turned down."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .ideas import IdeaView

SurpriseSize = Literal["small", "medium", "bold"]
SurpriseRisk = Literal["low", "medium", "high"]  # the Planner's scale
SurpriseState = Literal["saved", "running", "queued", "held"]


class SurpriseEvidence(BaseModel):
    kind: str  # note | ticket | run | file | idea | doc
    ref: str
    label: str = ""


class SurpriseCard(BaseModel):
    id: str  # r<round>-<n>
    title: str
    size: SurpriseSize
    problem: str  # the problem and who has it
    shape: str  # the shape of a solution, 2 or 3 lines
    risk: SurpriseRisk  # the critic's, never the proposer's
    risk_reason: str
    good: list[str] = []
    bad: list[str] = []
    ugly: list[str] = []
    board: str  # the workflow id it would go to
    board_cost_usd: float | None = None  # the board's median run cost (None without history)
    evidence: list[SurpriseEvidence] = []


class SurpriseRound(BaseModel):
    round: int
    cards: list[SurpriseCard]
    cost_usd: float
    empty: bool = False
    note: str = ""


class SurpriseSuggest(BaseModel):
    focus: str = Field(default="", max_length=300)
    more: bool = False  # "3 more": never one of the cards of the last round


class SurpriseTake(BaseModel):
    run: bool = False
    idea_id: int | None = Field(default=None, ge=1)  # a retry: the idea saved by the first try


class SurpriseTicket(BaseModel):
    number: int
    url: str = ""
    board: str


class SurpriseTaken(BaseModel):
    idea: IdeaView
    ticket: SurpriseTicket | None = None
    state: SurpriseState
    warning: str = ""


class SurpriseReject(BaseModel):
    reason: str = Field(default="", max_length=500)


class SurpriseRejected(BaseModel):
    idea: IdeaView


class SurpriseBoard(BaseModel):
    id: str
    name: str
    median_cost_usd: float | None = None


class SurpriseEstimate(BaseModel):
    cost_usd: float
    boards: list[SurpriseBoard] = []
