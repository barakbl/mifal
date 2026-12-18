"""A tester's review loaded into Refine (docs/design-studio.md, "Published demos")."""

from __future__ import annotations

from pydantic import BaseModel, Field


class ReviewViewport(BaseModel):
    w: int = 0
    h: int = 0


class ReviewComment(BaseModel):
    """One comment of a `mifal-demo-review` file (schema 1). The text comes from anyone with the link: untrusted."""

    id: str = Field(max_length=40)
    screen: str = Field("", max_length=200)
    state: str = Field("", max_length=200)
    viewport: ReviewViewport = Field(default_factory=ReviewViewport)
    #: the studio's selector subset; None for a whole-screen comment
    selector: str | None = Field(None, max_length=300)
    rx: float | None = Field(None, ge=0, le=1)
    ry: float | None = Field(None, ge=0, le=1)
    label: str | None = Field(None, max_length=200)
    text: str = Field("", max_length=2000)
    at: str = ""


class ReviewImport(BaseModel):
    """`POST /issues/{n}/design/reviews/import`: what was loaded, what the feedback agent said and the changes it proposed."""

    id: str
    option: str
    #: the newest version of the option at import time (the one the agent looked at)
    version: str
    #: the version the tester reviewed
    reviewed: str = ""
    rating: int | None = None
    summary: str = ""
    created_at: str = ""
    warnings: list[str] = Field(default_factory=list)
    #: comment ids whose element or screen is not in the newest version
    unresolved: list[str] = Field(default_factory=list)
    comments: list[ReviewComment] = Field(default_factory=list)
    message: str = ""
    #: ids of the changes (`design/changes.json`) proposed from this import
    changes: list[str] = Field(default_factory=list)
    job: str | None = None
    #: the run budget was used up: the file is kept, the agent did not run
    paused: bool = False


class FeedbackRefineRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
