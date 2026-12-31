"""Schemas: the records of a run's steps."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field, model_validator

from .agents import Overlap, RepairOutput, Risk
from .checks import CheckSource, FailureCategory, StepFailureCategory, WaitingOn
from .decisions import PlannerQuestion
from .picks import AnswerRound
from .common import AgentRole, Effort, ProfileStatus, ReviewKind, StepStatus, TokenUsage, Verdict
from .run_origin import StepOriginFields
from .stubs import Handoff, RoundNotes, Stub  # noqa: F401 - re-exported for `.runs.Stub`
from .web import WebReviewState
from .run_refs import RunError
from .workflow import CheckKind, Outcome, StepNodeType, _map_factory_name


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
    #: #1473: the answer round when "answer first" is on for the repo; None = recommended first, as before
    picks: AnswerRound | None = None
    note: str = ""
    answered_at: str | None = None
    answered_by: str | None = None  # GitHub login; None for an answer in mifal or by the manager (see answer_source)
    answer_source: Literal["ui", "github", "manager", "autonomous"] | None = None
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
    #: #1472: the wall around the programs of this step (off | report | on) and how many tries it blocked (`on`) or would
    #: have blocked (`report`); None when the step had no wall
    wall_mode: Literal["report", "on"] | None = None
    wall_blocked: int | None = None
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
    approved_round: int | None = None  # #213: reviewer skipped, its earlier approval kept (round it approved in)
    reviewed_sha: str | None = None  # #213: HEAD when a reviewer ran (kept approval: when approved)
    reviewed_base: str | None = None  # #1314: run's base_sha at reviewed_sha
    reviewed_criteria: str | None = None  # #1580: id of the ticket's acceptance criteria when a reviewer ran; None = not recorded
    handoff: Handoff | None = None  # #249: a Coder step's handover; None = none (or a broken block)
    flaky_cause: str = ""  # #1518: a flaky-fix Coder's `Flaky cause:` line (redacted, at most 200 characters); "" = none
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
    ci_early: bool = False  # #1481 `ci` step: ended without the verdict because the reviews already ask for changes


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
