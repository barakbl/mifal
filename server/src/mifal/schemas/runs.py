"""Schemas: runs."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field, model_validator

from .agents import CoderTip, FindingsCheckReport, Overlap, PlannerOutput, ResearchItem, Risk, VerdictOutput
from .checks import CheckRunResult
from .progress import StepProgressData
from .retro import RetroRecord
from .common import BoardColumn, ProdVerifyMode, RunKind, RunStatus, TokenUsage, ValidationIssue, WorkflowId
from .merge import MergeStageRecord
from .model_override import ModelChange, PlannerBoostRecord, TipEffortRecord, TipModelRecord
from .risk import DiffRisk, EffectiveRisk
from .fix_proof import FixProof
from .run_origin import RunOriginFields
from .stubs import Handoff, RoundNotes, Stub  # noqa: F401 - re-exported for `.runs.Stub`
from .verify_sandbox import SandboxStage
from .step_time import StepTimeRunState, StepTimeView
from .lane_steps import LaneStepsRunState
from .web import WebRunState
from .settings import RuntimeLimits
from .shots import AcceptedFinding, ShotsWaiver
from .stack import ReplacedPr, RunStack, StackHold
from .run_refs import ERROR_REASONS, FeedbackRef, IssueRef, PrRef, RunError, RunRef, pr_url_from_issue  # noqa: F401 - re-exported for `.runs.X`
from .run_steps import (  # noqa: F401 - re-exported for `.runs.X`
    Activation, BaselineRef, ExploreResult, FindingCounts, RepairRecord, ResearchAgentRecord, ReusedTest, ReviewDepth,
    SetupRecord, StepFiles, StepRecord, StepReview, TestChange, WhereToLook,
)
from .studio import STUDIO_DEFAULT_BUDGET_USD, StudioJob
from .workflow import WorkflowGraph, _map_factory_name


class JoinState(BaseModel):
    arrived: list[str] = Field(default_factory=list)  # step ids


class VerifyInfo(BaseModel):
    """`RunRecord.verify`: what a `verify` run deploys and how (docs/prod.md)."""

    sha: str  # the merge commit that is deployed
    pr: int | None = None
    mode: ProdVerifyMode = "auto"
    suites: list[Literal["api", "flows", "ticket"]] = Field(default_factory=list)
    wait_s: int = 0
    on_failure: str | None = None
    #: ask mode: parked until a person approves the deploy
    awaiting_approval: bool = False
    approved_at: str | None = None
    #: the release `deploy.sh` reported, and the prod URL
    release: str = ""
    url: str = ""
    #: sandbox | deploy | smoke | outcome: the step the run is at (the board column)
    phase: Literal["sandbox", "deploy", "smoke", "outcome"] = "deploy"
    sandbox: SandboxStage | None = None  # the sandbox the commit goes through before prod (docs/sandbox.md)
    toggle: str | None = None  # the feature toggle of the ticket, when the plan had one (both smoke passes run)
    #: failure policy (docs/prod.md): which smoke pass failed (`base` = toggle Off, `feature` = toggle on Testers)
    failed_pass: Literal["base", "feature"] | None = None
    #: what was done to make prod safe: toggled_off | rolled_back, or what went wrong: rollback_failed | revert_failed |
    #: no_target (nothing verified to go back to) | needs_you (the second failure)
    recovery: str | None = None
    rolled_back_to: str | None = None  # the release prod was rolled back to
    revert_pr: int | None = None  # the revert PR that keeps main matching prod
    fix_seq: int | None = None  # the automatic fix run (feedback, kind `verify`)
    #: a person picked this ticket for the fix run (Keep it live, Toggle off): a later passing deploy does not finish it
    picked: bool = False
    #: the fix run of the picked ticket is owed and not started yet (saved with the pick, resumed after a restart)
    fix_owed: bool = False
    #: the commit `deploy.sh deploy` was started for (saved before the script runs): a try that a failure or a lost
    #: connection can leave without a result
    tried_sha: str | None = None
    #: a person asked for this run's outcome to be acted on (Roll back now, Toggle off): no automatic fix follows
    manual: bool = False
    #: Deploy all merged (docs/prod.md): what a parked run waits for (approval | group | live_unknown | rolled_back)
    wait_for: str = ""
    #: the deploy this run is part of (the id of the leader run, `<ticket>-<seq>`), the ticket whose run deploys it, and
    #: every ticket in it
    deploy_id: str = ""
    leader: int | None = None
    deploy_tickets: list[int] = Field(default_factory=list)
    #: "Live since 20 Dec, with release abc1234": the run ended because its commit is live
    live_note: str = ""
    #: the live commit a person saw and confirmed with "yes" when it could not be compared with the deploy
    confirm_live: str | None = None
    #: what the person decided about a failed deploy (rollback | toggle_off | keep); "" while open
    decision: str = ""
    #: the ticket's own merge commit, kept when a revert commit shipped as this run's `sha` (a later rollback of the
    #: ticket must revert its own change, not the revert)
    own_sha: str = ""
    #: a rollback happened and this ticket's change is being taken out of main: the revert PR is not merged yet
    revert_pending: bool = False

    @property
    def own(self) -> str:
        """The commit that is this ticket's own change."""
        return self.own_sha or self.sha


class CiOpenFailure(BaseModel):
    """#1481: one failure CI reported on a head, kept on the run until a later head is seen passing its check."""

    head: str
    test: str  # the test id (a phone audit case is `route | size | theme | rule`)
    message: str = ""
    command: str = ""  # runs just this test on this machine ("" when the id is not safe to turn into a command)
    checks: list[str] = Field(default_factory=list)  # the failed CI jobs it came from
    note: str = ""  # e.g. "known flaky"


class CiRerunNote(BaseModel):
    """#1481: why the failed jobs of a head were re-run, and what was failing before the wait ran out."""

    why: str
    checks: list[str] = Field(default_factory=list)
    tests: list[str] = Field(default_factory=list)


class RunRecord(WebRunState, StepTimeRunState, LaneStepsRunState, RunOriginFields):
    """`.mifal/runtime/<ticket>/runs/<seq>/run.json`."""
    schema_version: Literal[1] = 1
    ticket: str
    seq: int
    kind: RunKind
    status: RunStatus = "queued"
    #: a `mifal:flaky-fix` ticket: the proof that the fix works (None: not checked), and the Coder round it caused (0 or 1)
    fix_proof: FixProof | None = None
    fix_proof_rounds: int = 0
    #: `git` processes started while the run ran (issue #257); includes other runs of the repo that overlapped it
    git_calls: int | None = None
    #: phase 4: the workflow and version this run executes (None for explore runs)
    workflow_id: str | None = None
    workflow_version: int | None = None
    issue: IssueRef | None = None
    branch: str | None = None
    base_branch: str | None = None
    base_sha: str | None = None
    worktree: str | None = None  # relative to the project root
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    duration_ms: int | None = None
    cost_usd: float = 0.0
    billing: Literal["api", "subscription"] | None = None  # how Claude billed the run; cost_usd is the API-equivalent price
    tokens: TokenUsage = Field(default_factory=TokenUsage)
    steps: list[StepRecord] = Field(default_factory=list)
    active: list[str] = Field(default_factory=list)  # node ids running now
    frontier: list[Activation] = Field(default_factory=list)  # activations not yet started
    joins: dict[str, JoinState] = Field(default_factory=dict)
    retries: dict[str, int] = Field(default_factory=dict)  # edge id -> times taken
    #: #213: join node id -> single fix rounds taken for findings with nothing blocking
    soft_fix: dict[str, int] = Field(default_factory=dict)
    labels: list[str] = Field(default_factory=list)  # mifal labels this run applied and still holds
    error: RunError | None = None
    pr: PrRef | None = None
    #: the commit the run delivered (and its checks and reviews ran on); the merge manager merges only this head
    verified_sha: str | None = None
    #: risk from the diff (docs/merge-stage.md): scored on delivery and again after a merge-stage push with Coder changes
    risk_diff: DiffRisk | None = None
    net_frozen: bool = False  # #693: a refactor ticket whose area net is ready: the net folder may not change
    migration: bool = False  # the Planner's migration flag, kept for the diff risk
    status_comment_id: int | None = None
    #: notes the owner should see on the run page and in the status comment (#940: a design ticket with no Spec review)
    warnings: list[str] = Field(default_factory=list)
    resume_of: RunRef | None = None
    feedback: FeedbackRef | None = None
    explore: ExploreResult | None = None
    limits: RuntimeLimits = Field(default_factory=RuntimeLimits)
    #: #1349: the repo's default model when the run was created: a run keeps it over a restart and a change of the default
    default_model: str | None = None
    #: phase 5: the latest planner risk of the run; the User review step the run is parked at (status waiting)
    risk: Risk | None = None
    coder_tip: CoderTip | None = None  # issue #827: the Planner's model/effort advice for the Coder (advice only)
    tip_effort: TipEffortRecord | None = None  # issue #1308: what the effort tip decided for the Coder
    tip_model: TipModelRecord | None = None  # issue #1350: what the model tip decided for the Coder
    planner_boost: PlannerBoostRecord | None = None  # issue #1382: what the stronger Planner setting decided for the Planner
    model_changes: list[ModelChange] = Field(default_factory=list)  # issue #832: the owner's Coder model/effort changes
    tip_rule_ids: list[str] = Field(default_factory=list)  # issue #1309: the owner-accepted tip rules this run's Planner had
    waiting_step: str | None = None
    #: design runs: studio jobs and the run budget they are counted against (docs/design-studio.md)
    studio_jobs: list[StudioJob] = Field(default_factory=list)
    studio_budget_usd: float = STUDIO_DEFAULT_BUDGET_USD
    #: #398: `usage_limit` = paused for the Claude limit until `wait_until`
    wait_reason: Literal["usage_limit"] | None = None
    wait_until: str | None = None
    #: phase 5: time parked at User reviews (finished waits) and the start of the current wait; `duration_ms` excludes both
    waited_ms: int = 0
    waiting_since: str | None = None
    #: phase 6 (docs/repo-knowledge.md §2, §4, §6, §9)
    explore_mode: Literal["full", "verify"] | None = None
    setup: SetupRecord | None = None
    repairs: dict[str, int] = Field(default_factory=dict)  # target (check node id | SETUP_TARGET) -> repairs run
    #: check node id -> the failed step that got its one automatic rerun after a flake verdict (at most one per check)
    flake_reruns: dict[str, str] = Field(default_factory=dict)
    ci_reruns: dict[str, int] = Field(default_factory=dict)  # #393: head sha -> re-runs of the failed jobs by the `ci` step
    #: #520: heads the `ci` step already judged red in this run: a later CI step on the same head re-runs, not re-reads
    ci_red_heads: list[str] = Field(default_factory=list)
    #: #1481: failures CI reported that the Coder has not yet been seen to fix (the brief lists them), what each head's red run
    #: looked like (the same signature on two heads is never "flaky" or "runner"), and why a re-run was started
    ci_open: list[CiOpenFailure] = Field(default_factory=list)
    ci_signatures: dict[str, list[str]] = Field(default_factory=dict)
    ci_rerun_notes: dict[str, CiRerunNote] = Field(default_factory=dict)
    ci_refreshed: list[str] = Field(default_factory=list)  # heads of an early-ended CI step whose late failures were read
    ci_main_wait_s: float = 0  # #1507: seconds the `ci` steps of this run waited for main to lose a failure it has too (2 h at most)
    ci_main_merges: list[str] = Field(default_factory=list)  # #1507: main shas merged in while waiting for main
    main_merges: list[str] = Field(default_factory=list)  # #370: main shas merged in because the failing tests pass on main
    clean_merges: list[str] = Field(default_factory=list)  # #1314: main shas merged in cleanly before CI
    conflict_rounds: dict[str, int] = Field(default_factory=dict)  # #579: branch head + conflicted files -> times sent to the Coder
    stability_rounds: int = 0  # #1373: times a changed test that is not stable went back to the Coder from the `ci` step (at most 2)
    retro: RetroRecord | None = None
    #: `verify` runs only
    verify: VerifyInfo | None = None
    #: stacked umbrellas (docs/workflows.md): the sub-ticket (its blocker) this run is stacked on, and the blocker head
    #: the branch was started from (or last restacked onto); both are cleared when the PR is retargeted to the base
    stack_on: int | None = None
    stack_base_sha: str | None = None
    #: the blocker's PR number ("Stacked on #n" in the PR body and the planner brief)
    stack_pr: int | None = None
    #: set while the stack is paused because a blocker failed (status `waiting`, no waiting step)
    stack_hold: StackHold | None = None
    #: the run reset its branch: earlier runs' work is not in the worktree (the brief says so)
    discarded: bool = False
    #: issue #206: the planner's overlaps (the board badge), and the tickets whose same_change review is answered
    overlaps: list[Overlap] = Field(default_factory=list)
    overlap_answered: list[int] = Field(default_factory=list)
    not_done: str = ""  # #710: "hold" while the not-done review waits (the PR says Refs), "waived" after Merge anyway
    shots_waived: ShotsWaiver | None = None  # #1059: a person accepted the design ticket without screenshots
    accepted_findings: list[AcceptedFinding] = Field(default_factory=list)  # #1243: accepted in a "Nothing changed?" review
    plan_gap_asked: bool = False  # #1243: the Planner was asked once more for a plan gap
    plan_gap_rechecked: bool = False  # #1250: a send-back run's Planner was asked once more for a gap in its new plan
    #: the branch this run reset held an open PR; the old head is kept at `replaced.ref` (filled by the start, completed by the delivery)
    replaced: ReplacedPr | None = None
    #: #249: where to look first in this run's change; None in records from before (no block is shown)
    where_to_look: WhereToLook | None = None

    @model_validator(mode="before")
    @classmethod
    def _legacy(cls, data: Any) -> Any:
        return _map_factory_name(data, with_version=True)

    @model_validator(mode="after")
    def _pr_url(self) -> RunRecord:
        # feedback runs used to store their PR without a URL, and the board's PR link then went nowhere
        if self.pr is not None and not self.pr.url and self.issue is not None:
            self.pr.url = pr_url_from_issue(self.issue.url, self.pr.number)
        return self


class RunEvent(BaseModel):
    """One line of events.jsonl."""

    ts: str
    type: Literal[
        "run.created", "run.started", "run.resumed", "run.finished", "step.started", "step.finished",
        "run.waiting", "run.continued", "review.answered", "setup.finished",
        "label.added", "label.removed", "comment.created", "comment.updated", "pr.opened",
        "pr.replied", "git.commit", "git.push", "limit.hit", "error", "warning", "info",
        "stack.restacked", "stack.retargeted", "stack.paused", "stack.resumed", "run.held", "run.released", "usage_limit.hit", "usage_limit.paused",
        "usage_limit.resumed", "label.request", "label.reverted", "model.changed", "model.applied", "tip.effort", "tip.model", "planner.boost",
        "inspector.note", "inspector.note_hidden", "umbrella.log",
        "step.extended", "step.time_asked", "step.time_paused",  # #1405
    ]
    message: str
    data: dict[str, object] = Field(default_factory=dict)
    #: unique entry ID (docs/logging.md); None in files written before IDs existed
    id: str | None = None
    #: related entries as `kind:id` references
    refs: list[str] = Field(default_factory=list)


class RunSummary(BaseModel):
    ticket: str
    seq: int
    kind: RunKind
    status: RunStatus
    issue: IssueRef | None
    created_at: str
    started_at: str | None
    finished_at: str | None
    duration_ms: int | None
    cost_usd: float
    error: RunError | None
    pr: PrRef | None
    current: list[str] = Field(default_factory=list)  # node names running now
    workflow_id: str | None = None
    workflow_version: int | None = None
    risk: Risk | None = None  # phase 5
    risk_diff: DiffRisk | None = None  # risk from the diff
    risk_effective: EffectiveRisk | None = None  # the stricter of the Planner's and the diff's, with the reason
    waiting_step: str | None = None  # phase 5
    wait_reason: Literal["usage_limit"] | None = None  # #398: paused for the Claude usage limit
    wait_until: str | None = None  # #398: when the limit's pause ends (ISO time)
    waited_ms: int = 0  # phase 5: finished waits at User reviews (excluded from duration_ms)
    verify: VerifyInfo | None = None  # `verify` runs: the release and prod link
    stack_on: int | None = None  # stacked umbrellas: the sub-ticket this run is stacked on
    stack_hold: StackHold | None = None  # the stack is paused ("Blocker #N failed")
    step_time: StepTimeView | None = None  # #1405: the limit of the step that is long, with its extensions

    @model_validator(mode="before")
    @classmethod
    def _legacy(cls, data: Any) -> Any:
        return _map_factory_name(data, with_version=True)


class StorySentence(BaseModel):
    """One sentence of the run story, built by code (runtime/run_story.py); links to a step or to the merge section."""

    text: str
    #: the step the sentence is about (always a step of the record)
    step_id: str | None = None
    #: a page section instead of a step: "merge"
    anchor: Literal["merge"] | None = None


class RunDetail(BaseModel):
    record: RunRecord
    workflow: WorkflowGraph | None  # snapshot (None for explore runs)
    columns: list[BoardColumn]  # flow strip layout (node/group columns only)
    run_dir: str  # relative to the project root, for "copy path"
    #: node id -> typical duration (ms) of a running test check, from earlier runs (drives the progress bar)
    step_estimates: dict[str, int] = Field(default_factory=dict)
    #: #303: step id -> live progress of a running test step (and "merge-tests" of the merge stage's Tests step)
    step_progress: dict[str, StepProgressData] = Field(default_factory=dict)
    #: the merge stages of this run's PR, oldest first (failed and retried ones too)
    merge_stages: list[MergeStageRecord] = Field(default_factory=list)
    #: the run story: three or four sentences built from the record, each linking to a step (empty for an old record)
    story: list[StorySentence] = Field(default_factory=list)
    #: stacked umbrellas: the run below and the runs stacked on top (None / empty when it is not part of a stack)
    stack: RunStack | None = None
    #: this run's ticket is an autonomous umbrella: the seq of its own run, which is its page (#1535)
    autonomous_seq: int | None = None


class DiffFileStat(BaseModel):
    path: str
    additions: int
    deletions: int


class StepDetail(BaseModel):
    step: StepRecord
    output: str | None = None  # output.md
    verdict: VerdictOutput | None = None
    result: CheckRunResult | None = None
    diff_files: list[DiffFileStat] | None = None
    trace_lines: int = 0
    planner: PlannerOutput | None = None  # phase 5: planner.json
    research: list[ResearchItem] | None = None  # phase 5: research.json
    review: StepReview | None = None  # phase 5: review.json (output = what the person is asked to read)
    findings_check: FindingsCheckReport | None = None  # a Check findings step: findings_check.json


class RetryRequest(BaseModel):
    mode: Literal["scratch", "resume"]
    #: resume only: the earlier run of this issue to resume from (None = the latest run)
    from_seq: int | None = Field(None, ge=1)
    #: the board the caller saw (with `workflow`): a stale card answers `409 stale`
    workflow: WorkflowId | None = None
    expect: ExpectedCard | None = None
    #: scratch only: the person confirmed "This replaces the work on PR #N"
    confirm_replace: bool = False
    #: scratch only: ticket number -> the `text_sha` the person was shown (another author's ticket asks once: 409 `author_confirm`)
    ok_texts: dict[str, str] | None = None


class ActivationError(BaseModel):
    detail: str
    issues: list[ValidationIssue]


class DoctorCheck(BaseModel):
    id: str  # stable: "git" | "gh" | "gh_auth" | "uv" | "node" | "npm" | "claude" | "path" | "mifal_home" | "server" | "port" | "repo" | "sdk" | ...
    label: str
    status: Literal["ok", "warn", "error"]
    detail: str
    fix: str | None = None  # a command or short instruction
    #: the fix needs a person (a browser login, a password, a choice): an agent hands it over, never runs it
    fix_needs_person: bool = False
    docs: str | None = None  # the troubleshooting page for this check id


class DoctorReport(BaseModel):
    checks: list[DoctorCheck]
    ok: bool


class ServerEvent(BaseModel):
    type: Literal["board", "run", "step", "trace", "runtime", "repos", "workflows", "types", "knowledge", "profile", "brain", "update", "features", "attention", "progress", "triage", "triage_new", "daily"]
    #: phase 4: `board` events: the workflow whose board changed (None = every board of the repo)
    workflow: str | None = None
    #: phase 3: the repo id the event belongs to (None only for the global `repos` event)
    repo: str | None = None
    ticket: str | None = None
    seq: int | None = None
    step: str | None = None
    offset: int | None = None
    agent: int | None = None  # phase 5: `trace` of a research sub-agent
    number: int | None = None  # `triage_new`: the new ticket; `daily`: the daily's id
    status: str | None = None  # `daily`: its status
    title: str | None = None  # `triage_new`
    light: bool | None = None  # `runtime` heartbeat: only the sync time changed
    progress: StepProgressData | None = None  # #303: `progress` of a running test step (never stored)


class ExpectedCard(BaseModel):
    """The card as the board showed it: its column id and its latest run seq (None or 0 = no run)."""

    column: str
    run_seq: int | None = None


RunDetail.model_rebuild()
