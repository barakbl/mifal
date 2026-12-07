"""Schemas: design studio jobs and budget (docs/design-studio.md)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

#: a studio job's lifecycle (docs/design-studio.md)
StudioJobStatus = Literal["running", "succeeded", "failed"]

#: default run budget of a design run, in USD; raisable from the studio
STUDIO_DEFAULT_BUDGET_USD = 10.0


class StudioJob(BaseModel):
    """One short one-shot agent job of a parked design run: a step-like entry with its cost and files."""

    id: str  # "j1"
    kind: str  # what the job is for (set by the studio action that starts it)
    status: StudioJobStatus = "running"
    model: str | None = None
    started_at: str
    ended_at: str | None = None
    duration_ms: int | None = None
    #: while running: the most the job may still cost (reserved against the run budget); then the real cost
    cost_usd: float = 0.0
    cap_usd: float = 0.0
    num_turns: int | None = None
    #: files under `design/jobs/<id>/`
    prompt_file: str | None = None
    output_file: str | None = None
    error: str | None = None
    #: a build / apply / chat job of a demo: which option, and the version it writes (or talks about)
    option: str | None = None
    version: str | None = None


class StudioState(BaseModel):
    """`GET /issues/{n}/design`: what the studio page shows."""

    ticket: str
    seq: int
    status: str
    stage: str  # the node the run is parked at
    budget_usd: float
    spent_usd: float
    remaining_usd: float
    #: the budget is used up: the studio is paused until it is raised
    paused: bool
    jobs: list[StudioJob] = Field(default_factory=list)
    options: list[dict[str, object]] = Field(default_factory=list)
    #: the design issue's title (the feature grill's starting name)
    title: str = ""


class RaiseBudgetRequest(BaseModel):
    #: the new run budget; it can only go up
    budget_usd: float = Field(gt=0, le=1000)


class StartStudioJobRequest(BaseModel):
    kind: str = Field("job", min_length=1, max_length=40, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    prompt: str = Field(min_length=1, max_length=20000)
    system_prompt: str = Field("", max_length=20000)
    model: str | None = None
    #: per-job caps; the budget cap still applies on top
    max_turns: int = Field(8, ge=1, le=40)
    timeout_s: int = Field(300, ge=10, le=1800)
    max_budget_usd: float = Field(1.0, gt=0, le=50)


class BriefState(BaseModel):
    """`GET/PUT /issues/{n}/design/brief` and the answer of approve."""

    markdown: str = ""
    has_ui: bool = True
    #: the saved brief is the one posted on the issue
    approved: bool = False
    comment_url: str | None = None
    #: demos exist: an edit is a change request for the editing stage (ticket 3)
    demos_exist: bool = False


class SaveBriefRequest(BaseModel):
    markdown: str = Field(max_length=40_000)
    has_ui: bool = True


class ApproveBriefRequest(BaseModel):
    markdown: str = Field(max_length=40_000)
    has_ui: bool = True


# -- demos: versions, pins, chat (docs/design-studio.md) -----------------------------------------------------

PinStatus = Literal["open", "resolved", "applied", "lost"]
VersionKind = Literal["build", "apply", "restore"]


class DesignVersion(BaseModel):
    id: str  # "v2"
    kind: VersionKind
    #: the version an apply / restore started from
    from_version: str | None = None
    job: str | None = None
    cost_usd: float = 0.0
    summary: str = ""
    #: brief screens / states the demo does not mark (`data-screen` / `data-state`): shown, not a failure
    warnings: list[str] = Field(default_factory=list)
    created_at: str = ""


class DesignOptionState(BaseModel):
    """`GET /issues/{n}/design/options/{k}`."""

    id: str
    versions: list[DesignVersion] = Field(default_factory=list)
    #: the build / apply job that is running now
    building: StudioJob | None = None
    #: the last build / apply job when it failed (the next one clears it)
    failed: StudioJob | None = None
    #: the approved brief changed since the latest version was made: "Apply brief edit"
    brief_changed: bool = False
    #: chat messages of the latest version that no version applied yet
    pending_messages: int = 0


class Pin(BaseModel):
    id: str
    #: a CSS selector of the tiny subset the pin script writes (`#id`, `tag.class`, `tag:nth-of-type(n)`, joined by ` > `)
    selector: str
    #: where inside the target's box (0..1)
    rx: float = Field(0.5, ge=0, le=1)
    ry: float = Field(0.5, ge=0, le=1)
    text: str = ""
    status: PinStatus = "open"
    #: why it is applied / lost
    reason: str = ""
    carried_from: str | None = None  # "v1/p2"
    created_at: str = ""


class AddPinRequest(BaseModel):
    selector: str = Field(min_length=1, max_length=300)
    rx: float = Field(0.5, ge=0, le=1)
    ry: float = Field(0.5, ge=0, le=1)
    text: str = Field("", max_length=1000)


class PatchPinRequest(BaseModel):
    status: Literal["open", "resolved"] | None = None
    text: str | None = Field(None, max_length=1000)


class ChatMessage(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    text: str
    at: str = ""
    #: the version that applied this message
    applied_in: str | None = None


class SendChatRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class ChatState(BaseModel):
    messages: list[ChatMessage] = Field(default_factory=list)
    #: the budget ran out: the message is kept, the reply was skipped
    paused: bool = False


class ApplyRequest(BaseModel):
    #: the version the changes are for: it must be the latest (otherwise the page is out of date)
    version: str = Field(pattern=r"^v[1-9][0-9]{0,3}$")
    note: str = Field("", max_length=2000)


class RestoreRequest(BaseModel):
    version: str = Field(pattern=r"^v[1-9][0-9]{0,3}$")
