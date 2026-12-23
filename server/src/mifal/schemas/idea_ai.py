"""Schemas: the AI tools of an idea (#1145): Grill me, Review, Chat and Ask. Each call starts with a click and carries its cost."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .chat import GRILL_TOTAL_MAX, GrillAnswer, GrillQuestionsResponse, GrillRound

GrillDepth = Literal["quick", "normal", "deep"]
_Level = Literal["low", "medium", "high"]
IdeaFindingKind = Literal["overlap", "code", "missing"]
_TargetKind = Literal["ticket", "idea", "brain"]


class AiEstimates(BaseModel):
    """What a click is expected to cost (USD), shown before it runs. There is no cap: the real cost is shown after."""

    grill_quick: float
    grill_normal: float
    grill_deep: float
    review: float
    chat: float
    ask: float
    questions: dict[str, int] = {}  # per depth: about how many questions


class IdeaGrillQuestionsReq(BaseModel):
    depth: GrillDepth = "normal"
    rounds: list[GrillRound] = Field(default_factory=list, max_length=7)


class IdeaGrillQuestionsRes(GrillQuestionsResponse):
    cost_usd: float = 0.0


class IdeaGrillFinishReq(BaseModel):
    depth: GrillDepth = "normal"
    answers: list[GrillAnswer] = Field(max_length=GRILL_TOTAL_MAX)
    open_questions: list[str] = Field(default_factory=list, max_length=GRILL_TOTAL_MAX)
    base_version: int = Field(default=0, ge=0)  # the brief version the questions began on; a newer brief is a 409


class IdeaGrillFinishRes(BaseModel):
    brief_version: int | None = None  # None: the brief did not change
    previous_version: int | None = None
    changes: list[str] = []
    summary: str = ""
    cost_usd: float = 0.0


class IdeaReviewScore(BaseModel):
    level: _Level = "medium"
    why: str = ""


class IdeaReviewTarget(BaseModel):
    kind: _TargetKind
    ref: str
    label: str = ""


class IdeaReviewFinding(BaseModel):
    id: str
    kind: IdeaFindingKind
    title: str
    body: str = ""
    target: IdeaReviewTarget | None = None


class IdeaReview(BaseModel):
    value: IdeaReviewScore
    effort: IdeaReviewScore
    risk: IdeaReviewScore
    findings: list[IdeaReviewFinding] = []
    cost_usd: float = 0.0
    created_at: str = ""
    applied_version: int | None = None
    applied_ids: list[str] = []


class IdeaReviewApply(BaseModel):
    finding_ids: list[str] = Field(min_length=1, max_length=50)


class IdeaChatSend(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class IdeaChatProposal(BaseModel):
    id: int  # the id of the message that carries it
    section: str
    before: str
    after: str
    state: Literal["pending", "accepted", "rejected"] = "pending"
    version: int | None = None  # the brief version an accepted edit made


class IdeaChatMessage(BaseModel):
    id: int
    role: Literal["user", "assistant", "system"]
    text: str
    cost_usd: float = 0.0
    proposal: IdeaChatProposal | None = None
    created_at: str


class IdeaChatState(BaseModel):
    messages: list[IdeaChatMessage] = []
    total_cost_usd: float = 0.0
    examples: list[str] = []


class IdeaAskReq(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class IdeaAskChip(BaseModel):
    id: int
    title: str
    tags: list[str] = []  # the chip is a small note in the color of the first tag (#1304)


class IdeaAskRes(BaseModel):
    answer: str
    ideas: list[IdeaAskChip] = []
    cost_usd: float = 0.0
