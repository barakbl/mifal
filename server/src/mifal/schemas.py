"""Pydantic models mirroring web/src/lib/api/types.ts (the shared contract)."""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

NodeType = Literal["start", "agent", "check", "join", "end", "research", "review", "prod_verify"]
#: phase 5 (docs/research-review.md): research / ask (planner), no_changes (coder), answered (review)
Outcome = Literal["done", "pass", "fail", "research", "ask", "no_changes", "answered", "deep"]

NODE_OUTCOMES: dict[str, list[str]] = {
    "start": ["done"],
    "agent": ["done", "research", "ask", "no_changes", "deep"],  # which ones depend on the role: ROLE_OUTCOMES
    "check": ["pass", "fail"],
    "join": ["pass", "fail"],
    "end": [],
    "research": ["done"],
    "review": ["answered"],
    "prod_verify": [],  # a settings-only node of the "After merge" section: it has no edges
}
#: agent outcomes by resolved role (docs/research-review.md §3, §6, §8)
ROLE_OUTCOMES: dict[str, list[str]] = {
    "planner": ["done", "research", "ask", "deep"],
    "coder": ["done", "no_changes"],
    "reviewer": ["done"],
    "explorer": ["done"],
    "researcher": ["done"],
    "repairer": ["done"],  # phase 6: synthetic steps only, never on a node
    "retro": ["done"],
}

#: phase 6 (docs/repo-knowledge.md): what a check node runs, by role
CheckKind = Literal["test", "lint", "typecheck", "build"]
CHECK_KINDS: tuple[str, ...] = ("test", "lint", "typecheck", "build")
#: run-record node types: workflow node types + phase-6 synthetic steps (repair). Setup is `RunRecord.setup`.
StepNodeType = Literal["start", "agent", "check", "join", "end", "research", "review", "repair", "prod_verify"]
#: synthetic target of setup (install) problems: `RunRecord.repairs`, `StepReview.target`, repair step node_id
SETUP_TARGET = "__setup__"
ENV_NAME_PATTERN = r"^[A-Za-z_][A-Za-z0-9_]{0,127}$"

#: reasoning effort (the Agent SDK's EffortLevel); None = not passed (model default)
Effort = Literal["low", "medium", "high", "xhigh", "max"]
RESEARCH_DEFAULT_MODEL = "claude-opus-5-5"

class Position(BaseModel):
    x: float
    y: float


class _BaseNode(BaseModel):
    id: str
    name: str
    position: Position


class StartNode(_BaseNode):
    type: Literal["start"]
    trigger_label: str = "mifal:ready"
    #: node id where PR-feedback runs start (phase 2); None = second agent in flow order
    feedback_target: str | None = None


class AgentNode(_BaseNode):
    type: Literal["agent"]
    agent: str | None = None
    model: str | None = None
    #: phase 5: None = agent frontmatter `effort`, else the `default_effort` setting, else the model default
    effort: Effort | None = None
    #: read-only web access (curl GET, WebFetch); honoured only for the reviewer role
    allow_curl: bool = False
    #: git pathspec globs (e.g. ["web/**"]): the step runs only when a changed file matches; None = always
    paths: list[str] | None = None


class CheckNode(_BaseNode):
    type: Literal["check"]
    check_id: int | None = None
    #: phase 6: run the repo's check of this kind (profile → generic seed); wins over `check_id` when set
    check_kind: CheckKind | None = None


class JoinNode(_BaseNode):
    """Waits for every incoming branch; emits pass if all approved, fail if any requested changes."""

    type: Literal["join"]
    #: review loop (#213): approvals kept across fix rounds, and one fix round when nothing is blocking
    lean_review_rounds: bool = True


class EndNode(_BaseNode):
    type: Literal["end"]
    final_label: str | None = "mifal:done"
    #: False = a research end: no push, no PR; the last agent's output becomes the run's `research.md`
    deliver: bool = True


class ResearchNode(_BaseNode):
    """Phase 5: a swarm of researcher agents, one per question of the planner step that reached it (§4)."""

    type: Literal["research"]
    agent: str | None = None  # optional persona file (role researcher); None = built-in instructions
    model: str | None = RESEARCH_DEFAULT_MODEL
    effort: Effort | None = "high"
    max_agents: int = Field(10, ge=1, le=10)
    #: research steps of this node per run; afterwards the planner's `research` option is not offered
    max_rounds: int = Field(2, ge=1, le=5)
    #: adds Bash(curl:*) (GET/HEAD probes) to the researchers' tools
    allow_curl: bool = False


class ReviewNode(_BaseNode):
    """Phase 5: User review. The run waits for a person; their answer continues along `answered` (§5)."""

    type: Literal["review"]
    instructions: str | None = None  # shown above the questions / report in the review panel


class ProdVerifyNode(_BaseNode):
    """Prod verify (docs/prod.md): the "After merge" section of the workflow. It carries settings only and has no
    edges: after the merge stage merges a PR, a `verify` run deploys the merged commit and smoke-tests prod."""

    type: Literal["prod_verify"]
    #: smoke suites to run: "api" (smoke/api.yaml), "flows" (smoke/flows) and "ticket" (the ticket's own spec).
    #: Empty = all of them
    suites: list[Literal["api", "flows", "ticket"]] = Field(default_factory=list)
    #: extra wait after the deploy, before the smoke tests
    wait_s: int = Field(0, ge=0, le=3600)
    #: what to do when the verify fails; reserved for ticket 5/6 (None = the task goes to Failed)
    on_failure: str | None = None


WorkflowNode = Annotated[
    Union[StartNode, AgentNode, CheckNode, JoinNode, EndNode, ResearchNode, ReviewNode, ProdVerifyNode],
    Field(discriminator="type"),
]


class WorkflowEdge(BaseModel):
    id: str
    source: str
    target: str
    outcome: Outcome
    label: str | None = None
    max_retries: int | None = None


class DraftSaved(BaseModel):
    draft_updated_at: str


class Health(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ok: Literal[True] = True
    version: str


class AgentSummary(BaseModel):
    file: str
    name: str
    description: str
    model: str | None = None
    role: str | None = None  # phase 2: frontmatter `role` (planner|coder|reviewer|explorer)


class AgentDetail(AgentSummary):
    content: str


class CheckSummary(BaseModel):
    id: int
    path: str
    name: str
    missing: bool
    created_at: str


class CheckDetail(CheckSummary):
    content: str | None = None


FailureCategory = Literal["code", "environment"]


class CheckResult(BaseModel):
    status: Literal["pass", "fail"]
    summary: str
    details: dict[str, object] = Field(default_factory=dict)
    #: phase 6: a script may say why it failed (generated scripts: "environment" on exit code 127)
    category: FailureCategory | None = None


# =====================================================================================
# Phase 2: runtime. Mirrors the "phase 2" section of web/src/lib/api/types.ts.
# See docs/phase2.md. Timestamps are ISO 8601 UTC strings.
# =====================================================================================

#: phase 5: `waiting` = parked at a User review node (no slot, no executor; answer → queued again)
RunStatus = Literal["queued", "running", "waiting", "succeeded", "failed", "cancelled", "interrupted"]
StepStatus = Literal["pending", "running", "waiting", "succeeded", "failed", "cancelled", "interrupted", "skipped"]
RunKind = Literal["issue", "feedback", "explore", "review", "verify"]
#: per-board autonomy of Prod verify: off = no deploy, ask = a person approves each deploy, auto = deploy at once
ProdVerifyMode = Literal["off", "ask", "auto"]
Verdict = Literal["approve", "request_changes"]
FindingSeverity = Literal["blocking", "should_fix", "nice_to_have"]
AgentRole = Literal["planner", "coder", "reviewer", "explorer", "researcher", "repairer", "retro", "librarian", "orchestrator"]
RuntimeState = Literal["running", "paused", "external", "stopped"]

TICKET_PATTERN = r"^(explore|[0-9]{1,9})$"
STEP_ID_PATTERN = r"^[0-9]{2,3}-[a-z0-9-]{1,48}$"

#: error.reason values (open set; these are the ones the runtime emits)
ERROR_REASONS = (
    "retries_exhausted", "step_error", "cancelled", "no_changes", "git_error", "github_error",
    "interrupted", "invalid_workflow", "invalid_output", "verify_failed",
    "limit:agent_timeout", "limit:agent_turns", "limit:check_timeout", "limit:run_cost",
    "limit:run_duration",
)


class TokenUsage(BaseModel):
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write: int = 0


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
    kind: Literal["review", "conflict", "verify", "checks", "sendback"] = "review"
    pr_number: int
    review_id: int
    reviewer: str
    submitted_at: str
    verify_seq: int | None = None
    ci_text: str | None = None
    note: str | None = None
    failure_text: str | None = None


SEND_BACK_NOTE_MAX = 5000


class SendBackRequest(BaseModel):
    note: str

    @field_validator("note")
    @classmethod
    def _note_length(cls, v: str) -> str:
        v = v.strip()
        if not 1 <= len(v) <= SEND_BACK_NOTE_MAX:
            raise ValueError(f"The note must be 1 to {SEND_BACK_NOTE_MAX} characters")
        return v


FollowUpImpact = Literal["high", "medium", "low"]
FollowUpEffort = Literal["S", "M", "L"]
FOLLOW_UP_CATEGORY_MAX = 24


class Finding(BaseModel):
    severity: FindingSeverity
    summary: str
    file: str | None = None
    line: int | None = None
    fix: str | None = None
    #: the rank of a `nice_to_have` (optional so old verdicts load): impact, rough effort and a short category word
    impact: FollowUpImpact | None = None
    effort: FollowUpEffort | None = None
    category: str | None = None
    reviewer: str | None = None  # node name; filled in when the join merges findings
    #: what backs the claim: `path:line`, `cmd → result`, or a `tr:<id>` trace reference
    evidence: list[str] = Field(default_factory=list)

    @field_validator("category", mode="after")
    @classmethod
    def _short_category(cls, v: str | None) -> str | None:
        v = " ".join((v or "").split())[:FOLLOW_UP_CATEGORY_MAX].lower()
        return v or None


class VerdictOutput(BaseModel):
    """Structured output every reviewer step must produce."""

    verdict: Verdict
    summary: str
    findings: list[Finding] = Field(default_factory=list)
    #: the repo paths the reviewer opened beyond the diff, and the coder's claims it verified (and how);
    #: required in the schema sent to the agent (roles.VERDICT_SCHEMA), defaulted here so old files load
    files_read: list[str] = Field(default_factory=list)
    claims_checked: list[str] = Field(default_factory=list)


class DetectedCommand(BaseModel):
    command: str
    confidence: Literal["high", "medium", "low"]
    note: str = ""  # phase 6: e.g. "needs EIFO_CONFIG_FILE=config/does-not-exist.toml; ~6 min"


# ---- phase 6: knowledge drafts, env notes (docs/repo-knowledge.md §1, §9) -----------------------------

KnowledgeDestination = Literal["claude_md", "memory"]
MemoryType = Literal["project", "reference", "feedback"]
#: CLAUDE.md section hints for learnings (`## <section>`); free text is accepted, these are suggested
CLAUDE_MD_SECTIONS: tuple[str, ...] = ("Commands", "Testing", "Setup", "Layout", "Conventions", "Gotchas", "Notes")


class LearningDraft(BaseModel):
    """A reusable fact an agent proposes (explorer / repairer / retro). Becomes a raw brain entry for the librarian."""

    title: str = Field(..., min_length=1, max_length=120)
    body_md: str = Field(..., min_length=1, max_length=8000)
    destination: KnowledgeDestination = "memory"  # the agent's suggestion: private facts → memory
    section: str | None = Field(None, max_length=60)  # CLAUDE.md section hint
    memory_type: MemoryType = "project"
    description: str = Field("", max_length=200)  # memory index hook; "" → derived from the body's first line


class EnvVarNote(BaseModel):
    """An environment variable the repo needs (names only, never values)."""

    name: str = Field(..., pattern=ENV_NAME_PATTERN)
    purpose: str = Field("", max_length=300)
    required_for: list[Literal["install", "test", "lint", "typecheck", "build", "agents"]] = Field(default_factory=list)
    secret: bool = False


class ExplorerOutput(BaseModel):
    """Structured output of the explorer agent (docs/phase2.md §9, docs/repo-knowledge.md §2)."""

    summary_md: str  # becomes .mifal/context/repo.md
    stack: list[str] = Field(default_factory=list)
    commands: dict[Literal["test", "lint", "typecheck", "build"], DetectedCommand] = Field(
        default_factory=dict
    )
    conventions_md: str = ""
    role_notes: dict[Literal["planner", "coder", "reviewer"], str] = Field(default_factory=dict)
    reviewers: list[Literal["code", "ui", "ux", "security"]] = Field(
        default_factory=lambda: ["code", "ui", "ux", "security"]
    )
    # phase 6
    install: DetectedCommand | None = None
    env: list[EnvVarNote] = Field(default_factory=list)
    setup_files: list[str] = Field(default_factory=list)  # extra setup paths/globs (DEFAULT_SETUP_GLOBS are implied)
    claude_md: str = ""  # public-safe CLAUDE.md draft; "" when the repo already has one
    learnings: list[LearningDraft] = Field(default_factory=list)


# ---- phase 6: repo profile, baseline, setup, repair (docs/repo-knowledge.md §1-§7) --------------------

CommandStatus = Literal["pass", "fail", "error", "skipped", "unverified"]
ProfileStatus = Literal["verified", "partial", "failed", "unverified"]
CheckSource = Literal["profile", "generic", "pinned"]
StepFailureCategory = Literal["code", "environment", "preexisting"]


class VerifiedCommand(BaseModel):
    kind: Literal["install", "test", "lint", "typecheck", "build"]
    command: str
    status: CommandStatus = "unverified"
    exit_code: int | None = None
    duration_ms: int | None = None
    output_tail: str = ""  # ≤ 4 KB, redacted
    check_path: str | None = None  # .mifal/checks/<path>; None for install
    confidence: Literal["high", "medium", "low"] = "medium"
    note: str = ""


class RepoProfile(BaseModel):
    """`.mifal/context/profile.json`: how this repo installs and runs its checks, verified on the base commit."""

    schema_version: Literal[1] = 1
    status: ProfileStatus
    verified_at: str | None = None  # None = bootstrapped, never verified
    base_branch: str | None = None
    base_sha: str | None = None
    setup_files: list[str] = Field(default_factory=list)
    setup_fingerprint: str = ""  # "" = unknown (bootstrapped): the first re-verify check finds it stale
    install: VerifiedCommand | None = None
    commands: dict[CheckKind, VerifiedCommand] = Field(default_factory=dict)
    env: list[EnvVarNote] = Field(default_factory=list)
    explore_run: RunRef | None = None  # the explore run that verified it


class RepoProfileView(BaseModel):
    profile: RepoProfile | None
    #: setup fingerprint at origin/<base> (last computed) differs from the profile's
    stale: bool = False
    checked_at: str | None = None  # when the fingerprint was last computed
    verifying: bool = False  # an explore run is queued or running
    explore_run: RunRef | None = None  # that run


class ExploreRequest(BaseModel):
    mode: Literal["full", "verify"] = "full"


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


RepairFix = Literal["check_command", "install_command", "env_vars", "code", "none"]


class RepairOutput(BaseModel):
    """Structured output of a Repair step (role repairer)."""

    diagnosis_md: str
    cause: Literal["environment", "check_script", "setup", "code", "unknown"] = "unknown"
    fix: RepairFix = "none"
    command: str | None = None  # the working check command (check_command) or install command (install_command)
    env_needed: list[str] = Field(default_factory=list)  # names the user must allow (fix env_vars)
    verified: bool = False  # the repairer ran `command` and it passed
    learnings: list[LearningDraft] = Field(default_factory=list)
    #: "flake": the failure is intermittent and the check should simply be run again (nothing is fixed);
    #: "fault": a real problem; "unknown": no statement (also what older outputs mean)
    verdict: Literal["flake", "fault", "unknown"] = "unknown"


class RepairRecord(BaseModel):
    """`StepRecord.repair` of a repair step: what the runtime did with the RepairOutput."""

    target: str  # check node id or SETUP_TARGET
    output: RepairOutput | None = None
    applied: bool = False
    applied_summary: str = ""  # "Rewrote eifo-test.sh: uv run pytest …"
    check_path: str | None = None  # the script written (check_command)


LearningTrigger = Literal["failure", "repair", "answer", "observation"]


class RetroLearning(LearningDraft):
    """A retro learning (docs/brain.md §3): what produced the fact, and 1-3 evidence items the runtime checks."""

    trigger: LearningTrigger
    #: `path:line`, `` `command` → result ``, or `tr:<id>` / `ev:<id>` / a step id of the run
    evidence: list[str] = Field(..., min_length=1, max_length=3)
    #: an `observation` that restates an open candidate of the brain: that candidate's id
    same_as: str | None = Field(None, max_length=80)

    @field_validator("evidence")
    @classmethod
    def _evidence_items(cls, items: list[str]) -> list[str]:
        out = [" ".join(i.split())[:300] for i in items if isinstance(i, str) and i.strip()]
        if not out:
            raise ValueError("a learning needs at least one evidence item")
        return out


class RetroOutput(BaseModel):
    learnings: list[RetroLearning] = Field(default_factory=list, max_length=5)


class RetroRecord(BaseModel):
    """`RunRecord.retro`: the post-run learnings pass (§9)."""

    status: Literal["running", "succeeded", "failed", "skipped"]
    cost_usd: float = 0.0
    items: list[str] = Field(default_factory=list)  # raw brain entry ids created
    error: str | None = None
    finished_at: str | None = None


# ---- phase 6: CLAUDE.md PR result, env candidates (docs/repo-knowledge.md §8, §9) ------------------------

class KnowledgePrResult(BaseModel):
    pr: PrRef
    items: list[str]  # titles of the team notes added


class EnvCandidate(BaseModel):
    """A name the user may allow for agents and checks (values never leave the server)."""

    name: str
    in_dotenv: bool = False
    in_environ: bool = False
    allowed: bool = False
    suggested: bool = False  # named by the profile's env notes
    purpose: str = ""
    secret: bool = False


# ---- phase 5: planner / research / review (docs/research-review.md) --------------------------------

RiskLevel = Literal["low", "medium", "high"]
#: deep: the deep-research planner hands the topic to one long investigation (an `deep` edge, see docs/research-workflow.md)
PlannerNext = Literal["code", "research", "ask", "deep"]
ReviewKind = Literal["questions", "verify", "approval", "environment", "ticket_changed", "overlap"]  # environment: phase 6 §6; ticket_changed: #205; overlap: #206
MAX_PLANNER_QUESTIONS = 10


class Risk(BaseModel):
    level: RiskLevel
    note: str = Field("", max_length=300)


class ToggleDecision(BaseModel):
    """The planner's call to ship a change behind a feature toggle (`docs/toggles.md`)."""

    name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,99}$")
    reason: str = Field("", max_length=300)


OverlapKind = Literal["same_change", "touches_same_code"]


class Overlap(BaseModel):
    """A ticket in flight that overlaps this one (issue #206). same_change: it does what this ticket would;
    touches_same_code: it changes the same files or symbols."""

    ticket: int
    files: list[str] = Field(default_factory=list)
    kind: OverlapKind
    note: str = Field("", max_length=300)


class PlannerOutput(BaseModel):
    """Structured output of every planner step (`planner.json`; `plan_md` also goes to output.md)."""

    plan_md: str = ""  # optional: the plan normally lives in plan.md in the step folder
    risk: Risk
    next: PlannerNext = "code"
    research_questions: list[str] = Field(default_factory=list)  # next=research: 1..max_agents
    questions: list[str] = Field(default_factory=list)  # next=ask: 1..MAX_PLANNER_QUESTIONS (for the user)
    toggle: ToggleDecision | None = None  # set: the new behaviour ships behind this feature toggle
    migration: bool = False  # the change has a schema or data migration (needs a downgrade and a rollback plan)
    migration_reason: str = Field("", max_length=300)  # one line: which migration
    overlaps: list[Overlap] = Field(default_factory=list)  # tickets in flight that overlap this one (issue #206)


class ResearchSource(BaseModel):
    title: str = ""
    url: str


class ResearchFinding(BaseModel):
    """Structured output of one research sub-agent."""

    answer_md: str
    sources: list[ResearchSource] = Field(default_factory=list)
    confidence: Literal["low", "medium", "high"] = "medium"


class ResearchItem(BaseModel):
    """One entry of a research step's `research.json`."""

    index: int  # 1-based, = the sub-agent number
    question: str
    finding: ResearchFinding | None = None  # None = that agent failed


class StepReview(BaseModel):
    """`StepRecord.review` and `review.json` of a User review step."""

    kind: ReviewKind
    questions: list[str] = Field(default_factory=list)  # kind questions
    source_step: str | None = None  # the step whose output is reviewed (planner / coder / other parent)
    instructions: str | None = None
    comment_id: int | None = None  # the GitHub issue comment that asks
    comment_at: str | None = None
    answers: list[str] = Field(default_factory=list)  # one per question ("" = skipped)
    note: str = ""
    answered_at: str | None = None
    answered_by: str | None = None  # GitHub login, or None for an answer in mifal
    answer_source: Literal["ui", "github"] | None = None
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
    #: link to the review comment on GitHub ("Reply on GitHub instead"); computed when served, never stored
    comment_url: str | None = None


class AnswerReviewRequest(BaseModel):
    answers: list[str] = Field(default_factory=list, max_length=MAX_PLANNER_QUESTIONS)
    note: str = Field("", max_length=8000)


class CloseReviewRequest(BaseModel):
    note: str = Field("", max_length=8000)


class CloseFailedRequest(BaseModel):
    """Close a failed task: the optional reason goes to the repo's log history only."""

    reason: str = Field("", max_length=2000)


def _legacy_workflow_slug(name: str) -> str:
    """The workflow id phase-4 migration gives a phase-3 factory name (`initialize.slug_workflow_id`)."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:64].strip("-") or "workflow"


def _map_factory_name(data: Any, *, with_version: bool) -> Any:
    """Read-time compatibility: a phase-3 `factory_name` becomes `workflow_id` (slug) [+ `workflow_version` 1]."""
    if isinstance(data, dict) and "factory_name" in data:
        data = dict(data)
        name = data.pop("factory_name")
        if name and not data.get("workflow_id"):
            data["workflow_id"] = _legacy_workflow_slug(name)
            if with_version and data.get("workflow_version") is None:
                data["workflow_version"] = 1
    return data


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


class RuntimeLimits(BaseModel):
    agent_timeout_s: int = Field(1200, ge=30, le=86400)
    agent_max_turns: int = Field(60, ge=1, le=1000)
    check_timeout_s: int = Field(600, ge=5, le=86400)
    run_max_cost_usd: float = Field(5.0, gt=0, le=1000)
    run_max_duration_s: int = Field(7200, ge=60, le=7 * 86400)


class RuntimeSettings(BaseModel):
    """`runtime:` section of .mifal/config.yaml (phase 3+: the effective settings, global ⊕ repo)."""

    repo: str | None = Field(None, pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")  # None = from origin
    #: None = repo default branch. A git ref name; never starts with "-" (it reaches `git fetch` as an argument)
    base_branch: str | None = Field(None, pattern=r"^[A-Za-z0-9_][A-Za-z0-9._/-]{0,199}$")
    poll_interval_s: int = Field(30, ge=5, le=3600)
    max_concurrent: int = Field(3, ge=1, le=10)
    #: test and build checks, baselines, merge stage and restack tests running at once across every repo on this machine (runtime/check_slots.py)
    max_concurrent_checks: int = Field(2, ge=1, le=20)
    default_model: str = Field("claude-sonnet-5-5", pattern=r"^[A-Za-z0-9][A-Za-z0-9._:\[\]/-]{0,99}$")
    default_effort: Effort | None = None  # phase 5
    limits: RuntimeLimits = Field(default_factory=RuntimeLimits)
    #: phase 6 (docs/repo-knowledge.md §8, §9)
    env_allow: list[str] = Field(default_factory=list)
    learn_from_runs: bool = True
    #: phase 7 (docs/brain.md): the brain vault ("" = <mifal home>/brain; $MIFAL_BRAIN_DIR overrides)
    brain_dir: str = ""
    #: multiple nodes (GlobalSettings.node_name / auto_take_authors)
    node_name: str = ""
    auto_take_authors: list[str] = Field(default_factory=list)
    #: umbrellas (docs/workflows.md, "Umbrellas"): `umbrellas` is the global toggle `mifal-167-umbrellas`;
    #: `stack_umbrellas` is read by the stacked-umbrella runs
    umbrellas: bool = False
    stack_umbrellas: bool = True
    #: "Only mifal changes labels": every hand edit of a mifal label on GitHub is reverted (adding the trigger still starts)
    labels_locked: bool = False
    #: days a finished run's worktree is kept before the cleanup removes it (docs/phase2.md §4)
    worktree_keep_days: int = Field(3, ge=0, le=365)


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


class StepRecord(BaseModel):
    schema_version: Literal[1] = 1
    id: str  # "04-coder"
    index: int  # 1-based start order
    node_id: str
    node_type: StepNodeType
    node_name: str
    agent: str | None = None
    check_id: int | None = None
    check_path: str | None = None
    #: phase 6 (docs/repo-knowledge.md §3, §6, §7)
    check_kind: CheckKind | None = None
    check_source: CheckSource | None = None
    failure_category: StepFailureCategory | None = None
    baseline: BaselineRef | None = None
    repair: RepairRecord | None = None
    role: AgentRole | None = None
    model: str | None = None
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
    #: deploy | smoke | outcome: the step the run is at (the board column)
    phase: Literal["deploy", "smoke", "outcome"] = "deploy"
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


class StackHold(BaseModel):
    """Why a stacked run is paused: the blocker (the ticket the stack broke at) failed."""

    blocker: int
    reason: str
    since: str


class ReplacedPr(BaseModel):
    """A run's push replaced the head of an open PR with a commit that does not build on it (docs/merge-stage.md).
    `ref` is where the old head was kept (set when the run reset the branch itself)."""

    pr: int
    old_head: str
    new_head: str | None = None
    ref: str | None = None


class RunRecord(BaseModel):
    """`.mifal/runtime/<ticket>/runs/<seq>/run.json`."""

    schema_version: Literal[1] = 1
    ticket: str
    seq: int
    kind: RunKind
    status: RunStatus = "queued"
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
    status_comment_id: int | None = None
    resume_of: RunRef | None = None
    feedback: FeedbackRef | None = None
    explore: ExploreResult | None = None
    limits: RuntimeLimits = Field(default_factory=RuntimeLimits)
    #: phase 5: the latest planner risk of the run; the User review step the run is parked at (status waiting)
    risk: Risk | None = None
    waiting_step: str | None = None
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
    #: the branch this run reset held an open PR; the old head is kept at `replaced.ref`
    #: (filled by the start of the run, completed by the delivery when the push replaced the PR head)
    replaced: ReplacedPr | None = None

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
        "pr.replied", "git.commit", "git.push", "limit.hit", "error", "info",
        "stack.restacked", "stack.retargeted", "stack.paused", "stack.resumed", "label.request",
        "label.reverted",
    ]
    message: str
    data: dict[str, object] = Field(default_factory=dict)
    #: unique entry ID (docs/logging.md); None in files written before IDs existed
    id: str | None = None
    #: related entries as `kind:id` references
    refs: list[str] = Field(default_factory=list)


TraceKind = Literal[
    "prompt", "text", "thinking", "tool_use", "tool_result", "system", "result", "error", "limit"
]


class TraceResultData(BaseModel):
    """`data` of a `result` trace entry (the agent's final ResultMessage). Every runner writes exactly these keys."""

    subtype: str  # "success" | "error_max_turns" | "error_max_budget_usd" | "error_during_execution" | …
    is_error: bool = False
    cost_usd: float = 0.0
    usage: TokenUsage = Field(default_factory=TokenUsage)
    num_turns: int | None = None
    duration_ms: int | None = None
    stop_reason: str | None = None
    terminal_reason: str | None = None
    session_id: str | None = None


class TraceEntry(BaseModel):
    """One line of trace.jsonl."""

    seq: int  # 0-based line number
    ts: str
    kind: TraceKind
    text: str | None = None
    tool: str | None = None  # tool_use / tool_result: tool name
    tool_use_id: str | None = None
    input: dict[str, object] | None = None  # tool_use
    is_error: bool | None = None  # tool_result
    truncated: bool = False
    blob: str | None = None  # "blobs/3.txt" when truncated
    bytes: int | None = None  # full size when truncated
    #: result: `TraceResultData`; prompt: {system_prompt, model, tools}; system: SDK payload; limit: {limit}
    data: dict[str, object] | None = None
    #: unique entry ID (docs/logging.md); None in files written before IDs existed
    id: str | None = None
    #: related entries as `kind:id` references (a tool_result points at its tool_use)
    refs: list[str] | None = None


class CheckRunResult(CheckResult):
    exit_code: int | None = None
    duration_ms: int = 0
    error: str | None = None  # crash / invalid JSON / timeout explanation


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
    waiting_step: str | None = None  # phase 5
    waited_ms: int = 0  # phase 5: finished waits at User reviews (excluded from duration_ms)
    verify: VerifyInfo | None = None  # `verify` runs: the release and prod link
    stack_on: int | None = None  # stacked umbrellas: the sub-ticket this run is stacked on
    stack_hold: StackHold | None = None  # the stack is paused ("Blocker #N failed")

    @model_validator(mode="before")
    @classmethod
    def _legacy(cls, data: Any) -> Any:
        return _map_factory_name(data, with_version=True)


class BoardColumn(BaseModel):
    #: phase 5: "review" = every User review node of the workflow in one column
    id: str  # "backlog" | "ready" | "node:<id>" | "group:<join id>" | "review" | "done" | "deploying" | "verifying" | "verified" | "failed"
    kind: Literal["backlog", "ready", "node", "group", "review", "done", "deploying", "verifying", "verified", "failed"]
    title: str
    node_ids: list[str] = Field(default_factory=list)
    node_type: NodeType | None = None  # node columns
    count: int = 0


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
    branches: list[BranchStatus] = Field(default_factory=list)
    error: RunError | None = None
    pr: PrRef | None = None
    risk: Risk | None = None  # phase 5
    review: CardReview | None = None  # phase 5
    waited_ms: int = 0  # phase 5: excluded from live elapsed time (started_at → now − waited_ms)
    #: phase 5: research step running: "Research 4/6" (agents finished / total)
    research: tuple[int, int] | None = None
    #: stacked umbrellas: the sub-ticket this run is stacked on; `stack_hold` = paused ("Blocker #N failed")
    stack_on: int | None = None
    stack_hold: StackHold | None = None


class CardVerify(BaseModel):
    """The card's Prod verify run (docs/prod.md): where it is, the release and the prod link."""

    seq: int
    status: RunStatus
    phase: Literal["deploy", "smoke", "outcome"] = "deploy"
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


class BlockerRef(BaseModel):
    """An open issue blocking another one (GitHub "blocked by"; may live in another repo)."""

    repo: str  # owner/name
    number: int
    state: Literal["open", "closed"] = "open"
    url: str = ""
    title: str = ""


MergeMethod = Literal["merge", "squash", "rebase"]
MergeRule = Literal["auto", "review"]
MergeOutcomeKind = Literal[
    "merged", "needs_review", "conflict", "resolving", "checks", "pending", "blocked", "behind", "draft", "unknown", "error",
    "sha_mismatch", "merging", "merge_failed", "train", "base_red",
]


#: a GitHub login (a bot's ends in "[bot]")
GitHubLogin = Annotated[str, Field(pattern=r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})(?:\[bot\])?$")]


class MergeRules(BaseModel):
    """Per-board merge rules: what the merge manager does with a PR of each risk level."""

    method: MergeMethod = "squash"
    levels: dict[RiskLevel, MergeRule] = Field(
        default_factory=lambda: {"low": "auto", "medium": "review", "high": "review"}
    )
    #: GitHub logins whose issues may merge by an `auto` rule. Everyone else's need a review mark at every risk level;
    #: an empty list means nothing auto-merges. Never saved: the GitHub account mifal runs as
    auto_authors: list[GitHubLogin] = Field(default_factory=list, max_length=100)
    #: when the only blocker is running checks, re-check in the background and merge once they pass
    wait_for_checks: bool = False
    #: a red CI check: rerun the failed jobs once per head when no test failed, and send a failing test the PR touches
    #: back to the Coder once per head (docs/merge-stage.md). Off: the stage just fails
    auto_ci_recovery: bool = True
    #: merge only a PR whose head contains the current base branch (checked with local git after a fetch, at the start of
    #: the merge stage and again right before the merge); a branch that is behind is rebased first. Off: the stage
    #: rebases only when GitHub reports a conflict or `behind` (docs/merge-stage.md)
    require_up_to_date: bool = True
    #: the merge stage's hard ceiling when it waits for the GitHub checks, in minutes (docs/merge-stage.md)
    checks_max_wait_min: int = Field(60, ge=5, le=240)
    #: checks that must be present and green on the head before a merge (docs/merge-stage.md). Enforced only for names
    #: the base branch's head also has, so a repo whose CI job is named otherwise is not blocked
    required_checks: list[str] = Field(default_factory=lambda: ["test"], max_length=20)

    @field_validator("required_checks")
    @classmethod
    def _clean_required(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for name in v:
            name = name.strip()
            if name and name not in out:
                out.append(name)
        return out

    @field_validator("auto_authors")
    @classmethod
    def _dedupe_authors(cls, v: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for login in v:
            if login.lower() not in seen:
                seen.add(login.lower())
                out.append(login)
        return out


class BaseHealth(BaseModel):
    """The checks on the head commit of the base branch (docs/merge-stage.md, "Red main")."""

    sha: str
    short_sha: str
    branch: str = ""
    state: Literal["green", "running", "red", "none"]
    #: merging into the base is paused (red and not overridden)
    paused: bool = False
    overridden: bool = False
    checks_failed: list[str] = Field(default_factory=list)
    run_id: int | None = None
    run_url: str = ""


class BaseHealthOverride(BaseModel):
    sha: str


class MergeOutcome(BaseModel):
    number: int  # issue number
    pr: int
    outcome: MergeOutcomeKind
    detail: str = ""
    checks: str = ""  # a merged outcome: the checks accepted on the head ("test, lint on abc1234"); empty = a repo without CI


class MergeRunResult(BaseModel):
    workflow: str
    outcomes: list[MergeOutcome] = Field(default_factory=list)


class ReviewedRequest(BaseModel):
    reviewed: bool = True


class MergeRequest(BaseModel):
    number: int | None = Field(None, ge=1)  # one task only; None = every task of the board


StackState = Literal[
    "queued", "waiting_blocker", "waiting_slot", "coding", "in_review", "restacking", "ready_to_merge", "merged",
    "paused", "closed_not_planned",
]


class SubTicket(BaseModel):
    """One sub-ticket of an umbrella as the board shows it (docs/workflows.md, "Stack UI")."""

    number: int
    title: str
    url: str
    state: Literal["open", "closed"]
    stack_state: StackState
    #: the sibling sub-tickets it is blocked by (open or not); the first is its parent in the stack tree
    blocked_by: list[int] = Field(default_factory=list)
    #: the sub-ticket its run is stacked on right now (None = not stacked)
    stack_on: int | None = None
    run_seq: int | None = None
    pr: int | None = None
    stack_hold: StackHold | None = None


class StackRef(BaseModel):
    """A run next to this one in a stack (the run page strip)."""

    number: int
    title: str = ""
    url: str = ""
    state: Literal["open", "closed"] = "open"
    stack_state: StackState
    run_seq: int | None = None


class RunStack(BaseModel):
    #: the blocker this run is stacked on (below), and the runs stacked on it (above)
    on: StackRef | None = None
    above: list[StackRef] = Field(default_factory=list)


class BoardCard(BaseModel):
    number: int
    title: str
    url: str
    state: Literal["open", "closed"]
    labels: list[str]
    author: str | None
    assignees: list[str]
    created_at: str
    updated_at: str
    column: str  # BoardColumn.id
    queue_pos: float | None = None
    #: a flaky-test fix: sorted after every other Ready card (docs/flaky-tests.md)
    low_priority: bool = False
    run: CardRun | None = None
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


class RuntimeStatus(BaseModel):
    state: RuntimeState
    external_owner: str | None = None  # "mifal run · pid 123 · host"
    #: phase 4: ids of active workflows
    active_workflows: list[str] = Field(default_factory=list)
    repo: str | None
    running: int = 0
    queued: int = 0
    max_concurrent: int = 3
    last_sync_at: str | None = None
    sync_error: str | None = None
    #: `MIFAL_POLL_INTERVAL_S` when set: the engine polls at this interval instead of `poll_interval_s`
    poll_interval_override_s: int | None = None
    #: blockers shown as "Setup needed": "no_active_workflow" | "no_repo" | "gh_missing" | "gh_auth" | "git_missing"
    needs_setup: list[str] = Field(default_factory=list)
    #: phase 6: `.mifal/context/profile.json` exists (the board's "Verify" banner renders with the board, no extra
    #: request and no layout shift); None = unknown
    has_profile: bool | None = None
    #: stacked umbrellas: umbrella number -> queued sub-ticket runs that wait only for a slot
    waiting_for_slot: dict[int, int] = Field(default_factory=dict)


class Board(BaseModel):
    repo: str | None
    #: phase 4: the workflow this board belongs to, and its active version
    workflow: str | None = None
    workflow_version: int | None = None
    columns: list[BoardColumn]
    cards: list[BoardCard]
    runtime: RuntimeStatus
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


class MergeStageStep(BaseModel):
    """One step of a merge stage (Rebase, Tests, Push, Checks, Merge, ...), timed like a run step."""

    name: str
    status: Literal["running", "succeeded", "failed", "skipped"]
    detail: str = ""
    started_at: str | None = None
    finished_at: str | None = None  # None while the step runs


class MergeStageCi(BaseModel):
    """What the CI run of a merge stage showed (docs/merge-stage.md): the failing tests, where, and what mifal did."""

    test_ids: list[str] = Field(default_factory=list)  # failed even after the in-job retry
    job: str = ""
    run_url: str = ""
    excerpt: str = ""  # at most 2 KB
    triage: str = ""  # "reran the failed jobs (1 of 1)", "sent back to the Coder", "failed on tests this PR does not touch"


class MergeStageRecord(BaseModel):
    """One merge stage of a task, kept as `merge/stages/<n>.json` (docs/merge-stage.md)."""

    n: int
    status: Literal["running", "succeeded", "failed"]
    pr: int
    head: str = ""
    category: str | None = None
    detail: str = ""
    cost_usd: float = 0.0
    tokens: TokenUsage = Field(default_factory=TokenUsage)
    started_at: str | None = None
    finished_at: str | None = None
    run_seq: int | None = None  # the run whose PR the stage merges
    steps: list[MergeStageStep] = Field(default_factory=list)
    resolve_dirs: list[str] = Field(default_factory=list)  # `merge/resolve-<k>`, relative to the ticket directory
    ci: MergeStageCi | None = None
    waiting: bool = False  # timed out with the checks still running: the card shows Waiting for CI, not Merge failed
    cause: str | None = None  # "github": GitHub did not answer (the tick retries it once)
    summary: str | None = None  # the one-line summary of a failed stage (merge_summary.py)


class RunDetail(BaseModel):
    record: RunRecord
    workflow: WorkflowGraph | None  # snapshot (None for explore runs)
    columns: list[BoardColumn]  # flow strip layout (node/group columns only)
    run_dir: str  # relative to the project root, for "copy path"
    #: node id -> typical duration (ms) of a running test check, from earlier runs (drives the progress bar)
    step_estimates: dict[str, int] = Field(default_factory=dict)
    #: the merge stages of this run's PR, oldest first (failed and retried ones too)
    merge_stages: list[MergeStageRecord] = Field(default_factory=list)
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


class TracePage(BaseModel):
    entries: list[TraceEntry]
    next_offset: int
    done: bool  # step finished and no more lines


class RetryRequest(BaseModel):
    mode: Literal["scratch", "resume"]
    #: resume only: the earlier run of this issue to resume from (None = the latest run)
    from_seq: int | None = Field(None, ge=1)
    #: the board the caller saw (with `workflow`): a stale card answers `409 stale`
    workflow: WorkflowId | None = None
    expect: ExpectedCard | None = None
    #: scratch only: the person confirmed "This replaces the work on PR #N"
    confirm_replace: bool = False


class ValidationIssue(BaseModel):
    severity: Literal["error", "warning"]
    code: str
    message: str
    node_id: str | None = None
    edge_id: str | None = None


class ActivationError(BaseModel):
    detail: str
    issues: list[ValidationIssue]


class DoctorCheck(BaseModel):
    id: str  # "git" | "repo" | "gh" | "gh_auth" | "sdk" | "claude_auth" | "workflow" | "disk"
    label: str
    status: Literal["ok", "warn", "error"]
    detail: str
    fix: str | None = None  # a command or short instruction


class DoctorReport(BaseModel):
    checks: list[DoctorCheck]
    ok: bool


class ServerEvent(BaseModel):
    type: Literal["board", "run", "step", "trace", "runtime", "repos", "workflows", "types", "knowledge", "profile", "brain", "update", "features"]
    #: phase 4: `board` events: the workflow whose board changed (None = every board of the repo)
    workflow: str | None = None
    #: phase 3: the repo id the event belongs to (None only for the global `repos` event)
    repo: str | None = None
    ticket: str | None = None
    seq: int | None = None
    step: str | None = None
    offset: int | None = None
    agent: int | None = None  # phase 5: `trace` of a research sub-agent
    light: bool | None = None  # `runtime` heartbeat: only the sync time changed


# =============================================================================================
# Phase 3: multi-repo (docs/multirepo.md)
# =============================================================================================

REPO_ID_PATTERN = r"^[a-z0-9][a-z0-9-]{0,39}$"
REPO_ID_RE = re.compile(REPO_ID_PATTERN)
RepoId = Annotated[str, Field(pattern=REPO_ID_PATTERN)]
GITHUB_SLUG_PATTERN = r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$"
MODEL_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:\[\]/-]{0,99}$"
BRANCH_PATTERN = r"^[A-Za-z0-9_][A-Za-z0-9._/-]{0,199}$"

#: phase-2 RuntimeSettings defaults; a migrated `runtime:` key equal to one of these is dropped (inherits)
PHASE2_DEFAULTS: dict[str, object] = {
    "poll_interval_s": 30,
    "max_concurrent": 3,
    "default_model": "claude-sonnet-5-5",
    "limits": RuntimeLimits().model_dump(),
}
DEFAULT_REPO_MAX_CONCURRENT = 1


class ChatSettings(BaseModel):
    """Chat integrations (docs/chat.md). Secrets (the bot token) and the allow-list live in the env, not here."""

    telegram_enabled: bool = False


class ChatServiceStatus(BaseModel):
    name: str
    enabled: bool
    #: disabled | running | missing_token | error
    state: Literal["disabled", "running", "missing_token", "error"]
    token_configured: bool = False
    allowed_count: int = 0
    error: str | None = None
    #: "@username" of the bot, once a check has seen it (run when the service starts, and by `POST /api/chat/reload`)
    bot_username: str | None = None
    #: ISO time of the last successful call; with `error` set it says how long the service has been failing
    last_ok_at: str | None = None
    #: seconds the service is rate-limited for (Telegram's retry_after), when it is
    retry_after_s: int | None = None


class ChatStatus(BaseModel):
    """`GET /api/chat/status`: never carries the token or the allowed ids."""

    services: list[ChatServiceStatus] = Field(default_factory=list)
    #: env var names and the dotenv file the integration reads (for the settings page hint)
    env_file: str = ""
    token_env: str = ""
    allowed_env: str = ""


NODE_NAME_PATTERN = r"^([a-z0-9][a-z0-9._-]{0,62})?$"
DEFAULT_AUTO_TAKE_AUTHORS = ["barak.bloch@gmail.com", "barakbl"]


class GlobalSettings(BaseModel):
    """Global defaults (`settings.global_settings` in ~/.mifal/mifal.db)."""

    poll_interval_s: int = Field(30, ge=5, le=3600)
    #: cap on concurrently running runs across every repo
    max_concurrent_total: int = Field(2, ge=1, le=50)
    #: check scripts (test suites, builds) running at once across every repo: each one can load every core
    max_concurrent_checks: int = Field(2, ge=1, le=20)
    default_model: str = Field("claude-sonnet-5-5", pattern=MODEL_PATTERN)
    default_effort: Effort | None = None  # phase 5
    limits: RuntimeLimits = Field(default_factory=RuntimeLimits)
    learn_from_runs: bool = True  # phase 6: the post-run retro proposes learnings
    brain_dir: str = Field("", max_length=1000)  # phase 7: "" = <mifal home>/brain
    #: read by `mifal ui` at start (changing them needs a restart)
    host: str = Field("127.0.0.1", min_length=1, max_length=255)
    port: int = Field(8765, ge=1, le=65535)
    #: self-update of mifal's own checkout (docs/self-update.md): off | notify (banner) | auto (when idle)
    self_update: Literal["off", "notify", "auto"] = "notify"
    self_update_interval_s: int = Field(120, ge=30, le=86400)
    chat: ChatSettings = Field(default_factory=ChatSettings)
    #: the board merge manager (merge_manager.py): off by default, since it merges PRs on GitHub. Off hides it on the
    #: board and the API and chat commands refuse it
    merge_manager: bool = False
    #: kill switch: while on, no verify run deploys (docs/prod.md); runs wait before the deploy
    pause_deploys: bool = False
    #: the style of the TL;DR summary the built-in `tldr` skill adds to chat replies while it is On (docs/skills.md)
    tldr_style: Literal["technical", "human"] = "technical"
    #: this machine's name when several mifal nodes share a repo (docs/workflows.md §Multiple nodes); "" = one node,
    #: no claiming
    node_name: str = Field("", pattern=NODE_NAME_PATTERN)
    #: issue authors whose Ready tasks a node takes by itself (GitHub login or email, case-insensitive); other
    #: authors' tasks are only taken when moved by hand. Only used when `node_name` is set
    auto_take_authors: list[str] = Field(default_factory=lambda: list(DEFAULT_AUTO_TAKE_AUTHORS), max_length=50)


class UpdateCommit(BaseModel):
    sha: str
    subject: str


class UpdateState(BaseModel):
    """`GET /api/update`: where the self-update of mifal's own checkout stands."""

    status: Literal["unavailable", "up_to_date", "available", "blocked", "waiting", "applying", "failed", "done"]
    mode: Literal["off", "notify", "auto"] = "notify"
    #: unavailable / blocked: why
    reason: str | None = None
    #: blocked: not_on_base | dirty | local_commits | manual_deps
    blocker: str | None = None
    #: blocked (manual_deps): the command to run by hand
    command: str | None = None
    behind: int = 0
    commits: list[UpdateCommit] = Field(default_factory=list)
    current: str | None = None
    target: str | None = None
    #: the pending change touches server/ (a restart is needed) / only web/ (reload the page afterwards)
    needs_restart: bool = False
    needs_reload: bool = False
    #: waiting: runs still running
    running: int = 0
    #: waiting: merge stages still running
    merging: int = 0
    #: applying: the current step
    step: str | None = None
    error: str | None = None
    #: one per server process: a client that sees it change knows the restarted server is up
    boot_id: str | None = None


class RuntimeLimitsOverride(BaseModel):
    """Per-repo limit overrides; None = inherit the global value."""

    agent_timeout_s: int | None = Field(None, ge=30, le=86400)
    agent_max_turns: int | None = Field(None, ge=1, le=1000)
    check_timeout_s: int | None = Field(None, ge=5, le=86400)
    run_max_cost_usd: float | None = Field(None, gt=0, le=1000)
    run_max_duration_s: int | None = Field(None, ge=60, le=7 * 86400)


class RepoSettings(BaseModel):
    """`runtime:` section of <repo>/.mifal/config.yaml. Every None inherits (global, or the built-in default)."""

    repo: str | None = Field(None, pattern=GITHUB_SLUG_PATTERN)  # None = from origin
    base_branch: str | None = Field(None, pattern=BRANCH_PATTERN)  # None = repo default branch
    max_concurrent: int | None = Field(None, ge=1, le=10)  # None = DEFAULT_REPO_MAX_CONCURRENT
    default_model: str | None = Field(None, pattern=MODEL_PATTERN)
    default_effort: Effort | None = None  # phase 5; None = inherit
    limits: RuntimeLimitsOverride = Field(default_factory=RuntimeLimitsOverride)
    #: phase 4: takes bare-trigger-label issues when several workflows share the label; None = first active `dev`
    default_workflow: str | None = Field(None, pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")
    #: phase 6: env var names (from the main checkout's .env / mifal's environment) passed to agents and checks
    env_allow: list[Annotated[str, Field(pattern=ENV_NAME_PATTERN)]] = Field(default_factory=list, max_length=50)
    learn_from_runs: bool | None = None  # None = inherit GlobalSettings.learn_from_runs
    #: stacked umbrella runs (docs/workflows.md, "Umbrellas"); None = the default, on
    stack_umbrellas: bool | None = None
    #: "Only mifal changes labels" (docs/workflows.md §4); None = the default, off
    labels_locked: bool | None = None
    #: days to keep the worktree of a finished run; None = the default, 3
    worktree_keep_days: int | None = Field(None, ge=0, le=365)


class RepoSettingsView(BaseModel):
    overrides: RepoSettings
    #: global ⊕ overrides, exactly what the engine uses (without the MIFAL_POLL_INTERVAL_S test override)
    effective: RuntimeSettings


RepoState = Literal["ok", "missing", "not_git"]


class RepoCounts(BaseModel):
    backlog: int = 0
    ready: int = 0  # queued (Ready column)
    running: int = 0
    failed: int = 0
    in_review: int = 0  # done with an open PR
    done: int = 0
    review: int = 0  # phase 5: waiting in User review


class RepoSummary(BaseModel):
    id: str
    name: str
    path: str
    github: str | None  # owner/repo detected at add time (or set via settings `repo`)
    position: int
    added_at: str
    state: RepoState
    #: human sentence for a non-ok state ("~/dev/bblog no longer exists")
    state_detail: str | None = None
    #: None when the repo is not ok or the runtime is disabled
    runtime: RuntimeStatus | None = None
    counts: RepoCounts = Field(default_factory=RepoCounts)
    #: runs currently queued or running (newest first, at most 5)
    live: list[RunSummary] = Field(default_factory=list)
    #: phase 4: per active workflow
    workflows: list[WorkflowCounts] = Field(default_factory=list)
    #: phase 6: pending knowledge items (nav badge)
    knowledge_pending: int = 0


class RepoList(BaseModel):
    repos: list[RepoSummary]
    last_repo: str | None = None
    #: running runs across all repos vs the global cap
    running_total: int = 0
    max_concurrent_total: int = 2


class RepoConflict(BaseModel):
    kind: Literal["path", "github"]
    repo_id: str


class PathInspection(BaseModel):
    """`GET /api/fs/inspect?path=`: what adding this path would do."""

    input: str
    path: str  # expanded + resolved
    exists: bool
    is_dir: bool
    is_git: bool
    #: `git rev-parse --show-toplevel` when inside a work tree (may differ from `path`)
    git_root: str | None = None
    github: str | None = None
    suggested_id: str | None = None
    suggested_name: str | None = None
    has_mifal: bool = False
    #: phase-2 per-repo install found (.mifal/.core or the .mifal/mifal launcher): it will be migrated
    legacy_install: bool = False
    conflict: RepoConflict | None = None
    #: why it can't be added as-is (None = addable)
    error: str | None = None


class PathEntry(BaseModel):
    name: str
    path: str  # absolute
    display: str  # with ~ for the home directory
    is_git: bool


class PathCompletion(BaseModel):
    prefix: str
    entries: list[PathEntry]


class AddRepoRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    id: RepoId | None = None
    name: str | None = Field(None, min_length=1, max_length=80)
    explore: bool = True


class AddRepoResult(BaseModel):
    repo: RepoSummary
    explore_run: RunSummary | None = None
    #: what migration/seeding did ("Removed the old .mifal/.core install", ...)
    notes: list[str] = Field(default_factory=list)


class UpdateRepoRequest(BaseModel):
    id: RepoId | None = None  # rename
    name: str | None = Field(None, min_length=1, max_length=80)
    path: str | None = Field(None, min_length=1, max_length=4096)  # relocate
    position: int | None = Field(None, ge=0)


class LastRepoRequest(BaseModel):
    id: RepoId


# =============================================================================================
# Phase 4: workflows (docs/workflows.md)
# =============================================================================================

WORKFLOW_ID_PATTERN = r"^[a-z0-9][a-z0-9-]{0,63}$"
WORKFLOW_ID_RE = re.compile(WORKFLOW_ID_PATTERN)
WorkflowId = Annotated[str, Field(pattern=WORKFLOW_ID_PATTERN)]
TYPE_ID_PATTERN = r"^[a-z0-9][a-z0-9-]{0,39}$"
TypeId = Annotated[str, Field(pattern=TYPE_ID_PATTERN)]
CLAIM_LABEL_PREFIX = "mifal:wf:"

#: curated lucide icon names a workflow type may use (the web maps each to its component)
WORKFLOW_ICONS: tuple[str, ...] = (
    "code", "gauge", "bug", "shield", "rocket", "book-open", "flask-conical", "chart-line", "database", "globe",
    "palette", "wrench", "zap", "file-text", "message-square", "package", "git-pull-request", "bot",
    "sparkles", "layers", "activity", "bell", "lock", "search",
)
#: palette token names (the web maps each to theme-aware classes)
WORKFLOW_COLORS: tuple[str, ...] = ("slate", "blue", "green", "amber", "red", "violet", "pink", "teal")
WorkflowIcon = Literal[
    "code", "gauge", "bug", "shield", "rocket", "book-open", "flask-conical", "chart-line", "database", "globe",
    "palette", "wrench", "zap", "file-text", "message-square", "package", "git-pull-request", "bot",
    "sparkles", "layers", "activity", "bell", "lock", "search",
]
WorkflowColor = Literal["slate", "blue", "green", "amber", "red", "violet", "pink", "teal"]


class WorkflowGraph(BaseModel):
    """The versioned part of a workflow: `versions/v<N>.yaml` `graph:` and `.draft.yaml`.
    Ignores unknown keys so phase-3 factory files (with name/description) load as graphs."""

    model_config = ConfigDict(extra="ignore")
    schema_version: Literal[1, 2] = 2
    nodes: list[WorkflowNode] = Field(default_factory=list)
    edges: list[WorkflowEdge] = Field(default_factory=list)


class WorkflowMeta(BaseModel):
    """`workflow.yaml`. Everything but `id`/`created_at` is editable; none of it is versioned."""

    id: WorkflowId
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=200)
    type: TypeId
    created_at: str
    active_version: int | None = Field(None, ge=1)
    #: backlog narrowing: unclaimed issues must carry ALL of these labels to show on this workflow's backlog
    filter_labels: list[str] = Field(default_factory=list)


class WorkflowVersionInfo(BaseModel):
    version: int = Field(ge=1)
    created_at: str
    note: str | None = None
    node_count: int = 0


class WorkflowVersion(WorkflowVersionInfo):
    """`versions/v<N>.yaml` (immutable)."""

    graph: WorkflowGraph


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


class _CreateWorkflowBase(BaseModel):
    id: WorkflowId
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=200)
    type: TypeId


class CreateWorkflowTemplate(_CreateWorkflowBase):
    source: Literal["template"]
    #: phase 5: template id within the type (`seeds/templates/<type>/<id>.yaml`); None = the type's first
    template: str | None = Field(None, pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")


class CreateWorkflowEmpty(_CreateWorkflowBase):
    source: Literal["empty"]


class CreateWorkflowCopy(_CreateWorkflowBase):
    source: Literal["copy"]
    copy_from: WorkflowId


class CreateWorkflowImport(_CreateWorkflowBase):
    source: Literal["import"]
    from_repo: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")]
    from_workflow: WorkflowId
    from_version: int | None = Field(None, ge=1)  # None = latest


class CreateWorkflowContent(_CreateWorkflowBase):
    source: Literal["content"]
    graph: WorkflowGraph


CreateWorkflowRequest = Annotated[
    Union[CreateWorkflowTemplate, CreateWorkflowEmpty, CreateWorkflowCopy, CreateWorkflowImport, CreateWorkflowContent],
    Field(discriminator="source"),
]


class UpdateWorkflowRequest(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=80)
    description: str | None = Field(None, min_length=1, max_length=200)
    type: TypeId | None = None
    filter_labels: list[str] | None = None


class PublishRequest(BaseModel):
    graph: WorkflowGraph
    note: str | None = Field(None, max_length=500)
    activate: bool = False


class SetActiveVersionRequest(BaseModel):
    version: int | None = Field(None, ge=1)  # None = deactivate (drain)


class ClaimIssueRequest(BaseModel):
    workflow: WorkflowId


MAX_NEW_ISSUE_TITLE = 256
MAX_NEW_ISSUE_BODY = 60_000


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


MAX_BATCH_TASKS = 8


class NewTask(BaseModel):
    """One task of a batch: `key` is the client's id for it, `blocked_by` lists the keys of tasks that must finish first."""

    key: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=MAX_NEW_ISSUE_TITLE)
    body: str = Field("", max_length=MAX_NEW_ISSUE_BODY)
    blocked_by: list[str] = Field(default_factory=list, max_length=MAX_BATCH_TASKS)


class CreateIssuesRequest(BaseModel):
    """`POST /issues/batch` body: several tasks from the "Create task" tabs; two or more get an umbrella issue."""

    tasks: list[NewTask] = Field(min_length=2, max_length=MAX_BATCH_TASKS)
    start: bool = False
    workflow: WorkflowId | None = None
    toggle: ToggleMode = "auto"
    umbrella_title: str | None = Field(default=None, max_length=MAX_NEW_ISSUE_TITLE)


class BatchItem(BaseModel):
    key: str
    number: int | None = None
    url: str = ""
    started: bool = False
    error: str | None = None  # the task was not created (number is None) or could not be started/linked
    warning: str | None = None


FollowUpStatus = Literal["pending", "closed", "ticket"]


class FollowUpView(BaseModel):
    """A saved reviewer "nice to fix" item; the run link is `/r/<repo>/runs/<run_ticket>/<run_seq>`."""

    id: int
    summary: str
    detail: str = ""
    reviewer: str = ""
    run_ticket: str
    run_seq: int
    step_id: str = ""
    status: FollowUpStatus
    ticket_number: int | None = None
    ticket_url: str | None = None
    created_at: str
    impact: FollowUpImpact | None = None
    effort: FollowUpEffort | None = None
    category: str | None = None
    file: str | None = None
    line: int | None = None
    pr_number: int | None = None
    workflow_id: str | None = None  # the workflow of the run that found it
    ranked_by: Literal["reviewer", "backfill"] | None = None
    group_ticket: int | None = None  # the issue number rows linked to one ticket share
    ticket_title: str | None = None  # the source issue's title (run_ticket), when the cache has it
    pr_url: str | None = None  # the PR page, when the repo's URL is known from the source issue
    file_url: str | None = None  # `file:line` on GitHub at the PR's head commit; None when the head is unknown


class CreateFollowUpTicketRequest(BaseModel):
    workflow: WorkflowId | None = None  # default: the row's workflow, else the repo's default
    start: bool = False  # True: the issue lands in Ready instead of Backlog


class LinkFollowUpsRequest(BaseModel):
    ids: list[int] = Field(..., min_length=1, max_length=200)
    issue_number: int = Field(..., ge=1)
    issue_url: str | None = Field(default=None, max_length=500, pattern=r"^https?://")


class FollowUpIds(BaseModel):
    ids: list[int] = Field(..., min_length=1, max_length=200)


class FollowUpsTicketRequest(BaseModel):
    """One issue from several follow-ups: the dialog's edited title and body, on a board's Backlog."""

    ids: list[int] = Field(..., min_length=1, max_length=200)
    title: str = Field(min_length=1, max_length=MAX_NEW_ISSUE_TITLE)
    body: str = Field("", max_length=MAX_NEW_ISSUE_BODY)
    workflow: WorkflowId | None = None


class FixedFollowUp(BaseModel):
    id: int
    reason: str


class FlakyOccurrence(BaseModel):
    pr: int | None = None
    head: str = ""
    run_url: str = ""
    date: str = ""
    source: str = ""  # retry | rerun | quarantine-job
    both_attempts_failed: bool = False


class FlakyTestView(BaseModel):
    """One row of the flaky-test registry (docs/flaky-tests.md)."""

    test_id: str
    state: Literal["active", "quarantined", "fixed"]
    count: int
    first_seen: str
    last_seen: str
    quarantined_at: str | None = None
    days_quarantined: int | None = None  # whole days in quarantine; None unless quarantined
    overdue: bool = False  # quarantined for over 7 days
    fix_ticket: int | None = None
    quarantine_passes: int = 0  # quarantine runs in a row that passed
    occurrences: list[FlakyOccurrence] = Field(default_factory=list)  # the last 10


class UpdateIssueRequest(BaseModel):
    """`PATCH /issues/{number}` body: the edited title and body of an existing issue."""

    title: str = Field(min_length=1, max_length=MAX_NEW_ISSUE_TITLE)
    body: str = Field("", max_length=MAX_NEW_ISSUE_BODY)


class CreatedIssue(BaseModel):
    number: int
    url: str = ""
    started: bool = False
    workflow: str | None = None


class CreatedIssues(BaseModel):
    items: list[BatchItem]
    umbrella: CreatedIssue | None = None
    umbrella_error: str | None = None


class DraftChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=20_000)


class DraftProposal(BaseModel):
    """A suggested rewrite of the ticket draft (the planner's structured output)."""

    title: str = Field(max_length=MAX_NEW_ISSUE_TITLE)
    summary: str = ""
    acceptance: list[str] = Field(default_factory=list)
    context: str = ""


class BoardElement(BaseModel):
    """One whiteboard element, summarised by the client (the bot reads the board as data)."""

    id: str = Field(max_length=64)
    type: str = Field(max_length=32)
    text: str = Field("", max_length=500)
    x: float = 0
    y: float = 0
    w: float = 0
    h: float = 0
    color: str = Field("", max_length=32)
    from_: str | None = Field(default=None, alias="from", max_length=64)
    to: str | None = Field(default=None, max_length=64)
    count: int | None = Field(default=None, ge=0, le=100_000)  # freehand strokes / images are only counted

    model_config = {"populate_by_name": True}


class BoardPayload(BaseModel):
    """The whiteboard as sent with a chat turn: structured elements plus an optional PNG for freehand and pictures."""

    elements: list[BoardElement] = Field(default_factory=list, max_length=200)
    image_png_b64: str | None = Field(default=None, max_length=2_000_000)


class BoardOp(BaseModel):
    """A shape or text the bot adds to the board. Arrows connect other ops (or existing elements) by id."""

    kind: Literal["rect", "ellipse", "diamond", "text", "arrow"]
    id: str | None = Field(default=None, max_length=64)
    x: float | None = None
    y: float | None = None
    w: float | None = Field(default=None, ge=0, le=5000)
    h: float | None = Field(default=None, ge=0, le=5000)
    text: str = Field("", max_length=500)
    color: str | None = Field(default=None, max_length=32)
    from_: str | None = Field(default=None, alias="from", max_length=64)
    to: str | None = Field(default=None, max_length=64)

    model_config = {"populate_by_name": True}


class ChatSkillRef(BaseModel):
    """The skill a chat turn runs (docs/skills.md, "Running skills in chats"). The client resends it on every turn
    while the skill stays loaded; the server re-checks it each time."""

    id: str = Field(max_length=64)
    args: str = Field("", max_length=2_000)
    #: false on the turn that starts the skill (it gets the args), true on the later turns that keep it loaded
    resume: bool = False


class ChatQuestionOption(BaseModel):
    id: str = Field(max_length=64)
    label: str = Field(max_length=300)


class ChatQuestion(BaseModel):
    """A question a skill asks, shown as a selectable card."""

    id: str = Field(max_length=64)
    question: str = Field(max_length=500)
    options: list[ChatQuestionOption] = Field(default_factory=list, max_length=6)


class DraftChatRequest(BaseModel):
    """`POST /issues/draft/chat` body: stateless; the client sends the draft and the conversation so far."""

    title: str = Field("", max_length=MAX_NEW_ISSUE_TITLE)
    summary: str = Field("", max_length=MAX_NEW_ISSUE_BODY)
    acceptance: list[str] = Field(default_factory=list, max_length=50)
    context: str = Field("", max_length=MAX_NEW_ISSUE_BODY)
    messages: list[DraftChatMessage] = Field(default_factory=list, max_length=30)
    board: BoardPayload | None = None
    skill: ChatSkillRef | None = None


class SplitTask(DraftProposal):
    """One task of a suggested split; `blocked_by` holds 0-based indexes of the other tasks in the list."""

    blocked_by: list[int] = Field(default_factory=list, max_length=MAX_BATCH_TASKS)


class DraftChatResponse(BaseModel):
    reply: str
    proposal: DraftProposal | None = None
    #: only for a big task of differently scoped features: the tasks to split it into (empty = no split)
    split: list[SplitTask] = Field(default_factory=list, max_length=MAX_BATCH_TASKS)
    board_ops: list[BoardOp] = Field(default_factory=list, max_length=40)
    questions: list[ChatQuestion] = Field(default_factory=list, max_length=6)


class WorkflowChatRequest(BaseModel):
    """`POST /workflows/{id}/chat` body: stateless; the client sends the graph it is editing and the conversation."""

    graph: WorkflowGraph
    messages: list[DraftChatMessage] = Field(default_factory=list, max_length=30)
    skill: ChatSkillRef | None = None

    @field_validator("graph")
    @classmethod
    def _bounded_graph(cls, g: WorkflowGraph) -> WorkflowGraph:
        if len(g.nodes) > 200 or len(g.edges) > 600:
            raise ValueError("the workflow is too large to chat about (200 nodes, 600 connections at most)")
        return g


class WorkflowChatResponse(BaseModel):
    reply: str
    #: a complete edited graph the person may apply (validated server-side); None = advice only
    proposal: WorkflowGraph | None = None
    questions: list[ChatQuestion] = Field(default_factory=list, max_length=6)


class FollowUpsChatRequest(BaseModel):
    """`POST /follow-ups/chat` body: stateless; the client sends the conversation so far."""

    messages: list[DraftChatMessage] = Field(default_factory=list, max_length=30)
    skill: ChatSkillRef | None = None


class FollowUpDraft(BaseModel):
    """The drafted ticket of a pick: the same text the Preview shows and Create sends."""

    title: str = Field(max_length=MAX_NEW_ISSUE_TITLE)
    body: str = Field(max_length=MAX_NEW_ISSUE_BODY)


class FollowUpPick(BaseModel):
    title: str
    why: str
    impact: str = ""
    effort: str = ""
    files: list[str] = Field(default_factory=list, max_length=20)
    source_ids: list[int] = Field(default_factory=list, max_length=50)
    draft: FollowUpDraft


class FollowUpFixed(BaseModel):
    id: int
    summary: str = ""
    reason: str = ""


class FollowUpsChatResponse(BaseModel):
    reply: str
    picks: list[FollowUpPick] = Field(default_factory=list, max_length=5)
    already_fixed: list[FollowUpFixed] = Field(default_factory=list, max_length=100)
    questions: list[ChatQuestion] = Field(default_factory=list, max_length=6)


GrillLevel = Literal["quick", "normal", "deep"]
#: how many questions each level asks
GRILL_QUESTIONS: dict[str, int] = {"quick": 3, "normal": 6, "deep": 10}


class GrillContext(BaseModel):
    """What the chat is about: a ticket draft (`kind` ticket) or the workflow graph being edited (`kind` workflow)."""

    kind: Literal["ticket", "workflow"]
    draft: DraftChatRequest | None = None
    graph: WorkflowGraph | None = None

    @model_validator(mode="after")
    def _matches_kind(self) -> "GrillContext":
        if self.kind == "ticket" and (self.draft is None or self.graph is not None):
            raise ValueError("a ticket grill needs `draft` and no `graph`")
        if self.kind == "workflow":
            if self.graph is None or self.draft is not None:
                raise ValueError("a workflow grill needs `graph` and no `draft`")
            if len(self.graph.nodes) > 200 or len(self.graph.edges) > 600:
                raise ValueError("the workflow is too large to grill (200 nodes, 600 connections at most)")
        return self


class GrillOption(BaseModel):
    id: str = Field(max_length=64)
    label: str = Field(max_length=300)


class GrillQuestion(BaseModel):
    id: str = Field(max_length=64)
    text: str = Field(max_length=500)
    options: list[GrillOption] = Field(min_length=2, max_length=5)
    why: str = Field("", max_length=500)


class GrillQuestionsRequest(BaseModel):
    context: GrillContext
    level: GrillLevel = "normal"
    text: str = Field("", max_length=20_000)  # what the person typed in the chat input


class GrillQuestionsResponse(BaseModel):
    questions: list[GrillQuestion]


class GrillResearchRequest(BaseModel):
    context: GrillContext
    question: GrillQuestion
    text: str = Field("", max_length=20_000)


class GrillResearchResponse(BaseModel):
    suggested_option_id: str | None = None
    answer: str
    context_notes: str = ""
    model: str = ""


class GrillAnswer(BaseModel):
    question: str = Field(max_length=500)
    answer: str = Field(max_length=2_000)
    source: Literal["option", "custom", "research"] = "option"
    notes: str = Field("", max_length=4_000)  # context a deep research added


class GrillFinishRequest(BaseModel):
    context: GrillContext
    level: GrillLevel = "normal"
    text: str = Field("", max_length=20_000)
    answers: list[GrillAnswer] = Field(max_length=20)


class GrillFinishResponse(BaseModel):
    summary: str
    suggestions: list[str] = Field(default_factory=list)
    #: nothing is applied: the person approves a proposal in the chat (ticket kind / workflow kind)
    proposal_draft: DraftProposal | None = None
    proposal_graph: WorkflowGraph | None = None


class RunChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=20_000)


class RunChatRequest(BaseModel):
    """`POST /runs/{ticket}/{seq}/chat` body: stateless; the client sends the conversation so far."""

    messages: list[RunChatMessage] = Field(min_length=1, max_length=30)
    skill: ChatSkillRef | None = None


class RetryAction(BaseModel):
    """Proposed by the orchestrator; runs only when the person confirms it (`POST /issues/{n}/retry`)."""

    type: Literal["retry"] = "retry"
    mode: Literal["scratch", "resume"] = "resume"
    from_seq: int | None = Field(None, ge=1)


class OpenTicketAction(BaseModel):
    """Proposed by the orchestrator; runs only when the person confirms it (`POST /issues`, left in the Backlog)."""

    type: Literal["open_ticket"] = "open_ticket"
    title: str = Field(min_length=1, max_length=MAX_NEW_ISSUE_TITLE)
    body: str = Field("", max_length=MAX_NEW_ISSUE_BODY)


RunChatAction = Annotated[RetryAction | OpenTicketAction, Field(discriminator="type")]


class RunChatResponse(BaseModel):
    reply: str
    actions: list[RunChatAction] = Field(default_factory=list)
    questions: list[ChatQuestion] = Field(default_factory=list, max_length=6)


class ExpectedCard(BaseModel):
    """The card as the board showed it: its column id and its latest run seq (None or 0 = no run)."""

    column: str
    run_seq: int | None = None


class MoveIssueRequest(BaseModel):
    """`POST /issues/{n}/move` body (docs/workflows.md §4)."""

    to: Literal["backlog", "ready"]
    #: required for "ready" (the workflow that claims it); ignored for "backlog"
    workflow: WorkflowId | None = None
    before: int | None = None
    #: the card as the caller's board showed it; a different column or run seq is refused as `409 stale`. Optional.
    expect: ExpectedCard | None = None
    #: the person confirmed "This replaces the work on PR #N" (a reset of a branch with an open PR)
    confirm_replace: bool = False


class WorkflowType(BaseModel):
    id: TypeId
    name: str = Field(min_length=1, max_length=40)
    icon: WorkflowIcon
    color: WorkflowColor
    builtin: bool = False
    #: True when a template exists for this type (`seeds/templates/<id>/*.yaml`)
    has_template: bool = False
    template_count: int = 0  # phase 5


BUILTIN_TYPES: tuple[WorkflowType, ...] = (
    WorkflowType(id="dev", name="Development", icon="code", color="blue", builtin=True, has_template=True),
    WorkflowType(id="input", name="Input", icon="gauge", color="amber", builtin=True, has_template=True),
    WorkflowType(id="research", name="Research", icon="search", color="violet", builtin=True, has_template=True),
    WorkflowType(id="release", name="Release", icon="rocket", color="green", builtin=True, has_template=True),
)


class CreateWorkflowTypeRequest(BaseModel):
    id: TypeId | None = None  # None = slug of the name
    name: str = Field(min_length=1, max_length=40)
    icon: WorkflowIcon
    color: WorkflowColor


class UpdateWorkflowTypeRequest(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=40)
    icon: WorkflowIcon | None = None
    color: WorkflowColor | None = None


class WorkflowTemplateInfo(BaseModel):
    """Phase 5: `GET /api/workflow-templates` item (docs/research-review.md §1)."""

    type: str
    id: str
    name: str
    description: str
    order: int = 100
    node_count: int = 0
    graph: WorkflowGraph  # check nodes have check_id null (thumbnails only)


class TypeUsage(BaseModel):
    repo: str
    workflow: str


RepoSummary.model_rebuild()
RunDetail.model_rebuild()
RepoList.model_rebuild()
AddRepoResult.model_rebuild()


# -- phase 7: the brain (docs/brain.md) -------------------------------------------------------------

BrainNoteType = Literal["hub", "how-to-run", "gotcha", "convention", "decision", "topic", "note"]
BrainRawKind = Literal["run", "session", "feedback", "inbox", "memory"]
BrainChange = Literal["added", "modified", "deleted"]


class BrainNote(BaseModel):
    """One merged note of the vault, derived from its file (`.index.db`)."""

    id: str  # vault-relative path without `.md`: "repos/acme/app/gotchas/uv-sync"
    path: str  # vault-relative file path
    title: str
    type: str = "note"
    repos: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    verified: str | None = None
    updated: str | None = None
    team: bool = False
    summary: str = ""
    backlinks: int = 0
    orphan: bool = False
    stale: bool = False
    obsidian_url: str | None = None
    # usage by agent steps (docs/brain.md §11); zeros when never used
    shown: int = 0
    inlined: int = 0
    opened: int = 0
    cited: int = 0
    last_used: str | None = None


class BrainRawEntry(BaseModel):
    """A raw source: written once, never edited."""

    id: str  # "runs/2026-11-22-acme-app-12" (kind folder + file stem)
    kind: BrainRawKind
    repo: str | None = None  # "owner/name"
    created_at: str
    title: str = ""
    body_md: str = ""


class BrainPendingNote(BaseModel):
    """One note (file) of the pending diff; the unit of approval."""

    id: str  # vault-relative path without `.md`
    path: str
    change: BrainChange
    title: str
    type: str = "note"
    team: bool = False
    diff: str = ""  # unified diff against the merged vault
    body_md: str = ""  # the new content ("" when deleted)
    why: str = ""  # plain-language: why the note was added ("" when the librarian gave none)
    solves: str = ""  # plain-language: what problem it solves ("" when none)
    trigger: str = ""  # what produced the fact: failure | repair | answer | observation ("" for older notes)
    evidence: list[str] = Field(default_factory=list)  # `path:line`, `command` → result, tr:/ev:/step ids
    runs: int = 0  # how many runs reported the fact


class BrainPending(BaseModel):
    branch: str | None = None
    base: str | None = None
    notes: list[BrainPendingNote] = Field(default_factory=list)
    created_at: str | None = None
    updating: bool = False
    error: str | None = None


class BrainApproveRequest(BaseModel):
    accepted: list[str] = Field(default_factory=list, max_length=500)  # BrainPendingNote.id
    #: rejected note id → why (saved to raw/feedback/)
    reasons: dict[str, str] = Field(default_factory=dict)


class BrainSearchHit(BaseModel):
    id: str
    path: str
    title: str
    type: str = "note"
    snippet: str = ""
    score: float = 0.0


class LearningStats(BaseModel):
    """The last 30 days of learnings (docs/brain.md §3): the counter on the Knowledge page."""

    proposed: int = 0
    dropped: int = 0  # evidence not found
    candidates: int = 0  # waiting for a second run
    expired: int = 0
    notes: int = 0  # qualified and handed to the librarian


class BrainView(BaseModel):
    brain_dir: str
    pending: BrainPending
    notes: list[BrainNote] = Field(default_factory=list)
    raw_waiting: int = 0
    lint: list[str] = Field(default_factory=list)
    #: toggle `mifal-153-brain-evidence`: None while it is off
    learning_stats: LearningStats | None = None


# ---- dashboard (GET /api/dashboard, docs/dashboard.md) -----------------------------------------------


class DashStep(BaseModel):
    """One step segment of a run (the dashboard's timeline bar)."""

    id: str
    role: str | None = None
    node_type: StepNodeType
    status: StepStatus
    started_at: str | None = None
    finished_at: str | None = None  # None while the step runs


class DashPr(BaseModel):
    number: int
    url: str
    state: Literal["open", "closed", "merged"] | None = None
    merged_at: str | None = None


class DashRun(BaseModel):
    seq: int
    kind: RunKind
    feedback_kind: Literal["review", "conflict", "verify", "checks", "sendback"] | None = None
    status: RunStatus
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    duration_ms: int | None = None
    waited_ms: int = 0
    cost_usd: float = 0.0
    tokens: TokenUsage = Field(default_factory=TokenUsage)
    billing: Literal["api", "subscription"] | None = None
    error_reason: str | None = None
    pr: DashPr | None = None
    #: `verify` runs: the release that was deployed
    release: str | None = None
    steps: list[DashStep] = Field(default_factory=list)


class DashWorkflow(BaseModel):
    id: str | None = None
    name: str = ""
    color: str = ""


class DashLane(BaseModel):
    """One ticket, or one "Repo exploration" lane per repo for its explore runs."""

    key: str
    repo: str
    repo_name: str
    workflow: DashWorkflow = Field(default_factory=DashWorkflow)
    explore: bool = False
    issue_number: int | None = None
    title: str = ""
    url: str | None = None
    running: bool = False
    last_activity: str = ""
    runs: list[DashRun] = Field(default_factory=list)
    stages: list[MergeStageRecord] = Field(default_factory=list)  # merge stages, after the runs


class DashLive(BaseModel):
    """Counts right now: not windowed (they follow the repo and workflow filters only)."""

    running: int = 0
    queued: int = 0
    waiting: int = 0


class DashKpiWindow(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: str = Field(alias="from")
    to: str
    finished: int = 0
    succeeded: int = 0
    failed: int = 0
    cancelled: int = 0
    success_pct: float | None = None  # succeeded / (succeeded + failed) * 100; None with no succeeded or failed run
    cost_usd: float = 0.0
    tokens: TokenUsage = Field(default_factory=TokenUsage)
    billing_api: int = 0
    billing_subscription: int = 0
    prs_merged: int = 0
    prs_closed: int = 0
    merge_rate_pct: float | None = None  # merged / (merged + closed unmerged) * 100
    median_lead_time_ms: int | None = None  # ticket's first run start -> PR merged_at


class DashKpis(BaseModel):
    live: DashLive = Field(default_factory=DashLive)
    current: DashKpiWindow
    previous: DashKpiWindow


class DashDay(BaseModel):
    date: str  # local day (the request's `tz`), YYYY-MM-DD
    succeeded: int = 0
    failed: int = 0
    cancelled: int = 0
    other: int = 0  # still running, waiting, queued or interrupted
    cost_usd: float = 0.0


class DashBreakdownRow(BaseModel):
    key: str
    label: str
    count: int = 0  # steps (by role) or runs (by repo / board)
    cost_usd: float = 0.0
    duration_ms: int = 0


class DashFailureReason(BaseModel):
    reason: str
    count: int


class DashAttention(BaseModel):
    repo: str
    repo_name: str
    ticket: str
    seq: int
    issue_number: int | None = None
    title: str = ""
    status: RunStatus
    reason: str | None = None
    at: str


class DashBreakdowns(BaseModel):
    by_role: list[DashBreakdownRow] = Field(default_factory=list)  # step data of the runs in the returned lanes
    by_repo: list[DashBreakdownRow] = Field(default_factory=list)
    by_board: list[DashBreakdownRow] = Field(default_factory=list)
    failure_reasons: list[DashFailureReason] = Field(default_factory=list)
    attention: list[DashAttention] = Field(default_factory=list)


class DashboardResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    from_: str = Field(alias="from")
    to: str
    tz: str
    lanes: list[DashLane] = Field(default_factory=list)
    total_lanes: int = 0
    truncated: bool = False
    kpis: DashKpis
    series: list[DashDay] = Field(default_factory=list)
    breakdowns: DashBreakdowns = Field(default_factory=DashBreakdowns)


# -- production verify (docs/prod.md) -------------------------------------------------------------

PROD_SHA_PATTERN = r"^[0-9a-f]{7,40}$"
PROD_RELEASE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"


class ProdConfig(BaseModel):
    """`.mifal/prod/prod.yaml`."""

    model_config = ConfigDict(extra="ignore")
    url: str = ""
    toggles_base: str = ""
    admin_token_env: str | None = Field(default=None, pattern=ENV_NAME_PATTERN)
    smoke_token_env: str | None = Field(default=None, pattern=ENV_NAME_PATTERN)
    deploy_timeout_s: int = Field(default=600, ge=1, le=7200)
    logs: str | None = None  # optional command that prints recent production logs


class ProdResult(BaseModel):
    """The one JSON object `deploy.sh` prints on stdout."""

    model_config = ConfigDict(extra="ignore")
    status: Literal["ok", "failed"]
    release: str = ""
    url: str = ""
    db_revision: str = ""
    summary: str = ""
    logs_hint: str | None = None


class ProdRelease(BaseModel):
    """One entry of the per-repo release log (`.mifal/runtime/prod/releases.json`)."""

    at: str
    action: Literal["deploy", "rollback", "restore", "dry_run", "toggle"]
    release: str
    sha: str | None = None
    db_revision: str = ""
    result: Literal["ok", "failed"]
    summary: str = ""
    ticket: str | None = None
    run: int | None = None


TogglesSetupStateName = Literal["not_set_up", "ticket_open", "waiting_deploy", "cannot_connect", "connected"]


class TogglesSetupTicket(BaseModel):
    """The setup ticket of the Feature toggles card (issue #180)."""

    number: int
    url: str = ""
    state: Literal["open", "closed"] = "open"
    run_status: str | None = None
    run_current: list[str] = Field(default_factory=list)
    pr: PrRef | None = None


class TogglesSetupView(BaseModel):
    """`GET /prod/toggles-setup`: worked out from what mifal can see each time. Never carries a token value."""

    state: TogglesSetupStateName
    stack: Literal["fastapi-sqlalchemy", "other"] = "other"
    ticket: TogglesSetupTicket | None = None
    reason: str = ""
    hint: str = ""
    toggle_count: int | None = None
    admin_env: str = ""
    smoke_env: str = ""
    #: the variables to set in prod's environment, and what each one is
    prod_env_names: list[str] = Field(default_factory=list)
    checked_at: str | None = None


class SmokeLastRun(BaseModel):
    """The newest smoke result of the Smoke tests card: a verify run's smoke step, or a manual run."""

    id: str  # "181/3" for a verify run (ticket/seq), the timestamp id of a manual run
    source: Literal["verify", "manual"]
    at: str
    ok: bool
    passed: int = 0
    failed: int = 0
    total: int = 0
    ticket: str | None = None
    seq: int | None = None
    step: str | None = None


class SmokeRunning(BaseModel):
    id: str
    started_at: str


class SmokeCardView(BaseModel):
    """`GET /prod/smoke`: read from the default branch every time (issue #181, docs/smoke.md "Getting a suite")."""

    state: Literal["none", "suite", "invalid"]
    ref: str = ""
    checks: int = 0
    flows: int = 0
    tickets: int = 0
    error: str = ""
    prod_url_set: bool = False
    prod_configured: bool = False
    setup_ticket: TogglesSetupTicket | None = None
    running: SmokeRunning | None = None
    last_run: SmokeLastRun | None = None


class SmokeRunView(BaseModel):
    """`GET /prod/smoke/runs/{id}` (a manual run) and the answer of `POST /prod/smoke/run`."""

    id: str
    state: Literal["running", "done", "error", "interrupted"]
    started_at: str
    finished_at: str | None = None
    error: str = ""
    report: dict[str, Any] | None = None  # the SmokeReport (smoke.json)


class TogglesSetupRevealRequest(BaseModel):
    which: Literal["admin", "smoke"]


class TogglesSetupReveal(BaseModel):
    """The one copy action: a token value, no-store."""

    name: str
    value: str


class ProdStatus(BaseModel):
    prod: Literal["none", "configured"]
    #: why `prod` is "none" / what is wrong with the setup
    problems: list[str] = Field(default_factory=list)
    url: str | None = None
    setup_steps: list[str] = Field(default_factory=list)
    current: ProdResult | None = None
    history: list[ProdRelease] = Field(default_factory=list)


class ProdSetupItem(BaseModel):
    """One production setting the wizard found a need for, with how to set it up."""

    key: str = Field(max_length=64)
    label: str = Field(max_length=200)
    why: str = Field("", max_length=1000)
    how_to: str = Field("", max_length=4000)
    status: Literal["needed", "answered", "skipped"] = "needed"


class ProdSetupSettings(BaseModel):
    """The proposed production settings: the `prod.yaml` fields plus env var NAMES (never values)."""

    model_config = ConfigDict(extra="ignore")
    url: str = Field("", max_length=500)
    toggles_base: str = Field("", max_length=500)
    admin_token_env: str | None = Field(default=None, pattern=ENV_NAME_PATTERN)
    smoke_token_env: str | None = Field(default=None, pattern=ENV_NAME_PATTERN)
    deploy_timeout_s: int = Field(default=600, ge=1, le=7200)
    logs: str | None = Field(default=None, max_length=1000)
    env_names: list[Annotated[str, Field(pattern=ENV_NAME_PATTERN)]] = Field(default_factory=list, max_length=50)
    write_deploy_script: bool = True  # copy deploy.sh.example when there is no deploy.sh


class ProdSetupChatRequest(BaseModel):
    messages: list[DraftChatMessage] = Field(default_factory=list, max_length=30)
    settings: ProdSetupSettings = Field(default_factory=ProdSetupSettings)


class ProdSetupChatResponse(BaseModel):
    reply: str
    items: list[ProdSetupItem] = Field(default_factory=list)
    settings: ProdSetupSettings = Field(default_factory=ProdSetupSettings)
    ready: bool = False  # the agent has what it needs: show the summary


class ProdSetupApplyRequest(BaseModel):
    settings: ProdSetupSettings
    overwrite: bool = False  # replace the values of an existing prod.yaml


class ProdSetupApplyResult(BaseModel):
    written: list[str] = Field(default_factory=list)
    env_allow: list[str] = Field(default_factory=list)


class ProdDryRunRequest(BaseModel):
    sha: str = Field(..., pattern=PROD_SHA_PATTERN)


class ProdRestoreRequest(BaseModel):
    release: str = Field(..., pattern=PROD_RELEASE_PATTERN)
    confirm: str  # must equal `release`


class ProdActionResult(BaseModel):
    result: ProdResult
    entry: ProdRelease


class ProdVerifyModeBody(BaseModel):
    """`PUT /workflows/{id}/prod-verify`: the board's Prod verify autonomy."""

    mode: ProdVerifyMode


class ProdVerifySettings(BaseModel):
    mode: ProdVerifyMode = "off"
    #: the workflow has a Prod verify node, and the repo has `.mifal/prod/`
    available: bool = False
    paused: bool = False


# -- skills library (docs/skills.md) ----------------------------------------------------------------

SKILL_ID_PATTERN = r"^[a-z0-9][a-z0-9-]{0,63}$"
SKILL_ICON_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"  # a lucide icon name
SKILL_LABEL_MAX = 20
#: ceiling on a skill's per-turn budget (the runner caps there too)
MAX_SKILL_BUDGET_USD = 5.0
SkillSourceKind = Literal["github", "local", "hub", "builtin"]
SkillDoes = Literal["asks questions", "edits files", "runs scripts", "uses the network", "reads the repo"]
SKILL_DOES: tuple[str, ...] = ("asks questions", "edits files", "runs scripts", "uses the network", "reads the repo")


class SkillVersionView(BaseModel):
    version: int
    pin: str  # the commit sha (github) or the content hash (local)
    imported_at: str
    #: the version chats run (the enable review was saved for it) / the newest or rolled-back-to version
    approved: bool = False
    current: bool = False


class SkillView(BaseModel):
    id: str
    name: str
    source_kind: SkillSourceKind
    #: github: `repo`, `path`, `ref`; local: `path`; built-in: empty
    source: dict[str, str] = Field(default_factory=dict)
    label: str
    icon: str
    purpose: str = ""
    when_to_use: str = ""
    does: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    model: str | None = None
    effort: Effort | None = None
    budget_usd: float = 0.5
    allowed_tools: list[str] = Field(default_factory=list)
    priority: int = 0
    builtin: bool = False
    current_version: int = 0
    pin: str | None = None
    #: on in at least one place (a rule with state on)
    active: bool = False
    #: the enable review: when, and for which version, `allowed_tools` was approved (null = never)
    approved_at: str | None = None
    approved_version: int | None = None
    created_at: str
    updated_at: str


class SkillFile(BaseModel):
    path: str
    size: int


class SkillDetail(SkillView):
    files: list[SkillFile] = Field(default_factory=list)
    skill_md: str = ""
    versions: list[SkillVersionView] = Field(default_factory=list)


class SkillSource(BaseModel):
    """Where to import from. github: a `url`, or `repo` (owner/repo) with `path` and `ref`. local: this machine. hub: skills-hub.ai (the picks are skill slugs)."""

    kind: Literal["github", "local", "hub"]
    url: str | None = Field(None, max_length=500)
    repo: str | None = Field(None, max_length=200)
    path: str = Field("", max_length=500)
    ref: str | None = Field(None, max_length=200)


class SkillCandidate(BaseModel):
    #: github: the skill folder path in the repo; local: the folder relative to the Claude home (`skills/foo`)
    path: str
    name: str
    description: str = ""
    already_imported: str | None = None  # the skill id when this folder was imported before
    origin: str = ""  # local: "user" or the plugin name


class SkillImportPreview(BaseModel):
    candidates: list[SkillCandidate]
    ref: str | None = None
    sha: str | None = None
    notes: list[str] = Field(default_factory=list)


class SkillHubResult(BaseModel):
    slug: str
    name: str
    description: str = ""
    version: str = ""
    author: str = ""
    source_name: str = ""
    installs: int = 0


class SkillHubSearchResponse(BaseModel):
    results: list[SkillHubResult]
    has_more: bool = False


class SkillImportRequest(BaseModel):
    source: SkillSource
    picks: list[str] = Field(min_length=1, max_length=50)


class SkillImportFailure(BaseModel):
    path: str
    error: str


class SkillImportResult(BaseModel):
    imported: list[SkillView] = Field(default_factory=list)
    unchanged: list[SkillView] = Field(default_factory=list)  # same pin as the stored version: nothing to do
    failed: list[SkillImportFailure] = Field(default_factory=list)


class UpdateSkillRequest(BaseModel):
    label: str | None = Field(None, min_length=1, max_length=SKILL_LABEL_MAX)
    icon: str | None = Field(None, max_length=40, pattern=SKILL_ICON_PATTERN)
    purpose: str | None = Field(None, max_length=600)
    when_to_use: str | None = Field(None, max_length=600)
    does: list[SkillDoes] | None = Field(None, max_length=5)
    risks: list[Annotated[str, Field(min_length=1, max_length=160)]] | None = Field(None, max_length=20)
    priority: int | None = Field(None, ge=-1000, le=1000)
    model: str | None = Field(None, pattern=MODEL_PATTERN)
    effort: Effort | None = None
    budget_usd: float | None = Field(None, gt=0, le=MAX_SKILL_BUDGET_USD)
    #: fields explicitly sent as null clear `model` / `effort`
    model_config = ConfigDict(extra="forbid")


class CheckSkillUpdatesRequest(BaseModel):
    """`POST /skills/updates/check`: the skills to check; none = all of them."""

    ids: list[Annotated[str, Field(pattern=SKILL_ID_PATTERN)]] | None = Field(None, max_length=200)
    model_config = ConfigDict(extra="forbid")


class SkillUpdateStatus(BaseModel):
    skill_id: str
    #: unsupported = a built-in skill (nothing to fetch)
    status: Literal["up_to_date", "available", "error", "unsupported"]
    latest_pin: str | None = None
    error: str | None = None


class SkillFileDiff(BaseModel):
    path: str
    status: Literal["added", "removed", "changed"]
    binary: bool = False
    #: the text of the old and the new file (None when added, removed or binary); cut at 200 KB
    old: str | None = None
    new: str | None = None
    truncated: bool = False


class SkillUpdatePreview(BaseModel):
    skill_id: str
    from_version: int
    pin: str  # the source's new pin: send it back to apply exactly this update
    files: list[SkillFileDiff]
    #: the fresh agent summary of the new files; `new_risks` = flags that the current version does not have
    purpose: str = ""
    when_to_use: str = ""
    does: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    new_risks: list[str] = Field(default_factory=list)


class ApplySkillUpdateRequest(BaseModel):
    pin: str = Field(min_length=1, max_length=200)
    model_config = ConfigDict(extra="forbid")


class RollbackSkillRequest(BaseModel):
    version: int = Field(ge=1)
    model_config = ConfigDict(extra="forbid")


class SkillUsageBucket(BaseModel):
    key: str  # a repo id or a chat type
    uses: int
    cost_usd: float


class SkillUsageItem(BaseModel):
    skill_id: str
    label: str
    uses: int = 0
    last_used: str | None = None
    cost_usd: float = 0.0
    #: total cost / uses; None with no uses
    avg_cost_usd: float | None = None
    tokens: int = 0
    by_repo: list[SkillUsageBucket] = Field(default_factory=list)
    by_chat_type: list[SkillUsageBucket] = Field(default_factory=list)


class SkillUsageReport(BaseModel):
    days: int
    since: str
    uses: int = 0
    cost_usd: float = 0.0
    skills: list[SkillUsageItem] = Field(default_factory=list)


SKILL_CHAT_TYPES: tuple[str, ...] = ("run", "ticket", "workflow", "telegram", "followups")
#: the fixed list of extra tools a skill can ask for; ReadRepo = read-only access to the repo
SKILL_EXTRA_TOOLS: tuple[str, ...] = ("WebSearch", "WebFetch", "ReadRepo")
SkillScope = Literal["global", "repo", "chat"]
SkillChatType = Literal["run", "ticket", "workflow", "telegram", "followups"]
SkillExtraTool = Literal["WebSearch", "WebFetch", "ReadRepo"]
SkillRuleState = Literal["on", "off"]


class SkillRule(BaseModel):
    scope: SkillScope
    repo: str | None = Field(None, pattern=REPO_ID_PATTERN)
    chat_type: SkillChatType | None = None
    state: SkillRuleState
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="after")
    def _shape(self) -> "SkillRule":
        if self.scope == "global" and self.repo:
            raise ValueError("a global rule has no repo")  # a chat type narrows it to that chat type everywhere
        if self.scope == "repo" and (not self.repo or self.chat_type):
            raise ValueError("a repo rule needs a repo and no chat type")
        if self.scope == "chat" and (not self.repo or not self.chat_type):
            raise ValueError("a chat rule needs a repo and a chat type")
        return self


class SkillRuleEntry(SkillRule):
    skill_id: str


class PutSkillRulesRequest(BaseModel):
    rules: list[SkillRule] = Field(max_length=500)
    model_config = ConfigDict(extra="forbid")


class ApproveSkillRequest(BaseModel):
    allowed_tools: list[SkillExtraTool] = Field(max_length=len(SKILL_EXTRA_TOOLS))
    version: int
    model_config = ConfigDict(extra="forbid")


class ActiveSkill(BaseModel):
    skill: SkillView
    rule: SkillRule  # the rule that decided it
