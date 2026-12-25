"""Schemas: agents."""

from __future__ import annotations

import logging

from typing import Literal
from pydantic import BaseModel, Field, field_validator

from .checks import DetectedCommand
from .spec_review import SpecRow
from .contract import ContractFragment
from .decisions import Decision, PlannerQuestion
from .common import ENV_NAME_PATTERN, Effort, FOLLOW_UP_CATEGORY_MAX, FindingSeverity, FollowUpEffort, FollowUpImpact, RiskLevel, Verdict


class AgentSummary(BaseModel):
    file: str
    name: str
    description: str
    model: str | None = None
    role: str | None = None  # phase 2: frontmatter `role` (planner|coder|reviewer|explorer)


class AgentDetail(AgentSummary):
    content: str
    #: #1287: the owner edited this built-in agent's file and the built-in version is a different, newer text
    newer_builtin: bool = False


CheckStatus = Literal["confirmed", "not_confirmed", "unclear"]


class FindingCheck(BaseModel):
    """What the "Check findings" step found out about one blocking finding."""

    status: CheckStatus
    reason: str = ""
    looked_at: list[str] = Field(default_factory=list)  # paths (or `path:line`) the checker read


class Finding(BaseModel):
    severity: FindingSeverity
    summary: str
    file: str | None = None
    line: int | None = None
    fix: str | None = None
    #: the number of the finding in "Your previous review" (the re-review brief) that this one repeats; optional so old
    #: verdicts load
    repeats: int | None = None
    #: the rank of a `nice_to_have` (optional so old verdicts load): impact, rough effort and a short category word
    impact: FollowUpImpact | None = None
    effort: FollowUpEffort | None = None
    category: str | None = None
    reviewer: str | None = None  # node name; filled in when the join merges findings
    #: every reviewer that reported this problem (several once the join merged duplicates); empty = just `reviewer`
    reviewers: list[str] = Field(default_factory=list)
    #: the checker's answer for a blocking finding (never stored in verdict.json)
    check: FindingCheck | None = None
    #: what backs the claim: `path:line`, `cmd → result`, or a `tr:<id>` trace reference
    evidence: list[str] = Field(default_factory=list)
    #: what happened to it (docs/phase2.md "Findings and their outcomes"); set by the step detail API, never stored in
    #: verdict.json: fixed | raised_again | withdrawn | open_at_delivery | not_reached | follow_up | ticket | closed
    outcome: str | None = None
    outcome_at: str | None = None
    #: how many rounds in a row this reviewer raised the problem (1 = new); set by the Coder brief and the step detail
    #: API, never stored in verdict.json
    raised: int = 1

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
    #: the Spec review's verdict table (agent-spec.md): one row per requirement; empty for every other reviewer
    spec: list[SpecRow] = Field(default_factory=list)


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


RepairFix = Literal["check_command", "install_command", "env_vars", "code", "none"]


class FindingCheckAnswer(BaseModel):
    id: int
    status: CheckStatus
    reason: str = ""
    looked_at: list[str] = Field(default_factory=list)


class FindingsCheckOutput(BaseModel):
    """Structured output of a "Check findings" step (role checker): one answer per blocking finding id."""

    answers: list[FindingCheckAnswer] = Field(default_factory=list)


class FindingsCheckGroup(BaseModel):
    """One merged finding as the checker saw it (`findings_check.json`)."""

    id: int
    severity: FindingSeverity
    summary: str
    file: str | None = None
    line: int | None = None
    reviewers: list[str] = Field(default_factory=list)
    check: FindingCheck


class FindingsCheckReport(BaseModel):
    """`findings_check.json` of a Check findings step: what the run page shows."""

    findings: list[FindingsCheckGroup] = Field(default_factory=list)
    error: str | None = None  # the step failed: every finding stayed as the reviewers gave it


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


LearningTrigger = Literal["failure", "repair", "answer", "observation"]
LearningKind = Literal["decision", "convention", "architecture", "environment", "flaky-test", "test-howto"]
LEARNING_KINDS: tuple[str, ...] = ("decision", "convention", "architecture", "environment", "flaky-test", "test-howto")
#: observations of these kinds are made once (a decision, a convention): they qualify without a second run
NO_SECOND_RUN_KINDS: tuple[str, ...] = ("decision", "convention", "architecture")
LEARNING_TRIGGERS: tuple[str, ...] = ("failure", "repair", "answer", "observation")


class RetroLearning(LearningDraft):
    """A retro learning (docs/brain.md §3): what produced the fact, and 1-3 evidence items the runtime checks."""

    trigger: LearningTrigger
    #: what kind of fact it is; required, an unknown kind fails validation
    kind: LearningKind
    #: `path:line` or `` `command` → result `` (at least one of them); `tr:<id>` / `ev:<id>` / a step id may be added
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


#: deep: the deep-research planner hands the topic to one long investigation (an `deep` edge, see docs/research-workflow.md)
PlannerNext = Literal["code", "research", "ask", "deep"]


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


_log = logging.getLogger(__name__)

_TIP_MODELS = ("sonnet", "opus")
_TIP_EFFORTS = ("low", "medium", "high", "xhigh", "max")


class CoderTip(BaseModel):
    """Issue #827: the Planner's advice for the Coder's model and effort (shown and stored, never applied)."""

    model: Literal["sonnet", "opus"]
    effort: Effort
    why: str = Field(max_length=300)  # a short, concrete reason


def _clean_coder_tip(value: object) -> CoderTip | None:
    """A usable tip or None: an unknown model or effort, or an empty `why`, drops the tip (logged), never the plan.
    A full model id (e.g. an Opus id) maps to its family."""
    if value is None:
        return None
    if isinstance(value, CoderTip):
        return value
    if not isinstance(value, dict):
        _log.warning("Planner coder_tip dropped: not an object")
        return None
    raw_model = str(value.get("model") or "").strip().lower()
    model = next((m for m in _TIP_MODELS if m in raw_model), None) if raw_model else None
    effort = str(value.get("effort") or "").strip().lower()
    why = " ".join(str(value.get("why") or "").split())
    if model is None:
        _log.warning("Planner coder_tip dropped: unknown model %r", value.get("model"))
    elif effort not in _TIP_EFFORTS:
        _log.warning("Planner coder_tip dropped: unknown effort %r", value.get("effort"))
    elif not why:
        _log.warning("Planner coder_tip dropped: empty why")
    else:
        return CoderTip(model=model, effort=effort, why=why[:300])  # type: ignore[arg-type]
    return None


class PlannerOutput(BaseModel):
    """Structured output of every planner step (`planner.json`; `plan_md` also goes to output.md)."""

    plan_md: str = ""  # optional: the plan normally lives in plan.md in the step folder
    risk: Risk
    next: PlannerNext = "code"
    research_questions: list[str] = Field(default_factory=list)  # next=research: 1..max_agents
    #: next=ask: 1..MAX_PLANNER_QUESTIONS for the user (issue #622: structured; an old string loads as a question)
    questions: list[PlannerQuestion] = Field(default_factory=list)
    toggle: ToggleDecision | None = None  # set: the new behaviour ships behind this feature toggle
    migration: bool = False  # the change has a schema or data migration (needs a downgrade and a rollback plan)
    migration_reason: str = Field("", max_length=300)  # one line: which migration
    overlaps: list[Overlap] = Field(default_factory=list)  # tickets in flight that overlap this one (issue #206)
    #: issue #249: the paths or globs the plan expects to change; None = the plan named no files
    files: list[str] | None = None
    #: issue #621: the decisions of the plan, fixed for the Coder (`decisions.json`); may be empty
    decisions: list[Decision] = Field(default_factory=list)
    #: issue #624: the API contract fragments of the plan (OpenAPI 3.1 / AsyncAPI 3); empty = the ticket has no API change
    contracts: list[ContractFragment] = Field(default_factory=list)
    #: issue #827: advice for the Coder's model and effort with a reason; advice only. None = no (usable) tip
    coder_tip: CoderTip | None = None

    @field_validator("coder_tip", mode="before")
    @classmethod
    def _lenient_coder_tip(cls, v: object) -> CoderTip | None:
        return _clean_coder_tip(v)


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
