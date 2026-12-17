"""Schemas: "Add repo" server side (#1019): GitHub account access, file review, the create/clone job."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class GitHubOwners(BaseModel):
    """Who a new repo can belong to: the signed-in user first, then their organisations."""

    user: str
    owners: list[str]


class NameFree(BaseModel):
    owner: str
    name: str
    free: bool


class GitHubRepoItem(BaseModel):
    full_name: str
    owner: str
    name: str
    private: bool = False
    description: str | None = None
    pushed_at: str | None = None
    #: the id of the registered repo with this GitHub name, else None
    repo_id: str | None = None
    already_added: bool = False


class GitHubRepoList(BaseModel):
    query: str
    repos: list[GitHubRepoItem]


class ParseRefRequest(BaseModel):
    text: str = Field(max_length=2000)


class ParsedRef(BaseModel):
    owner: str
    name: str
    full_name: str
    repo_id: str | None = None
    already_added: bool = False


class ReviewRequest(BaseModel):
    folder: str = Field(min_length=1, max_length=4096)
    visibility: Literal["private", "public"] = "private"


class ReviewFile(BaseModel):
    path: str
    size: int
    secret: bool = False
    #: why the file looks like a secret ("private key file", "token in the text"); never the secret itself
    reason: str | None = None
    big: bool = False


class ReviewResult(BaseModel):
    folder: str
    visibility: Literal["private", "public"]
    files: list[ReviewFile]
    secret_count: int
    big_count: int
    #: "none" | "normal" (flagged files) | "strong" (flagged files in a public repo)
    warning: Literal["none", "normal", "strong"]
    total: int = 0
    #: `files` holds flagged files first and is cut at a limit; `total` is the real count
    truncated: bool = False


class IgnoreRequest(BaseModel):
    folder: str = Field(min_length=1, max_length=4096)
    paths: list[str] = Field(min_length=1, max_length=2000)


class IgnoreResult(BaseModel):
    added: list[str]
    already: list[str]


JobKind = Literal["create", "clone"]
JobStepId = Literal["folder", "git_init", "starter_files", "gh_repo_create", "commit", "push", "clone", "add"]
JobStepStatus = Literal["pending", "running", "done", "failed"]
JobStatus = Literal["running", "failed", "interrupted", "done"]


class AddJobRequest(BaseModel):
    kind: JobKind
    folder: str = Field(min_length=1, max_length=4096)
    #: create: the GitHub owner and repo name
    owner: str = Field("", max_length=100)
    name: str = Field("", max_length=100)
    visibility: Literal["private", "public"] = "private"
    description: str = Field("", max_length=350)
    #: clone: `owner/name` or a GitHub URL
    source: str = Field("", max_length=2000)
    #: seed a design workflow in the new repo (create only)
    seed_design: bool = False


class AddJobStep(BaseModel):
    id: JobStepId
    status: JobStepStatus = "pending"
    error: str | None = None


class AddJob(BaseModel):
    id: str
    kind: JobKind
    folder: str
    display: str
    github: str | None = None
    visibility: Literal["private", "public"] = "private"
    steps: list[AddJobStep]
    status: JobStatus
    repo_id: str | None = None
    #: the step that failed (or was interrupted), when there is one
    failed_step: JobStepId | None = None
    error: str | None = None
    updated_at: str


class AddJobList(BaseModel):
    jobs: list[AddJob]


class AddOptions(BaseModel):
    """What the dialog needs to decide what to offer."""

    design_available: bool
    owner: str = ""
    visibility: Literal["private", "public"] = "private"
    parent: str = ""
