"""Schemas: decisions (issue #621): what the Planner decided, and where the Coder departed from it."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .common import RiskLevel


class Decision(BaseModel):
    """One decision of the plan. The Coder implements it as fixed; a departure goes in its handoff."""

    id: str = ""
    title: str = ""  # one line, e.g. "Retry of POST /issues/batch"
    choice: str = ""
    alternatives: list[str] = Field(default_factory=list)  # 1 to 3 short lines
    reason: str = ""
    risk: RiskLevel = "low"  # high = migration, data loss, security, breaking a public API, large blast radius
    reversible: bool = True
    kind: Literal["product", "technical"] = "technical"  # product = a decision the ticket should have made


class DecisionChange(BaseModel):
    """The Coder's handoff entry: it departed from the decision `id`."""

    id: str
    new_choice: str
    why: str = ""
