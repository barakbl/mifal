"""Schemas: what a look asks the owner for, and the owner's answer (#1264, docs/challenger.md "Looks")."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel


class LookRequest(BaseModel):
    """One thing the look asks the owner for. `web_page`: one full `https` URL. `budget`: an amount in dollars (at most
    $5, one per look). Code checks both and drops a bad one; the card is kept."""

    kind: str  # web_page | budget
    url: str = ""  # web_page: the whole https URL
    amount_usd: float | None = None  # budget: the maximum of the second look
    why: str = ""


class ChallengeRequestOut(BaseModel):
    id: int
    challenge_id: int
    kind: str
    url: str = ""
    amount_usd: float | None = None
    why: str = ""
    state: str  # open | allowed | denied | failed
    reason: str = ""  # failed: why the page could not be downloaded
    answered_by: str | None = None
    answered_at: str | None = None
    created_at: str = ""


class ChallengeRequestAnswer(BaseModel):
    answer: Literal["allow", "deny"]
