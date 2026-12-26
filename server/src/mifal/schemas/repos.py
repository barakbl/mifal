"""Schemas: repos."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field

from .agents import EnvVarNote
from .board import WorkflowCounts
from .checks import CommandStatus
from .common import ProfileStatus, RepoId
from .coverage import CoverageNotice, PartCommand, PartResult, PendingCheckUpdate
from .runs import PrRef, RunRef, RunSummary
from .runtime import RuntimeStatus
from .workflow import CheckKind


class VerifiedCommand(BaseModel):
    kind: Literal["install", "test", "lint", "typecheck", "build"]
    command: str
    status: CommandStatus = "unverified"
    exit_code: int | None = None
    duration_ms: int | None = None
    output_tail: str = ""  # ≤ 4 KB, redacted
    check_path: str | None = None  # .mifal/checks/<path>; None for install
    confidence: Literal["high", "medium", "low"] = "medium"
    note: str = ""
    #: #797: what the per-part check script reported for each part when it was verified
    parts_result: list[PartResult] = Field(default_factory=list)


class RepoProfile(BaseModel):
    """`.mifal/context/profile.json`: how this repo installs and runs its checks, verified on the base commit."""

    schema_version: Literal[1] = 1
    status: ProfileStatus
    verified_at: str | None = None  # None = bootstrapped, never verified
    base_branch: str | None = None
    base_sha: str | None = None
    setup_files: list[str] = Field(default_factory=list)
    setup_fingerprint: str = ""  # "" = unknown (bootstrapped): the first re-verify check finds it stale
    install: VerifiedCommand | None = None
    commands: dict[CheckKind, VerifiedCommand] = Field(default_factory=dict)
    env: list[EnvVarNote] = Field(default_factory=list)
    explore_run: RunRef | None = None  # the explore run that verified it
    #: #404: a setup change that needed no re-verify (CI flags or lockfile versions only), until the next verify
    setup_note: str = ""
    setup_note_at: str | None = None
    #: #797: part x kind coverage (lint, typecheck, test per part of the repo), `source` repo | baseline | none
    parts: list[PartCommand] = Field(default_factory=list)
    #: #1488: the commit of the base branch whose files `parts` was last compared with ("" = never)
    parts_sha: str = ""
    coverage_notice: CoverageNotice | None = None
    pending_check_updates: list[PendingCheckUpdate] = Field(default_factory=list)


class RepoProfileView(BaseModel):
    profile: RepoProfile | None
    #: setup fingerprint at origin/<base> (last computed) differs from the profile's
    stale: bool = False
    checked_at: str | None = None  # when the fingerprint was last computed
    verifying: bool = False  # an explore run is queued or running
    explore_run: RunRef | None = None  # that run


class ExploreRequest(BaseModel):
    mode: Literal["full", "verify"] = "full"


class KnowledgePrResult(BaseModel):
    pr: PrRef
    items: list[str]  # titles of the team notes added


class EnvCandidate(BaseModel):
    """A name the user may allow for agents and checks (values never leave the server)."""

    name: str
    in_dotenv: bool = False
    in_environ: bool = False
    allowed: bool = False
    suggested: bool = False  # named by the profile's env notes
    purpose: str = ""
    secret: bool = False


RepoState = Literal["ok", "missing", "not_git"]


class RepoCounts(BaseModel):
    backlog: int = 0
    ready: int = 0  # queued (Ready column)
    running: int = 0
    failed: int = 0
    in_review: int = 0  # done with an open PR: always needs_review + merging + merge_failed
    #: #238: the split of `in_review`
    needs_review: int = 0  # will not merge without the owner (no review mark, or merging is off)
    merging: int = 0  # on its way: merging, or it will merge by itself
    merge_failed: int = 0  # the PR's merge stage failed
    done: int = 0
    review: int = 0  # phase 5: waiting in User review


class RepoSummary(BaseModel):
    id: str
    name: str
    path: str
    github: str | None  # owner/repo detected at add time (or set via settings `repo`)
    position: int
    added_at: str
    state: RepoState
    #: human sentence for a non-ok state ("~/dev/bblog no longer exists")
    state_detail: str | None = None
    #: None when the repo is not ok or the runtime is disabled
    runtime: RuntimeStatus | None = None
    counts: RepoCounts = Field(default_factory=RepoCounts)
    #: runs currently queued or running (newest first, at most 5)
    live: list[RunSummary] = Field(default_factory=list)
    #: phase 4: per active workflow
    workflows: list[WorkflowCounts] = Field(default_factory=list)
    #: phase 6: pending knowledge items (nav badge)
    knowledge_pending: int = 0
    #: #238: items of this repo in the attention list (`GET /api/attention`)
    attention: int = 0


class RepoList(BaseModel):
    repos: list[RepoSummary]
    last_repo: str | None = None
    #: running runs across all repos vs the global cap
    running_total: int = 0
    max_concurrent_total: int = 2


class RepoConflict(BaseModel):
    kind: Literal["path", "github"]
    repo_id: str


class PathInspection(BaseModel):
    """`GET /api/fs/inspect?path=`: what adding this path would do."""

    input: str
    path: str  # expanded + resolved
    exists: bool
    is_dir: bool
    is_git: bool
    #: `git rev-parse --show-toplevel` when inside a work tree (may differ from `path`)
    git_root: str | None = None
    github: str | None = None
    suggested_id: str | None = None
    suggested_name: str | None = None
    has_mifal: bool = False
    #: phase-2 per-repo install found (.mifal/.core or the .mifal/mifal launcher): it will be migrated
    conflict: RepoConflict | None = None
    #: why it can't be added as-is (None = addable)
    error: str | None = None


class PathEntry(BaseModel):
    name: str
    path: str  # absolute
    display: str  # with ~ for the home directory
    is_git: bool


class PathCompletion(BaseModel):
    prefix: str
    entries: list[PathEntry]


class AddRepoRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    id: RepoId | None = None
    name: str | None = Field(None, min_length=1, max_length=80)
    explore: bool = True


class AddRepoResult(BaseModel):
    repo: RepoSummary
    explore_run: RunSummary | None = None
    #: what migration/seeding did ("Removed the old .mifal/.core install", ...)
    notes: list[str] = Field(default_factory=list)


class UpdateRepoRequest(BaseModel):
    id: RepoId | None = None  # rename
    name: str | None = Field(None, min_length=1, max_length=80)
    path: str | None = Field(None, min_length=1, max_length=4096)  # relocate
    position: int | None = Field(None, ge=0)


class LastRepoRequest(BaseModel):
    id: RepoId


RepoSummary.model_rebuild()
RepoList.model_rebuild()
AddRepoResult.model_rebuild()
