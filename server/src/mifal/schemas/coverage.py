"""Schemas: per-part check coverage (#797)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

PartKind = Literal["lint", "typecheck", "test"]
PartSource = Literal["repo", "baseline", "none"]


class PartCommand(BaseModel):
    """What one kind of check does for one part of the repo (a folder with its own manifest, or loose scripts)."""

    part: str  # repo-relative folder ("web", "server"; "." for the root)
    language: str  # "TypeScript", "Python", "Go", "Rust", "Shell", ...
    kind: PartKind = "lint"
    command: str = ""  # "" when source is "none"
    confidence: Literal["high", "medium", "low"] = "medium"
    source: PartSource = "repo"
    #: why there is no command / which baseline stands in ("Python: no type checker")
    note: str = ""
    #: loose files part (`scripts/*.py`): the extensions its files have, so the diff decides when to run it
    exts: list[str] = Field(default_factory=list)
    loose: bool = False
    #: #1488: a test command mifal tried once on its own and runs itself, next to the repo's test script
    extra: bool = False
    #: #1488: the part came with this branch's delivery; the base branch has not confirmed it yet
    pending_branch: str = ""


class PartResult(BaseModel):
    """One part of a verify run (what the generated script reported for it)."""

    part: str
    language: str = ""
    status: Literal["pass", "fail", "skipped"] = "pass"
    #: findings the baseline linter reports on the verified commit (probe mode) or in untouched files
    findings: int = 0
    files: int = 0


class PendingCheckUpdate(BaseModel):
    """A check script the owner edited: the new generated text waits for them to accept (an Inbox item)."""

    id: str
    path: str  # .mifal/checks/<path>
    kind: str
    new_text_path: str  # repo-relative file with the new text, under .mifal/context/check-updates/
    diff: str = ""


class CoverageNotice(BaseModel):
    """The one Inbox item about parts without a linter or tests, per explore."""

    id: str
    notes: list[str] = Field(default_factory=list)
    dismissed: bool = False
