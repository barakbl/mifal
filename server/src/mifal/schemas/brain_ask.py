"""The brain map's "Ask about this note" chat (docs/brain.md, Ask about this note): one chat per note, kept on disk."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

_QUESTION_MAX = 2000


class BrainAskProposal(BaseModel):
    """A rewrite of the note the agent offers: the whole new text (without frontmatter) and why."""

    body_md: str
    why: str = ""


class BrainAskMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    #: what the answer cost (assistant messages only)
    cost_usd: float | None = None
    proposal: BrainAskProposal | None = None
    #: the proposal went to the pending diff
    proposed: bool = False
    at: str = ""


class BrainAskChat(BaseModel):
    note_id: str
    messages: list[BrainAskMessage] = Field(default_factory=list)
    total_cost_usd: float = 0.0


class BrainAskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=_QUESTION_MAX)


class BrainAskProposeRequest(BaseModel):
    #: the index of the assistant message that holds the proposal
    index: int = Field(ge=0)
