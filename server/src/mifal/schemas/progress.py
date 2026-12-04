"""Schemas: live progress of a test step (#303)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class StepProgressData(BaseModel):
    """#303: the live state of a running test step: waiting for a check slot, or running with the counts the test
    runner reports in `MIFAL_PROGRESS_FILE`. Kept in memory, never written to `run.json` or `events.jsonl`."""

    state: Literal["waiting", "running"] = "running"
    ahead: int | None = None  # waiting: checks of this mifal waiting before this one
    phase: str | None = None  # "server tests"
    total: int | None = None
    done: int = 0
    failed: int = 0
    current: str | None = None
    failures: list[str] = Field(default_factory=list)
    updated_at: str | None = None
    has_counts: bool = False  # False: the runner reports nothing; the page shows the time bar
    running_since: str | None = None  # when the slot was taken (waiting time left out)
    last_move_at: str | None = None  # when `done` or `failed` last changed
