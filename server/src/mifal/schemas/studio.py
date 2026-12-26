"""Schemas: design studio jobs and budget (docs/design-studio.md)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .studio_split import Flow, SplitDraft, SplitScreen  # noqa: F401 - re-exported for `.studio.X`
from .studio_assumptions import Assumption

#: a studio job's lifecycle (docs/design-studio.md)
StudioJobStatus = Literal["running", "succeeded", "failed"]

#: default run budget of a design run, in USD; raisable from the studio
STUDIO_DEFAULT_BUDGET_USD = 10.0

#: where a running build / apply job is (#663): shown by the studio's `Working` box
StudioJobPhase = Literal["starting", "working", "selfcheck", "screenshots", "done", "failed"]


class StudioJob(BaseModel):
    """One short one-shot agent job of a parked design run: a step-like entry with its cost and files."""

    id: str  # "j1"
    kind: str  # what the job is for (set by the studio action that starts it)
    status: StudioJobStatus = "running"
    model: str | None = None
    effort: str | None = None  # the effort the job ran at (None: the model's own)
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
    #: #663: what the job is doing now, since when, and when its trace last grew (read time: not stored)
    phase: StudioJobPhase = "starting"
    phase_at: str | None = None
    last_activity_at: str | None = None
    #: apply: how many changes were sent
    applying: int | None = None
    #: the self-check's settled outcome of each item it looked at: `{id, outcome, unverified, reason}`
    selfcheck: list[dict[str, object]] = Field(default_factory=list)
    #: usual duration of this kind of job in seconds, `[low, high]`; None without history (read time: not stored)
    typical_s: list[int] | None = None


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
    #: the design issue's body (the feature grill's starting text), cut at 60,000 characters
    body: str = ""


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
    #: #1501: the open questions that ask for a modal or a full window: the coder may not decide them
    surface_questions: list[str] = Field(default_factory=list)
    #: #1501: what the designer answered (the picked option's demo): a suggestion for a question the owner must answer
    designer_answers: dict[str, str] = Field(default_factory=dict)


class SaveBriefRequest(BaseModel):
    markdown: str = Field(max_length=40_000)
    has_ui: bool = True


class ApproveBriefRequest(BaseModel):
    markdown: str = Field(max_length=40_000)
    has_ui: bool = True


# -- demos: versions, pins, chat (docs/design-studio.md) -----------------------------------------------------

VersionKind = Literal["build", "apply", "restore"]


class MissingShot(BaseModel):
    """A state of the brief that no screenshot shows (and that nobody overrode)."""

    screen: str
    state: str = ""
    why: str = ""


class DesignVersion(BaseModel):
    id: str  # "v2"
    kind: VersionKind
    #: the version an apply / restore started from
    from_version: str | None = None
    job: str | None = None
    cost_usd: float = 0.0
    summary: str = ""
    #: #664: the states the screenshot pass could not reach (overrides aside), and whether it ran at all
    unreached: list[MissingShot] = Field(default_factory=list)
    shots_checked: bool = False
    created_at: str = ""


class BringFrom(BaseModel):
    """Bring an idea over from another option: its files are shown to the agent as a read-only reference."""

    option: str = Field(min_length=1, max_length=32)
    #: default: its latest version
    version: str | None = Field(None, pattern=r"^v[1-9][0-9]{0,3}$")


class DirectionDraft(BaseModel):
    """One option's distinct direction (a name and a sentence); editable before building."""

    name: str = Field(min_length=1, max_length=60)
    direction: str = Field("", max_length=600)


class DirectionsRequest(BaseModel):
    count: int = Field(2, ge=1, le=3)


class DirectionsProposal(BaseModel):
    options: list[DirectionDraft] = Field(default_factory=list)


class StartOptionsRequest(BaseModel):
    options: list[DirectionDraft] = Field(min_length=1, max_length=3)


class PlannedOption(BaseModel):
    id: str
    name: str = ""
    direction: str = ""
    #: 1 = the first round; a rebuild starts the next
    round: int = 1


class OptionsRound(BaseModel):
    n: int
    options: list[PlannedOption] = Field(default_factory=list)
    brief_sha: str = ""


class OptionsPlan(BaseModel):
    """`GET /issues/{n}/design/options`: the rounds of options (the last one is active) and the picked option."""

    rounds: list[OptionsRound] = Field(default_factory=list)
    #: the active round's number (0 when nothing was planned yet)
    current: int = 0
    picked: str | None = None
    #: the approved brief is not the one the active round was built from
    brief_changed: bool = False
    #: the most one option's build may cost (mirrors design_build.BUILD_LIMITS)
    build_cap_usd: float = 5.0


class DesignOptionState(BaseModel):
    """`GET /issues/{n}/design/options/{k}`."""

    id: str
    name: str = ""
    direction: str = ""
    round: int = 1
    #: the option belongs to an earlier round: viewable, not editable
    archived: bool = False
    picked: bool = False
    versions: list[DesignVersion] = Field(default_factory=list)
    #: the build / apply job that is running now
    building: StudioJob | None = None
    #: a job of the option is running or still ending (self-check): no second build starts
    finishing: bool = False
    #: the last build / apply job when it failed (the next one clears it)
    failed: StudioJob | None = None
    #: the approved brief changed since the latest version was made: "Apply brief edit"
    brief_changed: bool = False
    #: chat messages of the latest version that no version applied yet
    pending_messages: int = 0
    #: changes of the list that are `approved`: what "Apply changes" sends
    approved: int = 0
    #: what the designer assumed about the product's rules, and the owner's answers (#1414)
    assumptions: list[Assumption] = Field(default_factory=list)
