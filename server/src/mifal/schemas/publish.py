"""Schemas: the publish workflow (docs/publish.md): the repo's publish settings and the API bodies."""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

#: a relative path of plain segments: no `..`, no leading `/`, no backslash
RELATIVE_PATH_PATTERN = r"^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$"

PublishMode = Literal["site", "download"]
PublishState = Literal["publishing", "live", "failed", "removed"]


def check_relative_path(value: str) -> str:
    """The path with no empty or `.` / `..` segment; ValueError otherwise (a 422 in the API)."""
    if not re.fullmatch(RELATIVE_PATH_PATTERN, value) or any(seg in (".", "..") for seg in value.split("/")):
        raise ValueError("must be a relative path of plain segments (no '..', no leading '/', no backslash)")
    return value


class PublishSettings(BaseModel):
    """`runtime.publish:` of <repo>/.mifal/config.yaml."""

    mode: PublishMode = "site"
    dir: str = Field("public", max_length=200)
    base_url: str | None = Field(None, max_length=300, pattern=r"^https?://\S+$")

    @field_validator("dir")
    @classmethod
    def _dir(cls, v: str) -> str:
        return check_relative_path(v)


class PublishFilesRequest(BaseModel):
    """`POST /publish`."""

    target: str = Field(min_length=1, max_length=200)
    files_from: str | None = Field(None, min_length=1, max_length=1000)  # not needed to unpublish
    title: str | None = Field(None, max_length=200)
    remove: bool = False

    @field_validator("target")
    @classmethod
    def _target(cls, v: str) -> str:
        return check_relative_path(v)

    @model_validator(mode="after")
    def _files(self) -> "PublishFilesRequest":
        if not self.remove and not self.files_from:
            raise ValueError("files_from is required to publish")
        return self


class PublishUploadFile(BaseModel):
    path: str = Field(min_length=1, max_length=1000)
    data_b64: str


class PublishUploadRequest(BaseModel):
    """`POST /publish/upload`: the files themselves (base64), for a client that has no server-side folder."""

    target: str = Field(min_length=1, max_length=200)
    title: str | None = Field(None, max_length=200)
    files: list[PublishUploadFile] = Field(min_length=1, max_length=2000)

    @field_validator("target")
    @classmethod
    def _target(cls, v: str) -> str:
        return check_relative_path(v)


class PublishCreated(BaseModel):
    id: str
    issue: int
    target: str
    url: str | None = None


class PublishItem(BaseModel):
    id: str
    target: str
    issue: int | None = None
    state: PublishState
    url: str | None = None
    remove: bool = False
    created_at: str


class PublishList(BaseModel):
    publishes: list[PublishItem] = Field(default_factory=list)


class PublishSettingsView(BaseModel):
    """`GET /publish/settings`: the settings, what they come to, and why it is a download."""

    settings: PublishSettings
    effective_mode: PublishMode
    reason: str | None = None


class PublishZipRequest(BaseModel):
    files_from: str = Field(min_length=1, max_length=1000)
    name: str = Field("publish", min_length=1, max_length=100, pattern=r"^[A-Za-z0-9._-]+$")


class PublishReportRequest(BaseModel):
    """`POST /publish/report`: a chat message as one HTML page; `publish` false returns the file."""

    title: str = Field(min_length=1, max_length=200)
    markdown: str = Field(min_length=1, max_length=200_000)
    publish: bool = False


class ShotsInfo(BaseModel):
    """`GET /issues/{n}/shots`: whether the ticket has built shots to publish (docs/publish.md)."""

    available: bool
    count: int = 0
    folder: str | None = None
    target: str
