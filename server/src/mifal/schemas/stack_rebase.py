"""Schemas: rebase an issue's PR onto the base branch (#1489, docs/api/1489-stack-rebase/openapi.yaml)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class RebaseCommit(BaseModel):
    sha: str
    subject: str


class StackRebasePreview(BaseModel):
    """What a rebase would do: `carried_from_merged` drops the commits of a merged blocker, `blocker_not_merged` drops
    commits of a ticket that has not merged, `nothing_carried` is a plain rebase (it may change nothing)."""

    case: Literal["carried_from_merged", "blocker_not_merged", "nothing_carried"]
    blocker: int | None = None
    base: str
    branch: str
    dropped: list[RebaseCommit] = Field(default_factory=list)
    kept: list[RebaseCommit] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class StackRebaseResult(StackRebasePreview):
    changed: bool
    head: str
    kept_ref: str | None = None
    resumed_seq: int | None = None
