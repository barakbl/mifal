"""Schemas: design studio jobs and budget (docs/design-studio.md)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .common import FindingSeverity
from .spec import Requirement
from .studio_finish import FinishPr, Restated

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


class SaveBriefRequest(BaseModel):
    markdown: str = Field(max_length=40_000)
    has_ui: bool = True


class ApproveBriefRequest(BaseModel):
    markdown: str = Field(max_length=40_000)
    has_ui: bool = True


# -- demos: versions, pins, chat (docs/design-studio.md) -----------------------------------------------------

#: The changes list (#610): `proposed` nobody decided yet; `approved` goes into the next Apply (the only status that
#: does); `applied` a version made it; `rejected` turned down with a reason (written into the brief as `Decided:`);
#: `carried` not now: it goes into the dev tickets (not rejected: the dev reviewers may raise it)
PinStatus = Literal["proposed", "approved", "applied", "rejected", "carried"]
#: who raised it: `you` (Request change / pin), `chat` (a suggestion you added), `ui` / `ux` (review findings), `brief` (a brief edit), `tester` (a loaded review)
PinSource = Literal["you", "chat", "ui", "ux", "brief", "tester"]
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


class Pin(BaseModel):
    """One item of the changes list (`Change` in the docs): a request change, a chat suggestion, a review finding."""

    id: str
    #: a CSS selector of the tiny subset the pin script writes (`#id`, `tag.class`, `tag:nth-of-type(n)`, joined by ` > `)
    selector: str = "body"
    #: where inside the target's box (0..1)
    rx: float = Field(0.5, ge=0, le=1)
    ry: float = Field(0.5, ge=0, le=1)
    #: the full text (never cut)
    text: str = ""
    status: PinStatus = "approved"
    #: why it was rejected / carried, or "raised again after v2"
    reason: str = ""
    created_at: str = ""
    source: PinSource = "you"
    severity: FindingSeverity | None = None
    #: where the change is about (a finding names them; "" for a pin on the page)
    screen: str = ""
    state: str = ""
    viewport: str = ""
    theme: str = ""
    #: the review (`r1`) a finding came from, and what the reviewer suggested
    review: str | None = None
    fix: str = ""
    #: the version it was raised on, and the one that applied it
    version: str = ""
    applied_in: str | None = None
    #: the designer said it applied the change but mifal could not verify it in an after-shot (`reason` says why)
    unverified: bool = False
    #: how many times a later review raised the same thing again (the merge step), and their wording
    bumps: int = 0
    notes: list[str] = Field(default_factory=list)
    bring_from: BringFrom | None = None


class SuggestionRef(BaseModel):
    message: str = Field(min_length=1, max_length=20)
    index: int = Field(ge=0, le=20)


class AddPinRequest(BaseModel):
    #: empty only for a chat suggestion that points at no element (it gets no marker on the demo)
    selector: str = Field("", max_length=300)
    rx: float = Field(0.5, ge=0, le=1)
    ry: float = Field(0.5, ge=0, le=1)
    text: str = Field("", max_length=1000)
    bring_from: BringFrom | None = None
    #: where it is about; `chat` makes a `proposed` item from a chat suggestion (the click on Add to changes)
    source: Literal["you", "chat"] = "you"
    screen: str = Field("", max_length=200)
    state: str = Field("", max_length=200)
    viewport: Literal["", "360", "desktop"] = ""
    #: the chat message and suggestion this item came from: a suggestion is added once
    from_suggestion: SuggestionRef | None = None


class PatchPinRequest(BaseModel):
    #: `proposed` holds a change back from Apply, `approved` puts it in (a rejection is a decision, with a reason)
    status: Literal["approved", "proposed"] | None = None
    text: str | None = Field(None, max_length=1000)


class ChatElement(BaseModel):
    """The element the person asked about in the focus view (selector, text and label, where, how it looked)."""

    selector: str = Field(min_length=1, max_length=300)
    text: str = Field("", max_length=200)
    label: str = Field("", max_length=80)
    screen: str = Field("", max_length=200)
    state: str = Field("", max_length=200)
    viewport: Literal["360", "desktop"] = "desktop"
    theme: Literal["light", "dark"] = "light"


class ChatSuggestion(BaseModel):
    """A change the chat agent proposes: shown as one editable line with "Add to changes"; nothing is added without the click."""

    text: str = Field(max_length=1000)
    screen: str = ""
    state: str = ""
    selector: str | None = None
    #: the id of the item the click made (None: not added yet)
    added: str | None = None


class ChatMessage(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    text: str
    at: str = ""
    #: the version that applied this message
    applied_in: str | None = None
    bring_from: BringFrom | None = None
    element: ChatElement | None = None
    suggestions: list[ChatSuggestion] = Field(default_factory=list)


class SendChatRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    bring_from: BringFrom | None = None
    element: ChatElement | None = None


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


# -- screenshots, review and the finish gate (docs/design-studio.md) ------------------------------------------

ShotsStatus = Literal["none", "running", "ok", "unavailable", "failed"]
ReviewStatus = Literal["running", "done", "failed"]


class Shot(BaseModel):
    screen: str  # the brief's name
    state: str = ""
    viewport: str  # "360" | "desktop"
    theme: str  # "light" | "dark"
    #: `<screen>--<state>.png` under `shots/<option>/<version>/<viewport>-<theme>/`
    file: str
    #: the demo showed that screen and state (the hash convention); false: the shot is the page as it opened
    reached: bool = True
    #: why the state was not reached: the URL used, the data-screen / data-state found, console errors
    why: str = ""


class ShotsState(BaseModel):
    """`GET .../versions/{v}/screenshots`."""

    status: ShotsStatus = "none"
    error: str = ""
    shots: list[Shot] = Field(default_factory=list)
    made_at: str = ""
    #: screens / states whose shots did not reach them (a build defect: retake, not a finding)
    unreached: list[dict[str, str]] = Field(default_factory=list)


class ReviewerRef(BaseModel):
    agent: str  # "ui" | "ux"
    job: str | None = None
    status: Literal["running", "succeeded", "failed"] = "running"
    error: str = ""


class ReviewInfo(BaseModel):
    id: str  # "r1"
    version: str
    status: ReviewStatus = "running"
    reviewers: list[ReviewerRef] = Field(default_factory=list)
    started_at: str = ""
    error: str = ""
    #: what each reviewer said about the demo as a whole ({"ui": "..."})
    summaries: dict[str, str] = Field(default_factory=dict)
    #: the shots each reviewer opened, as `<screen> · <viewport>` (a review that opened no desktop shot is run again)
    opened: dict[str, list[str]] = Field(default_factory=dict)
    #: the round's counts: new changes it added, repeats that bumped an existing one, duplicates of a rejected change that
    #: were dropped, applied changes it reopened; and the review before it
    findings: int = 0
    repeats: int = 0
    bumped: int = 0
    dropped: int = 0
    reopened: int = 0
    previous: str | None = None
    #: how the findings were merged with the list: `ai` (the merge job), `fallback` (word overlap: the job failed), ""
    merge: str = ""
    #: mifal's own notes about the demo build (an unreachable screen or state): never findings
    warnings: list[str] = Field(default_factory=list)
    #: #612: the screens this round covered (round 1: all), the earlier round when nothing changed since it, nice-to-haves
    #: dropped after round 1 and findings dropped for naming no shot
    scope: list[str] = Field(default_factory=list)
    nothing_changed: bool = False
    skipped_nice: int = 0
    no_shot: int = 0


class ShotOverrideRequest(BaseModel):
    """`PUT/DELETE .../options/{option}/shot-overrides`: the owner says a state needs no screenshot."""

    screen: str = Field(min_length=1, max_length=200)
    state: str = Field(default="", max_length=200)
    reason: str = Field(default="", max_length=200)


class FinishGate(BaseModel):
    """Whether the design may be finished: every screen approved or not needed, nothing approved waiting, no job running."""

    can_finish: bool = False
    review_version: str | None = None
    blockers: list[str] = Field(default_factory=list)
    #: findings that need no decision and that Finish carries into the tickets
    carried: int = 0
    #: open questions of the brief with no answer (each blocks Finish until answered or set to "Coder decides")
    open_questions: int = 0
    #: states with no screenshot and no override (each is also named in a blocker)
    missing_shots: list[MissingShot] = Field(default_factory=list)
    #: the owner's overrides: "<screen> · <state>" → reason
    overrides: dict[str, str] = Field(default_factory=dict)
    #: #612: screens that are neither approved nor not needed
    unapproved: list[str] = Field(default_factory=list)
    #: #1135: the docs PR as it would be written (WebP), in bytes; None until it is worked out
    docs_bytes: int | None = None
    #: the dark screenshots are left out of the docs PR (the design is too big) and what the dialog says about it
    dark_left_out: bool = False
    docs_notice: str = ""


class ReviewState(BaseModel):
    """`GET .../versions/{v}/review`: the newest review of that version, its findings and the gate."""

    review: ReviewInfo | None = None
    findings: list[Pin] = Field(default_factory=list)
    gate: FinishGate = Field(default_factory=FinishGate)
    shots: ShotsState = Field(default_factory=ShotsState)
    #: the design's setting: a review starts by itself after each Apply
    auto: bool = True


_ACTIONS = {"accept": "approve", "dismiss": "reject", "defer": "carry"}


class DecisionRequest(BaseModel):
    #: the old names (accept / dismiss / defer) are still read
    action: Literal["approve", "reject", "carry", "reopen"]
    #: reject: one line, written into the brief as "Decided: ..."; carry: optional note
    reason: str = Field("", max_length=200)

    @field_validator("action", mode="before")
    @classmethod
    def _old_names(cls, v: Any) -> Any:
        return _ACTIONS.get(v, v)


class BulkDecisionRequest(BaseModel):
    action: Literal["approve", "reject", "carry", "reopen"]
    pin_ids: list[str] = Field(min_length=1, max_length=100)
    reason: str = Field("", max_length=200)

    @field_validator("action", mode="before")
    @classmethod
    def _old_names(cls, v: Any) -> Any:
        return _ACTIONS.get(v, v)


class BulkDecisionResult(BaseModel):
    decided: list[Pin] = Field(default_factory=list)
    #: `{"id": "p3", "error": "..."}` for each finding that could not be decided
    skipped: list[dict[str, str]] = Field(default_factory=list)


# -- finish: docs PR, split editor, tickets (design_finish.py) ---------------------------------------------------


class SplitScreen(BaseModel):
    screen: str = Field(max_length=200)
    state: str = Field("", max_length=200)


FlowKind = Literal["navigate", "open", "back", "queue"]


class FlowEnd(BaseModel):
    #: the name of a screen of the brief (the demo's own slug when the brief has no such screen); "" = any screen
    screen: str = Field("", max_length=200)
    state: str = Field("", max_length=200)


class FlowElement(BaseModel):
    selector: str = Field("", max_length=300)
    label: str = Field("", max_length=200)


class FlowFrom(FlowEnd):
    element: FlowElement = Field(default_factory=FlowElement)


class Flow(BaseModel):
    """One transition of the demo (`flows.json`): clicking `from.element` on `from` leads to `to`."""

    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(min_length=1, max_length=32)
    from_: FlowFrom = Field(alias="from")
    to: FlowEnd
    kind: FlowKind = "navigate"
    #: the scan could not be sure (no browser walk, an unknown screen, a global element): the owner confirms it
    ambiguous: bool = False
    note: str = Field("", max_length=300)


class SplitDraft(BaseModel):
    """One proposed ticket. The editor edits `title` and `body`; the server builds the first body from the brief."""

    key: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    body: str = Field("", max_length=60000)
    #: the keys of the drafts that must finish first
    blocked_by: list[str] = Field(default_factory=list, max_length=20)
    #: the screens and states it covers (for the screenshot list of the body). The one-ticket fallback lists every
    #: screen x state of the brief, so the cap is generous (a 45-state brief failed Finish with a 500 at 30)
    screens: list[SplitScreen] = Field(default_factory=list, max_length=200)
    #: the repo's default development workflow, until the person picks another
    workflow: str | None = None
    start: bool = False
    #: the ids of the transitions of `flows.json` this ticket wires (every transition belongs to exactly one ticket)
    flows: list[str] = Field(default_factory=list, max_length=200)
    #: the ids of the requirements of `spec.json` this ticket owns (every requirement belongs to exactly one ticket)
    requirements: list[str] = Field(default_factory=list, max_length=1000)
    #: owns requirements but no screen (a store, a runner, an agent, an API): the screen and layout checks skip it
    backend: bool = False


class NotRequirement(BaseModel):
    """#1303: a line of the brief the split marked "not a requirement", with its reason. The owner sees it in the Finish
    dialog and can undo it (put `id` back into the `requirements` of the ticket `owner`)."""

    id: str
    text: str = ""
    reason: str = ""
    #: the key of the ticket that would own it again
    owner: str = ""


class SplitProposal(BaseModel):
    """`POST /issues/{n}/design/split/propose`: the tickets mifal proposes from the brief and the demo."""

    tickets: list[SplitDraft]
    umbrella_title: str = ""
    #: `docs/design/<issue>-<slug>/`
    design_path: str
    has_ui: bool = True
    #: the files the docs PR would add (relative to `design_path`)
    files: list[str] = Field(default_factory=list)
    #: the proposal is the deterministic one-ticket fallback (the agent failed or the budget is used up)
    fallback: bool = False
    paused: bool = False
    workflows: list[str] = Field(default_factory=list)
    default_workflow: str | None = None
    #: the workflows among `workflows` whose active version has no Spec review (#940)
    no_spec_review: list[str] = Field(default_factory=list)
    #: the flow map of the demo (empty for a design of one screen) and why it may be incomplete
    flows: list[Flow] = Field(default_factory=list)
    flows_note: str = ""
    #: every item of the brief as a requirement (`spec.json`), each owned by one ticket (`SplitDraft.requirements`)
    requirements: list[Requirement] = Field(default_factory=list)
    #: #1303: screen -> what its Layout leaves out or gets wrong against the facts of the demo (`layout.json`); Finish refuses
    #: while one is open, unless the owner writes a reason for the screen
    layout_problems: dict[str, list[str]] = Field(default_factory=dict)
    #: lines of the brief the split marked "not a requirement" (#1303): shown with their reason; undo = own it again
    not_requirements: list[NotRequirement] = Field(default_factory=list)
    #: what was repaired in the agent's split ("3 joined states split", "2 states had no ticket: added to T5")
    warnings: list[str] = Field(default_factory=list)
    #: criteria that restate a finding the design review decided (#1155): Finish refuses while one is open
    restated: list[Restated] = Field(default_factory=list)
    #: the option and version the proposal was made for (set when it is saved as `split.json`)
    option: str = ""
    version: str | None = None


class FinishTicket(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    body: str = Field("", max_length=60000)
    blocked_by: list[str] = Field(default_factory=list, max_length=20)
    workflow: str | None = None
    start: bool = False
    flows: list[str] = Field(default_factory=list, max_length=200)
    requirements: list[str] = Field(default_factory=list, max_length=1000)
    backend: bool = False


class FinishRequest(BaseModel):
    option: str = Field("a", max_length=32)
    #: the version the person looked at; refused (`not_latest`) when a newer one exists
    version: str | None = Field(None, max_length=8)
    tickets: list[FinishTicket] = Field(min_length=1, max_length=20)  # = design_finish.MAX_TICKETS
    umbrella_title: str | None = Field(None, max_length=200)
    #: open the docs PR (the no-UI path offers it: the brief is kept only when asked)
    docs_pr: bool = True
    #: screen name -> why its Layout may differ from what the demo shows (#1303); the check passes for that screen
    layout_overrides: dict[str, str] = Field(default_factory=dict, max_length=200)


class FinishResultItem(BaseModel):
    key: str
    number: int | None = None
    url: str = ""
    started: bool = False
    error: str | None = None
    warning: str | None = None


class FinishResult(BaseModel):
    pr: FinishPr | None = None
    items: list[FinishResultItem] = Field(default_factory=list)
    umbrella: FinishPr | None = None
    umbrella_error: str | None = None
    notes_written: int = 0
    #: the design run ended (every ticket exists and the PR, when asked for, is open)
    closed: bool = False
    errors: list[str] = Field(default_factory=list)
