"""Schemas: sandboxed folder browsing (`/api/fs/browse`, `/api/fs/mkdir`, `/api/fs/verdict`)."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class Crumb(BaseModel):
    name: str
    path: str


class FolderRef(BaseModel):
    path: str
    display: str


class Shortcut(BaseModel):
    label: str
    path: str
    kind: Literal["home", "last_repo", "repo_parent", "last_parent"]


class FolderEntry(BaseModel):
    name: str
    path: str
    display: str
    is_git: bool = False
    github: str | None = None
    repo_id: str | None = None  # set when a registered repo lives in this folder


class FolderListing(BaseModel):
    path: str
    display: str
    parent: FolderRef | None = None  # None at the home folder
    breadcrumbs: list[Crumb] = Field(default_factory=list)
    shortcuts: list[Shortcut] = Field(default_factory=list)
    entries: list[FolderEntry] = Field(default_factory=list)
    hidden_count: int = 0  # hidden folders left out (0 when show_hidden is on)


class MkdirRequest(BaseModel):
    parent: str = Field(max_length=4096)
    name: str = Field(max_length=4096)


class MkdirResult(BaseModel):
    path: str
    display: str


FolderVerdictKind = Literal["ready", "empty", "files_no_git", "git_no_remote", "inside_repo", "added"]


class FolderVerdict(BaseModel):
    path: str
    display: str
    verdict: FolderVerdictKind
    is_git: bool = False
    github: str | None = None
    repo_id: str | None = None  # `added`: the registered repo
    repo_name: str | None = None  # `added`: its name
    top: FolderRef | None = None  # `inside_repo`: the top folder of the repository
