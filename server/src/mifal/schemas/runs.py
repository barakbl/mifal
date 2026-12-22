"""Schemas: runs."""

from __future__ import annotations

import re
from typing import Any, Literal
from pydantic import BaseModel, Field, model_validator

from .agents import CoderTip, FindingsCheckReport, Overlap, PlannerOutput, RepairOutput, ResearchItem, Risk, VerdictOutput
from .checks import CheckRunResult, CheckSource, FailureCategory, StepFailureCategory, WaitingOn
from .progress import StepProgressData
from .retro import RetroRecord
from .decisions import PlannerQuestion
from .common import AgentRole, BoardColumn, Effort, ProdVerifyMode, ProfileStatus, ReviewKind, RunKind, RunStatus, StepStatus, TokenUsage, ValidationIssue, Verdict, WorkflowId
from .merge import MergeStageRecord
from .model_override import ModelChange, TipEffortRecord
from .risk import DiffRisk, EffectiveRisk
from .run_origin import RunOriginFields, StepOriginFields
from .stubs import Handoff, RoundNotes, Stub  # noqa: F401 - re-exported for `.runs.Stub`
from .verify_sandbox import SandboxStage
from .web import WebRunState, WebReviewState
from .settings import RuntimeLimits
from .shots import AcceptedFinding, ShotsWaiver
from .stack import ReplacedPr, RunStack, StackHold
from .studio import STUDIO_DEFAULT_BUDGET_USD, StudioJob
from .workflow import CheckKind, Outcome, StepNodeType, WorkflowGraph, _map_factory_name


#: error.reason values (open set; these are the ones the runtime emits)
ERROR_REASONS = (
    "retries_exhausted", "step_error", "cancelled", "no_changes", "git_error", "github_error",
    "interrupted", "invalid_workflow", "invalid_output", "verify_failed", "sandbox_failed",
    "limit:agent_timeout", "limit:agent_turns", "limit:check_timeout", "limit:run_cost",
    "limit:run_duration", "disk_full", "web_refused", "replan",
)


class RunError(BaseModel):
    reason: str
    message: str
    step: str | None = None  # step id, e.g. "04-coder"


class IssueRef(BaseModel):
    number: int
    title: str
    url: str


class PrRef(BaseModel):
    number: int
    url: str
    #: the PR's last known GitHub state (None = never looked up) and, once merged, when
    state: Literal["open", "closed", "merged"] | None = None
    merged_at: str | None = None


_ISSUE_URL = re.compile(r"^(https://[^/]+/[^/]+/[^/]+)/issues/\d+$")


def pr_url_from_issue(issue_url: str | None, number: int) -> str:
    """The URL of PR `number` in the repo of a GitHub issue URL; "" when `issue_url` is not one."""
    m = _ISSUE_URL.match(issue_url or "")
    return f"{m.group(1)}/pull/{number}" if m else ""


class RunRef(BaseModel):
    ticket: str
    seq: int
    from_step: str | None = None  # resume: the failed step id that was re-run


class FeedbackRef(BaseModel):
    #: `review`: a changes-requested review; `conflict`: the merge manager found the PR in conflict with its base;
    #: `verify`: Prod verify failed on the merged change (docs/prod.md), `verify_seq` is the failed verify run
    #: `checks`: a CI test the PR touches failed even after its in-job retry (docs/merge-stage.md), `ci_text` has the ids
    #: and the log excerpt
    #: `sendback`: the owner sent a finished run back to the Coder with a note (docs/workflows.md); `note` is the
    #: owner's text and `failure_text` the failed merge stage's text, when there was one
    #: `stub`: a stand-in the Coder declared waits on a ticket that has merged now (issue #532); `note` is the text
    kind: Literal["review", "conflict", "verify", "checks", "sendback", "stub"] = "review"
    pr_number: int
    review_id: int
    reviewer: str
    submitted_at: str
    verify_seq: int | None = None
    ci_text: str | None = None
    note: str | None = None
    failure_text: str | None = None
    #: `sendback` of a run that failed with `retries_exhausted`: the confirmed and unclear findings left, shown before `note`
    findings_text: str | None = None


class SetupRecord(BaseModel):
    """`RunRecord.setup`: the install command run in the run's worktree (docs/repo-knowledge.md §4)."""

    status: Literal["running", "pass", "fail", "skipped"]
    command: str
    exit_code: int | None = None
    started_at: str | None = None
    duration_ms: int | None = None
    log: str | None = "setup.log"  # relative to the run folder
    summary: str = ""


class BaselineRef(BaseModel):
    """`StepRecord.baseline`: the same check on the base commit (cached per commit, §7)."""

    base_sha: str
    status: Literal["pass", "fail", "unavailable"]
    summary: str = ""
    category: FailureCategory | None = None
    failed_tests: list[str] | None = None  # the base's failing test ids, when known
    #: #351: time spent getting the base result (the run itself, or waiting for another run's); None = not recorded
    duration_ms: int | None = None
    source: Literal["local", "ci"] = "local"  # #472: the local baseline run, or main's finished GitHub CI
    timed_out: bool = False  # #472: stopped at `baseline_timeout_min`: the failures count as the branch's


class RepairRecord(BaseModel):
    """`StepRecord.repair` of a repair step: what the runtime did with the RepairOutput."""

    target: str  # check node id or SETUP_TARGET
    output: RepairOutput | None = None
    applied: bool = False
    applied_summary: str = ""  # "Rewrote eifo-test.sh: uv run pytest …"
    check_path: str | None = None  # the script written (check_command)


class StepReview(WebReviewState):
    """`StepRecord.review` and `review.json` of a User review step."""

    kind: ReviewKind
    questions: list[str] = Field(default_factory=list)  # kind questions (the text of each)
    question_items: list[PlannerQuestion] = Field(default_factory=list)  # issue #622: options and the recommended one
    source_step: str | None = None  # the step whose output is reviewed (planner / coder / other parent)
    instructions: str | None = None
    comment_id: int | None = None  # the GitHub issue comment that asks
    comment_at: str | None = None
    answers: list[str] = Field(default_factory=list)  # one per question ("" = skipped)
    note: str = ""
    answered_at: str | None = None
    answered_by: str | None = None  # GitHub login; None for an answer in mifal or by the manager (see answer_source)
    answer_source: Literal["ui", "github", "manager"] | None = None
    closed: bool = False  # "Close: nothing to do"
    #: phase 6 (kind environment): the check node id / SETUP_TARGET to re-run on answer, the diagnosis, env names
    target: str | None = None
    diagnosis_md: str | None = None
    env_needed: list[str] = Field(default_factory=list)
    #: kind ticket_changed: the activations held back (the reviewers) and what changed, as markdown
    held: list[Activation] = Field(default_factory=list)
    change_md: str = ""
    #: kind overlap (issue #206): the same_change overlaps asked about; `held` is what the planner's edge would start
    overlaps: list[Overlap] = Field(default_factory=list)
    nothing_fixed: bool = False  # kind not_done (#740): signals 3-4 fired ("nothing was fixed"), not only 1-2 ("may be missing")
    reasons: list[str] = Field(default_factory=list)  # kind not_done (#710): why the run looks unfinished; `held` = the End
    coder_says: str = ""  # kind no_change (#1243): the Coder's own reason for changing nothing
    #: link to the review comment on GitHub ("Reply on GitHub instead"); computed when served, never stored
    comment_url: str | None = None


class ExploreResult(BaseModel):
    workflow_id: str | None = None  # the inactive workflow the explorer created (None: verify mode)
    files: list[str]  # paths relative to the project root
    #: phase 6
    profile_status: ProfileStatus | None = None
    knowledge_items: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _legacy(cls, data: Any) -> Any:
        return _map_factory_name(data, with_version=False)


class FindingCounts(BaseModel):
    """Per-severity finding counts of a reviewer step (for timeline badges without reading verdict.json)."""

    blocking: int = 0
    should_fix: int = 0
    nice_to_have: int = 0


class StepFiles(BaseModel):
    """File names present in the step folder (None = not produced)."""

    prompt: str | None = None
    trace: str | None = None
    output: str | None = None
    verdict: str | None = None
    diff: str | None = None
    result: str | None = None
    stdout: str | None = None
    stderr: str | None = None
    planner: str | None = None  # phase 5: planner.json
    research: str | None = None  # phase 5: research.json
    review: str | None = None  # phase 5: review.json
    smoke: str | None = None  # smoke.json (docs/smoke.md)
    brain: str | None = None  # brain.json (docs/brain.md §11)


class ResearchAgentRecord(BaseModel):
    """One sub-agent of a research step (files under `<step>/agents/<NN>/`)."""

    index: int  # 1-based
    question: str
    status: StepStatus = "pending"
    model: str | None = None
    effort: Effort | None = None
    started_at: str | None = None
    finished_at: str | None = None
    duration_ms: int | None = None
    cost_usd: float = 0.0
    tokens: TokenUsage = Field(default_factory=TokenUsage)
    num_turns: int | None = None
    summary: str = ""
    error: str | None = None
    dir: str  # "agents/01", relative to the step folder
    sources: int = 0


class ReviewDepth(BaseModel):
    """What a reviewer step did, measured from its trace (runtime/depth.py)."""

    tool_calls: int = 0
    files_outside: list[str] = Field(default_factory=list)  # read beyond the diff's files and their tests
    files_in_diff: list[str] = Field(default_factory=list)  # diff files it opened
    changed_lines: int = 0
    shallow: bool = False


class ReusedTest(BaseModel):
    """A test file the Run tests check did not run because an agent session already passed it on this exact code (#395)."""

    file: str
    session: int  # the agent session (`agent-tests/<n>.json` in the run folder)
    tree: str  # the tree hash of the code it passed on


class StepRecord(StepOriginFields):
    schema_version: Literal[1] = 1
    id: str  # "04-coder"
    index: int  # 1-based start order
    node_id: str
    node_type: StepNodeType
    node_name: str
    #: `git` processes started while the step ran (issue #257); approximate when steps or runs overlap
    git_calls: int | None = None
    agent: str | None = None
    check_id: int | None = None
    check_path: str | None = None
    #: phase 6 (docs/repo-knowledge.md §3, §6, §7)
    check_kind: CheckKind | None = None
    check_source: CheckSource | None = None
    failure_category: StepFailureCategory | None = None
    baseline: BaselineRef | None = None
    waiting_on: WaitingOn | None = None
    #: the test-by-test split of a failed test check (docs/repo-knowledge.md §6): tests the run breaks / tests the base already fails
    new_failed_tests: list[str] = Field(default_factory=list)
    base_failed_tests: list[str] = Field(default_factory=list)
    #: the failing tests of this check that are known flaky (#243): it is rerun once with no Repair step
    flaky_known: list[str] = Field(default_factory=list)
    #: the test files this check skipped because the Coder's pytest run passed them on this exact code (#395)
    reused_tests: list[ReusedTest] = Field(default_factory=list)
    repair: RepairRecord | None = None
    role: AgentRole | None = None
    model: str | None = None
    model_started: str | None = None  # #1308: the model the step was started with, kept when `model` is replaced by the one that answered
    effort: Effort | None = None  # phase 5
    status: StepStatus = "pending"
    outcome: Outcome | None = None
    attempt: int = 1
    max_attempts: int | None = None  # 1 + max_retries of the loop edge that brought us here
    via_edge: str | None = None
    parents: list[str] = Field(default_factory=list)  # step ids
    group: str | None = None  # parallel group id shared by siblings of one fan-out
    started_at: str | None = None
    finished_at: str | None = None
    duration_ms: int | None = None
    cost_usd: float = 0.0
    tokens: TokenUsage = Field(default_factory=TokenUsage)
    num_turns: int | None = None
    summary: str = ""  # one line for the timeline
    verdict: Verdict | None = None
    findings: FindingCounts | None = None  # reviewer steps
    commit: str | None = None  # sha committed after this step (write-capable agents)
    check_run_id: int | None = None
    error: RunError | None = None
    files: StepFiles = Field(default_factory=StepFiles)
    risk: Risk | None = None  # phase 5: planner steps
    agents: list[ResearchAgentRecord] = Field(default_factory=list)  # phase 5: research steps
    review: StepReview | None = None  # phase 5: User review steps
    #: reviewer steps (issue #25): still shallow after the retry; the depth measured from the trace
    shallow: bool = False
    depth: ReviewDepth | None = None
    #: #213: a reviewer skipped because its earlier approval was kept (the round it approved in)
    approved_round: int | None = None
    #: #213: HEAD when a reviewer step ran (or, for a kept approval, when its approval was given)
    reviewed_sha: str | None = None
    #: #1314: the run's `base_sha` when `reviewed_sha` was taken: a merge of main moves it, the ticket's own diff does not
    reviewed_base: str | None = None
    #: #249: a Coder step's handover; None = it gave none (or a broken block)
    handoff: Handoff | None = None
    #: #351: a check step's wait for a machine-wide check slot, the 1-minute load average when the slot was held and when
    #: the check ended, and the CPU count; None = not recorded (steps from before, steps that are not checks)
    slot_wait_ms: int | None = None
    load_start: float | None = None
    load_end: float | None = None
    cpus: int | None = None
    ci_heads: list[str] = Field(default_factory=list)  # #393 `ci` step: the pushed commit, then the PR head GitHub reported
    ci_checks: list[int] = Field(default_factory=list)  # [done, total] checks while it waits
    ci_reran: bool = False
    ci_flaky: list[str] = Field(default_factory=list)


class TestChange(BaseModel):
    """A deleted (`D`) or renamed (`R`) test file."""

    __test__ = False  # not a pytest class

    path: str
    status: Literal["D", "R"]
    old_path: str | None = None


class WhereToLook(BaseModel):
    """`RunRecord.where_to_look` (issue #249): where a reviewer should look first, for the whole run."""

    #: files changed that the plan's `files` does not cover; None = the plan named no files
    outside_plan: list[str] | None = None
    shared: list[str] = Field(default_factory=list)
    tests_removed: list[TestChange] = Field(default_factory=list)
    rounds: list[RoundNotes] = Field(default_factory=list)
    #: the Coder step whose Diff tab the file links open when a file has no entry in `file_steps`
    diff_step: str | None = None
    #: file -> the latest Coder step whose diff touches it (that step's Diff tab shows the file)
    file_steps: dict[str, str] = Field(default_factory=dict)


class Activation(BaseModel):
    node_id: str
    via_edge: str | None = None
    parents: list[str] = Field(default_factory=list)
    group: str | None = None
    rerun: Literal["flake"] | None = None  # set when this activation reruns a check after a flake verdict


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
    #: a person asked for this run's outcome to be acted on (Roll back now, Toggle off): no automatic fix follows
    manual: bool = False


class RunRecord(WebRunState, RunOriginFields):
    """`.mifal/runtime/<ticket>/runs/<seq>/run.json`."""
    schema_version: Literal[1] = 1
    ticket: str
    seq: int
    kind: RunKind
    status: RunStatus = "queued"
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
    #: phase 5: the latest planner risk of the run; the User review step the run is parked at (status waiting)
    risk: Risk | None = None
    coder_tip: CoderTip | None = None  # issue #827: the Planner's model/effort advice for the Coder (advice only)
    tip_effort: TipEffortRecord | None = None  # issue #1308: what the effort tip decided for the Coder
    model_changes: list[ModelChange] = Field(default_factory=list)  # issue #832: the owner's Coder model/effort changes
    waiting_step: str | None = None
    #: design runs: studio jobs and the run budget they are counted against (docs/design-studio.md)
    studio_jobs: list[StudioJob] = Field(default_factory=list)
    studio_budget_usd: float = STUDIO_DEFAULT_BUDGET_USD
    #: #398: `usage_limit` = paused for the Claude limit until `wait_until`
    wait_reason: Literal["usage_limit"] | None = None
    wait_until: str | None = None
    #: phase 5: time spent parked at User reviews (finished waits) and the start of the current wait;
    #: `duration_ms` excludes both (working time only)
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
    main_merges: list[str] = Field(default_factory=list)  # #370: main shas merged in because the failing tests pass on main
    #: #1314: main shas brought in cleanly before CI (own limit; `main_merges` is for conflicts and stale branches)
    clean_merges: list[str] = Field(default_factory=list)
    conflict_rounds: dict[str, int] = Field(default_factory=dict)  # #579: branch head + conflicted files -> times sent to the Coder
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
        "usage_limit.resumed", "label.request", "label.reverted", "model.changed", "model.applied", "tip.effort",
        "inspector.note", "inspector.note_hidden",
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
