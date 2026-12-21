"""Schemas: fact checks and their runs (#1216, docs/challenger.md)."""

from __future__ import annotations

from pydantic import BaseModel, Field


class FactCheck(BaseModel):
    id: int
    subject_kind: str  # note | challenge
    subject: str
    script: str
    expect_exit: int = 0
    expect_contains: str = ""
    timeout_s: int
    author: str  # challenger | owner
    last_result: str | None = None  # holds | flipped | error | timeout
    last_at: str | None = None
    last_output: str = ""
    files: list[str] = Field(default_factory=list)
    due_at: str | None = None
    created_at: str
    #: #1265: `waiting` until the owner allows this script, `denied` never runs, `approved` runs
    approval: str = "approved"
    proves: str = ""  # one sentence: what the script shows
    answered_by: str | None = None
    answered_at: str | None = None


class FactCheckRun(BaseModel):
    id: int
    at: str
    result: str
    exit_code: int | None = None
    duration_ms: int = 0
    output_tail: str = ""
    commit: str = ""


class FactCheckDetail(FactCheck):
    history: list[FactCheckRun] = Field(default_factory=list)


class FactCheckCreateRequest(BaseModel):
    subject_kind: str = "note"
    subject: str
    script: str
    expect_exit: int = 0
    expect_contains: str = ""
    timeout_s: int = 30
    author: str = "owner"
    files: list[str] = Field(default_factory=list)
    proves: str = ""
