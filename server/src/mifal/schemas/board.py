"""Schemas: board."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field

from .agents import Risk
from .autonomy import Autonomy
from .chat import PremortemSave
from .step_time import StepTimeView
from .common import BoardColumn, MAX_BATCH_TASKS, MAX_NEW_ISSUE_BODY, MAX_NEW_ISSUE_TITLE, ProdVerifyMode, ReviewKind, RunKind, RunStatus, StepStatus, ValidationIssue, Verdict, WorkflowId
from .merge import BaseHealth, MergeOutcomeKind
from .progress import StepProgressData
from .risk import EffectiveRisk
from .runs import ExpectedCard, PrRef, RunError, RunSummary
from .runtime import RuntimeStatus
from .triage import TriageSuggestion
from .inspector import CardSuggestion
from .stack import FinalPr, StackHold, SubTicket
from .ticket_ok import WrittenBy
from .workflow import WorkflowGraph, WorkflowMeta, WorkflowVersionInfo


class BranchStatus(BaseModel):
    node_id: str
    name: str
    status: StepStatus
    verdict: Verdict | None = None


class CardReview(BaseModel):
    """Phase 5: the User review a card waits at (or was just answered at: run queued again)."""

    step_id: str
    node_name: str
    kind: ReviewKind
    since: str | None  # when the run started waiting
    questions: int = 0
    answered: bool = False  # answered, waiting for the run to continue ("Resuming…")
    comment_url: str | None = None  # the GitHub review comment ("Reply on GitHub instead")
    reasons: list[str] = Field(default_factory=list)  # kind not_done (#710): why the run looks unfinished
    coder_says: str = ""  # kind no_change (#1243): the Coder's own reason for changing nothing
    nothing_fixed: bool = False  # kind not_done (#740): signals 3-4 ("nothing was fixed"), else "may be missing"
    net_first: str | None = None  # kind questions: the summary of the Net first step that failed before the Planner asked


class CardRun(BaseModel):
    ticket: str
    seq: int
    kind: RunKind
    status: RunStatus
    current: list[str] = Field(default_factory=list)  # node names
    started_at: str | None = None
    duration_ms: int | None = None
    cost_usd: float = 0.0
    attempt_label: str | None = None  # "try 2/3"
    ci: str | None = None  # #393: "Waiting for CI, 3 of 8" while a GitHub CI step runs
    branches: list[BranchStatus] = Field(default_factory=list)
    error: RunError | None = None
    pr: PrRef | None = None
    risk: Risk | None = None  # phase 5
    risk_effective: EffectiveRisk | None = None  # the stricter of the Planner's and the diff's, with the reason
    review: CardReview | None = None  # phase 5
    waited_ms: int = 0  # phase 5: excluded from live elapsed time (started_at → now − waited_ms)
    #: phase 5: research step running: "Research 4/6" (agents finished / total)
    research: tuple[int, int] | None = None
    #: stacked umbrellas: the sub-ticket this run is stacked on; `stack_hold` = paused ("Blocker #N failed")
    stack_on: int | None = None
    stack_hold: StackHold | None = None
    progress: StepProgressData | None = None  # #303: a running test step's live state
    step_time: StepTimeView | None = None  # #1405: the limit of the long step, with its extensions


class CardSandbox(BaseModel):
    """The sandbox stage of a card's verify run (docs/sandbox.md): the board shows where it is and why it waits."""

    name: str
    phase: Literal["up", "smoke", "down", "done"] = "up"
    hold: Literal["smoke_failed", "cannot_start", "crash"] | None = None
    result: Literal["passed", "failed", "cannot_start"] | None = None
    reason: str = ""
    without_sandbox: bool = False


class CardVerify(BaseModel):
    """The card's Prod verify run (docs/prod.md): where it is, the release and the prod link."""

    seq: int
    status: RunStatus
    phase: Literal["sandbox", "deploy", "smoke", "outcome"] = "deploy"
    sandbox: CardSandbox | None = None
    awaiting_approval: bool = False
    held: bool = False
    release: str = ""
    url: str = ""
    sha: str = ""
    error: RunError | None = None
    #: the failure policy (docs/prod.md): what was done to prod, the revert PR and the fix run
    toggle: str | None = None
    recovery: str | None = None
    rolled_back_to: str | None = None
    revert_pr: int | None = None
    fix_seq: int | None = None
    #: Deploy all merged: what a waiting card waits for, the other tickets of its deploy and "Live since ..."
    wait_for: str = ""
    deploy_tickets: list[int] = Field(default_factory=list)
    live_note: str = ""


class BlockerRef(BaseModel):
    """An open issue blocking another one (GitHub "blocked by"; may live in another repo)."""

    repo: str  # owner/name
    number: int
    state: Literal["open", "closed"] = "open"
    url: str = ""
    title: str = ""


class CardAutonomous(BaseModel):
    """The card of an open autonomous umbrella (#1535): its promises, whether it waits for the owner, and its own run (its page)."""

    promises_met: int | None = None  # None before the contract is locked
    promises_total: int | None = None
    your_turn: bool = False
    #: #1571: the umbrella is in Backlog: nothing new starts until it moves to Ready
    on_hold: bool = False
    run_seq: int | None = None


class CardLane(BaseModel):
    """#1582: this ticket is a step of a lane; the lane's ticket builds it and this one never runs by itself."""

    ticket: int
    step: int
    steps: int


class BoardCard(BaseModel):
    number: int
    title: str
    url: str
    state: Literal["open", "closed"]
    labels: list[str]
    author: str | None
    #: another author than the owner wrote it (docs/security.md); None for the owner's own tickets
    written_by: WrittenBy | None = None
    #: its start label is on, but another author wrote it and the owner has not said OK yet (it does not start by itself)
    awaiting_ok: bool = False
    assignees: list[str]
    created_at: str
    updated_at: str
    column: str  # BoardColumn.id
    queue_pos: float | None = None
    #: a flaky-test fix: sorted after every other Ready card (docs/flaky-tests.md)
    low_priority: bool = False
    run: CardRun | None = None
    #: issue #832: the ticket's own Coder model family (sonnet | opus) and effort; None = Default (the card shows no chip)
    model_override: str | None = None
    effort_override: str | None = None
    feedback_pending: bool = False
    #: phase 4: the claiming workflow (None = unclaimed); `needs_workflow`: bare trigger label, no workflow chosen
    workflow_id: str | None = None
    needs_workflow: bool = False
    #: dependencies: the open issues blocking this one, and whether its queued run is being held back by them
    blocked_by: list[BlockerRef] = Field(default_factory=list)
    blocked_waiting: bool = False
    #: issue #206: open tickets in flight that overlap this one (the "overlaps #N" badge)
    overlaps: list[int] = Field(default_factory=list)
    #: A is blocked by B and B by A (both open): neither can ever start
    dependency_loop: bool = False
    #: merge manager: the task has a PR; `merge_reviewed` = a person marked it reviewed
    merge_reviewed: bool = False
    #: last merge-manager outcome for this card's PR (None = never run)
    merge_state: MergeOutcomeKind | None = None
    #: why the merge stage failed or what it is doing (the stage record's detail); None when there is no stage record
    merge_detail: str | None = None
    #: the merge line (docs/merge-stage.md): what the card's turn is doing (`queued`, `rebase`, `resolve`, `tests`, `fix`,
    #: `push`, `ci`, `merging`, `deploy`, `verify`, `paused`, `stepped_aside`), since when, its place in the line
    #: (1 = in turn) and the issue just ahead of it. None when the card is not in a line.
    merge_step: str | None = None
    merge_step_started_at: str | None = None
    merge_line_pos: int | None = None
    merge_line_after: int | None = None
    #: how each finished step of the card's merge stage ended (`done`, `skipped`, `failed`), by steps-row id (`rebase`,
    #: `tests`, `ci`, `merge`, `verify`); None when there is no stage record
    merge_steps: dict[str, str] | None = None
    #: the merge waits for the owner's approval of high-risk decisions (autonomy 3, issue #622); `merge_detail` says how many
    merge_held: bool = False
    #: the Merge column's group (docs/merge-stage.md): `line` (waits for or holds the turn), `blocked` ("Can't merge yet",
    #: with `merge_gate`, the short reason) or `merged`. None outside the Merge column.
    merge_group: Literal["line", "blocked", "merged"] | None = None
    merge_gate: str | None = None
    #: "Adds 34 s of tests": the test time the PR adds over the repo's budget (docs/ci.md); None when it did not warn
    test_time_note: str | None = None
    #: a failed stage's one-line summary (<= 140 chars, docs/merge-stage.md); None when the stage has not failed
    merge_summary: str | None = None
    #: the run that owns the card's merge stage (a failed card opens it at its Merge section)
    merge_run_seq: int | None = None
    #: the card's Prod verify run (after the merge), None when it has none
    verify: CardVerify | None = None
    #: umbrellas: the issue has sub-issues; `tracking` = its sub-tickets were queued by Ready; `sub_done` / `sub_total`
    #: count its closed and all sub-tickets
    umbrella: bool = False
    tracking: bool = False
    sub_done: int = 0
    sub_total: int = 0
    #: stacked umbrellas UI: the sub-ticket issue's umbrella and `mifal:no-stack`; for an umbrella its sub-tickets in
    #: issue order, whether stacking is on for it (None = not an umbrella) and the first stack hold among them
    parent: int | None = None
    no_stack: bool = False
    sub_tickets: list[SubTicket] = Field(default_factory=list)
    stack_enabled: bool | None = None
    stack_hold: StackHold | None = None
    #: #1489: an open sub-ticket PR that still carries the commits of this merged blocker (the card offers "Rebase onto main")
    carried_from: int | None = None
    #: umbrellas: the umbrella inspector suggested pausing or re-planning this ticket and the owner has not decided yet
    inspector_suggestion: CardSuggestion | None = None
    #: run as one: "integrated" on an umbrella that runs on `mifal/umbrella-N` and on its sub-tickets, "separate" on an
    #: umbrella that does not, None elsewhere; the umbrella's phase ("subs", "checks", "merging", ...) and its branch
    umbrella_mode: Literal["separate", "integrated"] | None = None
    umbrella_phase: str | None = None
    #: only on the card of an open autonomous umbrella
    autonomous: CardAutonomous | None = None
    umbrella_branch: str | None = None
    #: a step of a lane (once the lane's ticket is open), else None
    lane: CardLane | None = None
    #: run as one, once the final PR exists: the PR, and how many sub-tickets are in the branch (`branch_total` = all of them)
    final_pr: FinalPr | None = None
    branch_done: int | None = None
    branch_total: int | None = None


class Board(BaseModel):
    repo: str | None
    #: phase 4: the workflow this board belongs to, and its active version
    workflow: str | None = None
    workflow_version: int | None = None
    columns: list[BoardColumn]
    cards: list[BoardCard]
    runtime: RuntimeStatus
    #: where the tests run (#852): "ci" = no Tests node column (guard tests only), and the card shows the CI-merge stage line
    tests_in: Literal["local", "ci"] = "local"
    #: only in the answer to a move: what it did besides moving the card ("Queued 3 of 5 sub-tickets")
    notice: str | None = None
    synced_at: str | None = None
    #: the merge manager is on (GlobalSettings.merge_manager)
    merge_enabled: bool = False
    #: the workflow has a Prod verify node (columns Deploying and Verifying) and the board's autonomy setting
    prod_verify: bool = False
    prod_verify_mode: ProdVerifyMode = "off"
    #: the global "Pause all deploys" switch
    deploys_paused: bool = False
    #: tests quarantined for over 7 days (docs/flaky-tests.md): the board shows a warning
    quarantine_overdue: int = 0
    #: the base branch's checks, while the merge manager is on (None until they were read)
    base_health: "BaseHealth | None" = None
    #: #359: the repo's volume has less free space than the limit, so nothing starts (None when space is fine)
    disk: "DiskBanner | None" = None
    #: how long the last merge turns of this repo took (seconds, oldest first; start to merge, or to the end of Prod
    #: verify): the ETA of the merge line
    merge_turn_seconds: list[float] = Field(default_factory=list)


class DiskBanner(BaseModel):
    free_gb: float
    need_gb: int
    reason: str


class IssueComment(BaseModel):
    author: str | None
    body: str
    created_at: str


class IssueDetail(BaseModel):
    number: int
    title: str
    body: str
    url: str
    state: Literal["open", "closed"]
    labels: list[str]
    author: str | None
    written_by: WrittenBy | None = None
    assignees: list[str]
    created_at: str
    updated_at: str
    comments: list[IssueComment] = Field(default_factory=list)
    runs: list[RunSummary] = Field(default_factory=list)
    blocked_by: list[BlockerRef] = Field(default_factory=list)  # open blockers only
    #: umbrellas (toggle on): the issue is one, its sub-tickets, whether stacking is on for it, and the link to the
    #: closing summary comment (None when it has none, or the issue came from the cache)
    umbrella: bool = False
    parent: int | None = None
    no_stack: bool = False
    stack_enabled: bool | None = None
    sub_tickets: list[SubTicket] = Field(default_factory=list)
    summary_url: str | None = None
    merge_summary: str | None = None  # the one-line summary of a failed merge stage (see BoardCard)


class WorkflowCounts(BaseModel):
    """Board counts of one workflow (claimed issues only, plus `backlog` = what its Backlog column shows)."""

    workflow: str
    name: str
    type: str
    active_version: int | None
    backlog: int = 0
    ready: int = 0
    running: int = 0
    failed: int = 0
    in_review: int = 0
    needs_review: int = 0
    merging: int = 0
    merge_failed: int = 0
    done: int = 0
    review: int = 0  # phase 5: waiting in User review


class WorkflowSummary(BaseModel):
    meta: WorkflowMeta
    latest_version: int | None  # None = no version yet (empty start, not yet published)
    has_draft: bool
    draft_updated_at: str | None = None
    node_count: int  # of the latest version (or the draft when there is no version)
    counts: WorkflowCounts
    #: activation problems of the active version (e.g. a check file deleted since); [] when fine or inactive
    issues: list[ValidationIssue] = Field(default_factory=list)


class WorkflowDetail(WorkflowSummary):
    versions: list[WorkflowVersionInfo]  # ascending
    draft: WorkflowGraph | None = None
    #: graph of the latest version (what the editor shows when there is no draft)
    latest: WorkflowGraph | None = None
    import_skipped: list[str] = Field(default_factory=list)


ToggleMode = Literal["auto", "yes", "no"]


class CreateIssueRequest(BaseModel):
    """`POST /issues` body: a new GitHub issue from the board's "New ticket" dialog."""

    title: str = Field(min_length=1, max_length=MAX_NEW_ISSUE_TITLE)
    body: str = Field("", max_length=MAX_NEW_ISSUE_BODY)
    #: True: claim it for `workflow` and queue a run (lands in Ready); False: leave it in the Backlog
    start: bool = False
    workflow: WorkflowId | None = None  # the board it is created from (default: the first active workflow)
    #: "Behind a toggle": auto = the planner decides; yes / no override it (kept as a `mifal:toggle:*` label)
    toggle: ToggleMode = "auto"
    #: issue #622: the autonomy level of the ticket (3 decide for me, 2 ask when it matters, 1 ask me everything);
    #: None = the board default
    autonomy: Autonomy | None = None
    #: the Premortem risks the person added to the draft (stored in `premortem_risks`, docs/skills.md)
    premortem: PremortemSave | None = None


class NewTask(BaseModel):
    """One task of a batch: `key` is the client's id for it, `blocked_by` lists the keys of tasks that must finish first."""

    key: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=MAX_NEW_ISSUE_TITLE)
    body: str = Field("", max_length=MAX_NEW_ISSUE_BODY)
    blocked_by: list[str] = Field(default_factory=list, max_length=20)
    #: existing issues that block it (a design's tickets are blocked by the design issue)
    blocked_by_issues: list[int] = Field(default_factory=list, max_length=21)
    #: per-task overrides of the request's `workflow` / `start`
    workflow: WorkflowId | None = None
    start: bool | None = None
    #: `<issue>-<slug>` of the design it is made from: the server puts the marker the dev reviewers look for in the body
    design: str | None = Field(default=None, max_length=80, pattern=r"^\d+-[a-z0-9-]+$")
    autonomy: Autonomy | None = None  # overrides the request's `autonomy`
    premortem: PremortemSave | None = None


class CreateBatchOptions(BaseModel):
    """What a batch shares: start, workflow, toggle and the umbrella (the tasks may override start and workflow)."""

    start: bool = False
    workflow: WorkflowId | None = None
    toggle: ToggleMode = "auto"
    autonomy: Autonomy | None = None  # issue #622: for every task that has none of its own
    umbrella_title: str | None = Field(default=None, max_length=MAX_NEW_ISSUE_TITLE)
    #: issues the umbrella names in its body (a design issue): `Design: #N`
    link_issues: list[int] = Field(default_factory=list, max_length=MAX_BATCH_TASKS)
    #: text the umbrella body ends with (the design finish records what it checked)
    note: str = Field("", max_length=20000)


class CreateIssuesRequest(CreateBatchOptions):
    """`POST /issues/batch` body: several tasks from the "Create task" tabs; two or more get an umbrella issue."""

    tasks: list[NewTask] = Field(min_length=2, max_length=MAX_BATCH_TASKS)


class BatchItem(BaseModel):
    key: str
    number: int | None = None
    url: str = ""
    started: bool = False
    error: str | None = None  # the task was not created (number is None) or could not be started/linked
    warning: str | None = None
    #: existing issues (the design issue) this ticket could not be marked as blocked by: it is not started
    unlinked: list[int] = Field(default_factory=list)


class SuggestBoardRequest(BaseModel):
    """`POST /issues/suggest-board` body: the text of a ticket that is not created yet."""

    title: str = Field(min_length=1, max_length=MAX_NEW_ISSUE_TITLE)
    body: str = Field("", max_length=MAX_NEW_ISSUE_BODY)


class SuggestBoardResponse(BaseModel):
    """Haiku's board for the text, or None when it is unsure or unavailable (pick the board by hand)."""

    suggestion: TriageSuggestion | None = None


class UpdateIssueRequest(BaseModel):
    """`PATCH /issues/{number}` body: the edited title and body of an existing issue."""

    title: str = Field(min_length=1, max_length=MAX_NEW_ISSUE_TITLE)
    body: str = Field("", max_length=MAX_NEW_ISSUE_BODY)
    premortem: PremortemSave | None = None


class CreatedIssue(BaseModel):
    number: int
    url: str = ""
    started: bool = False
    workflow: str | None = None


class CreatedIssues(BaseModel):
    items: list[BatchItem]
    umbrella: CreatedIssue | None = None
    umbrella_error: str | None = None


class MoveIssueRequest(BaseModel):
    """`POST /issues/{n}/move` body (docs/workflows.md §4)."""

    #: "backlog" with a `workflow` keeps the board (the claim): the runs are cancelled, none is queued; "backlog"
    #: without one, and "triage", remove the claim and put the ticket back on the Triage page
    to: Literal["backlog", "ready", "merge", "triage"]
    #: required for "ready" (the workflow that claims it) and "merge" (a reorder in the merge line, `before` = the card
    #: it goes ahead of, None = the end of the line); ignored for "backlog"
    workflow: WorkflowId | None = None
    before: int | None = None
    #: the card as the caller's board showed it; a different column or run seq is refused as `409 stale`. Optional.
    expect: ExpectedCard | None = None
    #: the person confirmed "This replaces the work on PR #N" (a reset of a branch with an open PR)
    confirm_replace: bool = False
    #: "Continue on PR #N": start the run on the existing branch, no reset and no 409 `replaces_pr`
    keep_pr: bool = False
    #: "backlog" of an umbrella: also move its open sub-tickets to the board's Backlog
    hold_sub_tickets: bool = False
    #: ticket number -> the `text_sha` the person was shown for another author's ticket (answer to a 409 `author_confirm`)
    ok_texts: dict[str, str] = Field(default_factory=dict)
