"""Schemas: the retro record of a run."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class RetroRecord(BaseModel):
    """`RunRecord.retro`: the post-run learnings pass (§9)."""

    status: Literal["running", "succeeded", "failed", "skipped"]
    cost_usd: float = 0.0
    items: list[str] = Field(default_factory=list)  # raw brain entry ids created
    error: str | None = None
    #: a failed retro: "transient" (timeout, rate limit, connection: retried once on its own) or "other"
    error_kind: Literal["transient", "other"] | None = None
    attempts: int = 1  # whole retro runs (the automatic retry on a transient error is the second)
    finished_at: str | None = None
