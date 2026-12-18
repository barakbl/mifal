"""Publishing a demo version of a design (docs/design-studio.md, "Published demos")."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .publish import PublishState


class DesignPublishRequest(BaseModel):
    """`POST .../design/publish`. `version` is the number (`3`); `v3` is accepted too."""

    option: str = Field(min_length=1, max_length=32)
    version: str = Field(min_length=1, max_length=8)
    mode: Literal["site", "zip"]


class PublishedDemo(BaseModel):
    option: str
    version: str
    url: str | None = None
    state: PublishState
    publish_id: str
    error: str | None = None
    #: an unpublish of this version is running
    removing: bool = False


class PublishedList(BaseModel):
    published: list[PublishedDemo] = Field(default_factory=list)
    #: the public address of the design's folder (`<base_url>/demos/<issue>-<slug>/`); None when the site's address is unknown
    folder_url: str | None = None


class UnpublishResult(BaseModel):
    ids: list[str]
