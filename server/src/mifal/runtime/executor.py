"""`RunExecutor`: walks one run's workflow graph (docs/phase2.md §5).

Concurrency model: every run is one asyncio task running `RunExecutor.run`; parallel branches are child tasks.
Record mutations are plain synchronous code between awaits, so they are atomic with respect to each other; the
only awaited read-modify-write (labels) is serialised by a per-run lock. After every transition the run is
persisted (`run.json`, `step.json`, index row, SSE events).
"""

from __future__ import annotations

import asyncio
from contextlib import AbstractAsyncContextManager
from contextvars import ContextVar
import hashlib
import inspect
import json
import logging
import os
import re
import shlex
import sys
import time
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, select

from .states import is_in_flight, is_succeeded_or_failed
from .. import autonomy as autonomy_mod
from .. import model_override
from .. import api_inventory, contract_diff, net_check
from .. import claude_memory, disk, env_problems, envvars, explorer, followup_triage
from .. import profile as repo_profile
from .. import blind_pick, question_shape, ticket_questions
from .. import tip_rules as tip_rules_mod
from .. import triage as triage_mod
from ..agents import AgentMeta, load_agent_meta
from ..config import Project
from ..db import Check, CheckRun, FollowUp, IssueRow
from ..schemas import (
    PlannerBoostRecord,
    TipEffortRecord,
    TipModelRecord,
    AcceptedFinding,
    ShotsWaiver,
    SETUP_TARGET,
    Activation,
    AgentNode,
    AgentRole,
    Decision,
    BaselineRef,
    WaitingOn,
    CheckNode,
    CheckRunResult,
    EndNode,
    ExplorerOutput,
    Finding,
    FindingCheck,
    FindingsCheckGroup,
    FindingsCheckOutput,
    FindingsCheckReport,
    FindingCounts,
    JoinNode,
    JoinState,
    Outcome,
    Overlap,
    PlannerOutput,
    RepairOutput,
    RepairRecord,
    ResearchAgentRecord,
    ResearchFinding,
    ResearchItem,
    ResearchNode,
    ReviewDepth,
    ReviewNode,
    NetNode,
    StudioNode,
    RunError,
    ReplacedPr,
    RunRecord,
    RuntimeSettings,
    SetupRecord,
    StackHold,
    StartNode,
    ReusedTest,
    StepRecord,
    StepReview,
    WebChoice,
    StepStatus,
    TokenUsage,
    VerdictOutput,
    VerifiedCommand,
    WorkflowEdge,
    WorkflowGraph,
)
from .. import brain, brain_index, brain_pack, flaky
from .. import shutdown as shutdown_mod
from . import (
    agent_tests,
    brain_impact,
    brain_usage,
    ci_failures,
    context_report,
    finding_merge,
    finding_outcomes,
    flaky_section,
    guard_tests,
    junit,
    killed_outside,
    leftovers,
    librarian,
    main_ci,
    proc_group,
    local_tests,
    progress,
    retro,
    targeted_tests,
    temp_folders,
    test_outcome,
    testmap,
)
from .commit_msg import FINAL_DETAIL, branch_commit_message
from .depth import matches_paths, trace_depth
from .depth import retry_note as retry_note_fn
from .agent_sdk import claude_temp_dirs
from .brief import (
    Brief,
    BriefContext,
    FeedbackBrief,
    RepairBriefContext,
    ResearchBriefContext,
    build_brief,
    spec_pictures,
    time_limit_text,
    with_time_limit,
    build_findings_check_brief,
    build_repair_brief,
    build_research_brief,
    runtime_rules_text,
    wants_api_inventory,
)
from . import port_blocks, wall, wall_scope
from .check_slots import UNSLOTTED_KINDS, check_env, load_snapshot, slots_dir, worker_env
from .checks_runner import run_shell
from .baseline import BASELINE_TICKET
from .base_compare import JUNIT_ENV, JUNIT_FILE, compare, failed_ids, usable_base_ids
from .envcheck import classify_base, classify_failure
from .bus import Bus
from . import layout_spec, no_change as no_change_mod, origin, spec_review, spec_shots, text_changed as text_changed_mod
from .. import ticket_ok
from ..schemas.run_origin import RerunReason, RunActor, StepRerun
from .coder_tip import real_model
from . import web_access as web_access_mod
from . import web_requests as web_req
from . import part_step
from . import stubs as stubs_mod
from .where_to_look import build_where_to_look, parse_handoff, patch_files, render_markdown, round_notes
from .deliver import DeliverEnv, RunFailure, deliver, open_items_count, post_rerun_comment
from .. import features, toggles_setup
from .. import phone_audit as phone_audit_mod
from . import phone_shots
from .toggle_plan import apply_override, toggle_mode
from .labels import (
    RISK_PREFIX,
    LabelChange,
    apply,
    final_label,
    on_continue,
    on_edge,
    on_failure,
    on_risk,
    on_start,
    on_success,
    on_wait,
    trigger_label,
)
from .design_state import ensure_design_dirs
from .paths import (
    BRAIN_JSON,
    CONTEXT_JSON,
    DIFF_PATCH,
    EXPLORE_TICKET,
    FINDINGS_CHECK_JSON,
    OUTPUT_MD,
    PLANNER_JSON,
    DECISIONS_JSON,
    CONTRACT_DIR,
    PROMPT_MD,
    RESEARCH_JSON,
    RESEARCH_MD,
    RESULT_JSON,
    REVIEW_JSON,
    STDERR_LOG,
    STDOUT_LOG,
    TRACE_JSONL,
    VERDICT_JSON,
    RuntimePaths,
    issue_branch,
    research_agent_dir,
    step_id,
)
from .ports import (
    UNFINISHED_TESTS_SUMMARY,
    AgentRequest,
    AgentResult,
    CheckRequest,
    GhIssueDetail,
    GitError,
    GitHubError,
    Ports,
    WorktreeState,
)
from . import (
    autonomous_steps, contract_runners, in_flight, inspector, integration, never_ask, review_panel, stopped_step, umbrella_contract,
    umbrella_lanes,
)
from ..schemas.lane_steps import LaneStep
from ..risk_diff import effective as risk_effective
from .in_flight import overlap_line  # noqa: F401 - re-exported: the plan and the PR body use it
from . import kept_approval
from .issue_watch import criteria_of, diff_issue, overlap_choice, render_change_md
from .not_done import (
    MAYBE_MISSING, NOTHING_FIXED, detect as detect_not_done, needs_diff, not_done_choice, nothing_fixed, set_issue_link,
)
from .redact import Redactor, allowed_values, project_redactor
from ..util import atomic_write, utc_now_iso
from .roles import (
    ASK_WITHOUT_QUESTIONS,
    EXPLORER_SCHEMA,
    CHECKER_TOOLS,
    DIAGNOSIS_MIN,
    FINDINGS_CHECK_SCHEMA,
    EXPLORER_TOOLS,
    PLAN_MIN,
    QUESTIONS_REPAIR_SCHEMA,
    REPAIR_SCHEMA,
    REPAIRER_TOOLS,
    RESEARCH_SCHEMA,
    STRUCTURED_RULE,
    SUMMARY_MIN,
    VERDICT_SCHEMA,
    can_search,
    denied_tools_for,
    fallback_planner,
    first_line_summary,
    is_stub,
    is_write_role,
    merge_findings,
    normalize_decisions,
    normalize_planner,
    parse_questions,
    planner_schema,
    render_research_md,
    render_review_md,
    render_verdict_md,
    research_tools,
    resolve_effort,
    resolve_role,
    step_limits,
    tools_for,
)
from .usage_limit import UsageLimit, clock_text
from .runindex import (
    RunIndex,
    append_event,
    end_wait,
    now_iso,
    run_duration_ms,
    save_record,
    save_step,
)
from .status_comment import StatusComment, render_review_comment
from .stagger import StaggerGate
from .step_time import TimeWatch
from .step_time_exec import StepTimeMixin
from .trace import TraceWriter, last_trace_ref

#: #472: the clock and the poll of the wait for the baseline (tests replace them with a fake clock)
_clock = time.monotonic
_poll_s = 2.0

log = logging.getLogger("mifal.runtime")

#: the failure reason of each hold kind (a hold ends the run `waiting`, see `pause_with_hold`)
HOLD_REASONS = {"stack": "stack_paused", "inspector": "run_held", "lane": umbrella_lanes.LANE_WAIT}
_MIFAL_AUTONOMOUS = "mifal (autonomous)"

#: cap on a saved follow-up's summary and detail (reviewer text is untrusted and ends up in an issue body)
_FOLLOW_UP_MAX = 2000
_MAX_LEARNINGS = 10  # repair learnings kept per repair step

EXPLORE_NODE = "explore"
VERIFY_NODE = "verify"
MATERIALIZE_NODE = "materialize"
_EXPLORE_NEXT = {EXPLORE_NODE: VERIFY_NODE, VERIFY_NODE: MATERIALIZE_NODE}
SETUP_LOG = "setup.log"
SETUP_MARKER = "setup.json"  # `.mifal/runtime/<ticket>/setup.json`: {fingerprint, command} of the last good install
REPAIR_JSON = "repair.json"
#: "Check findings" step: a small cap on turns, time and money (the step only reads a few files)
CHECK_MAX_TURNS = 20
CHECK_TIMEOUT_S = 180
CHECK_BUDGET_USD = 0.5
BASELINE_JSON = "baseline.json"
#: #1348: the port block of the step this task runs (`_execute` sets it); `_agent_env` and `_check_env` add its variables
_STEP_PORTS: ContextVar[port_blocks.Lease | None] = ContextVar("mifal_step_ports", default=None)
#: nodes that start no process: no port block
_NO_PORTS_NODES = frozenset({"start", "end", "join"})
#: issue #218: only these check kinds get their baseline prefetched; `test` and `build` run theirs on first failure
CHEAP_BASELINE_KINDS = frozenset({"lint", "typecheck"})
VERIFY_JSON = "verify.json"
VERIFY_PROGRESS_JSON = "verify-progress.json"  # the commands finished so far: a resumed verify step keeps them
EXPLORE_CI_JSON = "ci.json"  # whether the re-verify runs `test` on a sample (CI runs the full suite)
_TAIL_CHARS = 3000
PROMPT_SEPARATOR = "\n\n---\n\n"
_UNSET: Any = object()  # "not read yet" for a value that may itself be None
_PLANNER_OUTCOMES: dict[str, Outcome] = {"code": "done", "research": "research", "ask": "ask", "deep": "deep"}
PLAN_MD = "plan.md"
RESEARCH_MIN = 100  # a one-line placeholder is not a research document
PLANNER_INVALID = "The planner returned no usable plan (its output was invalid or a placeholder)."
REVIEWER_INVALID = "The reviewer returned no usable verdict (its output was invalid or a placeholder)."
REPAIR_INVALID = "The repairer returned no usable diagnosis (its output was invalid or a placeholder)."
KILLED_RESUME_PROMPT = killed_outside.RESUME_PROMPT  # #1490: what an agent is told when it was stopped from outside
REPAIR_NOTE = (
    "\n\n## Repair\n\nYour previous reply did not contain a valid structured result. Reply again, this time "
    "returning only the required structured output that matches the schema."
)


# --------------------------------------------------------------------------------------------
# Graph helpers
# --------------------------------------------------------------------------------------------


RERUN_NOTE_CHARS = 300  # #1206: how much of the carried text `StepRecord.rerun.note` keeps
RERUN_SUFFIX = " (rerun after flake)"  # the name suffix of the one automatic rerun of a check


TESTS_IN_CI_SUMMARY = "Tests run in CI"


@dataclass
class _DiffSnap:
    """What one step's readers share of the run's diff (issue #257); `head` is the commit `stat` and `patch` describe."""

    base: str
    head: str | None = None
    stat: list[tuple[str, int, int]] | None = None
    patch: str | None = None
    checked: bool = True  # HEAD is known to still be `head`; False from a step's start until a reader looks


class RunGraph:
    """Adjacency view of one run's workflow graph snapshot."""

    def __init__(self, workflow: WorkflowGraph) -> None:
        self.workflow = workflow
        self.nodes = {n.id: n for n in workflow.nodes}
        self.out: dict[str, list[WorkflowEdge]] = {n.id: [] for n in workflow.nodes}
        self.into: dict[str, list[WorkflowEdge]] = {n.id: [] for n in workflow.nodes}
        self.edges = {e.id: e for e in workflow.edges}
        for e in workflow.edges:
            self.out.setdefault(e.source, []).append(e)
            self.into.setdefault(e.target, []).append(e)

    def start(self) -> StartNode:
        for n in self.workflow.nodes:
            if isinstance(n, StartNode):
                return n
        raise RunFailure("invalid_workflow", "The workflow has no Start node")

    def feedback_target(self) -> str:
        """The Start node's `feedback_target`, else the second agent node in BFS order (or the only one)."""
        start = self.start()
        if start.feedback_target and start.feedback_target in self.nodes:
            return start.feedback_target
        agents: list[str] = []
        seen = {start.id}
        queue = deque([start.id])
        while queue:
            for e in self.out.get(queue.popleft(), []):
                if e.target not in seen:
                    seen.add(e.target)
                    queue.append(e.target)
                    if isinstance(self.nodes[e.target], AgentNode):
                        agents.append(e.target)
        if not agents:
            raise RunFailure("invalid_workflow", "The workflow has no agent to receive PR feedback")
        return agents[1] if len(agents) > 1 else agents[0]


def _fmt_tokens(n: int) -> str:
    """Same rule as the web's `formatTokens`: 1.5k below 10k, whole k above, 1.5M from a million."""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1000:
        return f"{n / 1000:.1f}k" if n < 10_000 else f"{round(n / 1000)}k"
    return str(n)


def reviewer_nodes(workflow: WorkflowGraph, project: Project | None = None) -> list[AgentNode]:
    """The agent nodes whose role is `reviewer` (the agent file's role, else an edge into a join), in graph order.
    The agent files are read live, so a changed role counts."""
    out: list[AgentNode] = []
    for node in workflow.nodes:
        if not isinstance(node, AgentNode):
            continue
        meta = load_agent_meta(project, node.agent) if project is not None and node.agent else None
        if resolve_role(node, workflow, meta) == "reviewer":
            out.append(node)
    return out


def initial_frontier(workflow: WorkflowGraph | None, kind: str, project: Project | None = None) -> list[Activation]:
    if kind == "explore":
        return [Activation(node_id=EXPLORE_NODE)]
    if kind in ("verify", "umbrella"):  # no graph: `runtime/verify.py` and `umbrella_run.py` have their own steps
        return []
    assert workflow is not None
    graph = RunGraph(workflow)
    if kind == "review":  # rerun reviews: only the reviewers, in parallel; their join follows through the edges
        return [Activation(node_id=n.id) for n in reviewer_nodes(workflow, project)]
    if kind == "feedback":
        return [Activation(node_id=graph.feedback_target())]
    return [Activation(node_id=graph.start().id)]


# --------------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------------


@dataclass
class BrainShown:
    """The brain section of one prompt: the vault, the notes listed or linked, the notes inlined after a failure."""

    vault: str
    shown: list[str] = field(default_factory=list)
    inlined: list[str] = field(default_factory=list)
    #: toggle `mifal-260-brain-pack`: the notes injected in full
    injected: list[str] = field(default_factory=list)
    #: why each injected note was picked (`failure`, `paths`, `text`, `filler`) and the bytes of the brain section
    reasons: dict[str, str] = field(default_factory=dict)
    pack_bytes: int = 0


def _suffixes(path: str) -> list[str]:
    """`a/b/c.py::t` -> itself and the forms with leading folders dropped (pytest's rootdir may be inside the repo)."""
    parts = path.split("/")
    return ["/".join(parts[i:]) for i in range(len(parts))]


@dataclass
class ExecEnv:
    project: Project
    engine: Engine
    bus: Bus
    ports: Ports
    index: RunIndex
    settings: RuntimeSettings
    is_paused: Callable[[], bool]
    comment_debounce_s: float = 5.0
    watch_interval_s: float = 1.0
    pause_poll_s: float = 0.1
    #: issue #205: the issue on GitHub is read before an agent step at most this often per run (0 = every step)
    issue_check_s: float = 60.0
    #: issue #214: the first reviewer of a round starts alone; the others wait for its first response, but at most this long
    stagger_timeout_s: float = 20.0
    issue_clock: Callable[[], float] = time.monotonic
    #: serialises operations that mutate the shared repository (worktree add, fetch, push): git locks `.git/config`
    git_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    #: `Runtime.git`: takes `git_lock` and names the holder, so a rebase that waits can say what it waits for
    git_hold: Callable[[str], AbstractAsyncContextManager[None]] | None = None

    def git(self, holder: str) -> AbstractAsyncContextManager[None]:
        """`async with env.git("fetching the base"):` the git lock, named while held (a plain lock without a runtime)."""
        return self.git_hold(holder) if self.git_hold is not None else self.git_lock
    #: phase 6: the runtime's `BaselineService` (None: no baselines) and `Runtime.maybe_reverify(git_fetched)`
    baseline: Any = None
    reverify: Callable[[bool], Awaitable[Any]] | None = None
    #: #1488: `Runtime.request_parts_sync(branch, sha)`: a delivered branch may bring a new part of the repo
    parts_sync: Callable[[str, str], None] | None = None
    #: work that outlives the run (the retro): owned by the runtime, which cancels it on stop
    background: set[asyncio.Task[Any]] | None = None
    #: the runtime's `DeployGroup` (Deploy all merged): an automatic verify run asks it for a newer commit to defer to
    group: Any = None
    #: Prod verify messages (`deploy_started`, `deploy_finished`, `passed`, `failed`, `approval`) for chat and the board
    notify: Callable[[str, RunRecord], None] | None = None
    #: the failure policy of a failed verify run (`VerifyRecovery.on_failure`): prod is made safe, one fix run starts
    recover: Callable[[RunRecord], Awaitable[None]] | None = None
    #: #398: the hub-wide Claude usage limit (None: the executor does not look at it)
    usage_limit: UsageLimit | None = None
    #: #383: `Runtime.open_flake_tickets(test ids)` opens the fix tickets that a flake made due, whatever its source
    flake_tickets: Callable[[list[str]], Awaitable[Any]] | None = None
    #: #383: `Runtime.report_base_red(sha, test ids)` opens the one "main is red" ticket of a base commit
    base_red: Callable[[str, list[str]], Awaitable[Any]] | None = None
    #: #726: `Runtime.checking_runs()`: the `<ticket>/<seq>` of the runs executing a check now (None: unknown, no load tag)
    checking_runs: Callable[[], set[str]] | None = None
    #: #1405: the clock of a step's time (`monotonic()`, `sleep()`; None = the real one) and "a mifal update waits for the steps"
    step_clock: Any = None
    update_waiting: Callable[[], bool] | None = None

    @property
    def paths(self) -> RuntimePaths:
        return RuntimePaths(self.project)


def _parse_iso(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _worker_count(env: dict[str, str]) -> int | None:
    """The pytest-xdist worker cap a check ran with, for its result.json (#382)."""
    value = env.get("PYTEST_XDIST_AUTO_NUM_WORKERS", "")
    return int(value) if value.isdigit() else None


def load_allowed_env(project: Project) -> dict[str, str]:
    """The repo's allow-listed env vars (docs/repo-knowledge.md §8); a broken `.env` never fails a run."""
    try:
        return dict(envvars.allowed_env(project))
    except Exception as exc:  # noqa: BLE001
        log.warning("could not read the allowed env: %s", exc)
        return {}


def redactor_for(allowed: Mapping[str, str]) -> Redactor:
    """A Redactor that also hides the allowed env values (whatever their names look like, see `allowed_values`)."""
    return Redactor(extra_values=allowed_values(allowed))


def _tail_text(text: str, limit: int = _TAIL_CHARS) -> str:
    text = text.strip()
    return text if len(text) <= limit else "…" + text[-limit:]


def _final_text(result: AgentResult, parsed: Any) -> str:
    """The text saved as the step's output.md: the rendered verdict or plan for a structured step, else the agent's text."""
    if isinstance(parsed, VerdictOutput):
        return render_verdict_md(parsed)
    for attr in ("plan_md", "answer_md", "summary_md", "diagnosis_md"):
        value = getattr(parsed, attr, None)
        if isinstance(value, str) and value:
            return value
    return result.text


def _read_text(path: Path, limit: int = 200_000) -> str:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            return fh.read(limit)
    except OSError:
        return ""


def _pick_billing(a: str | None, b: str | None) -> Any:
    """A subscription wins over api (a run mixing both still shows the subscription); None never overwrites."""
    return "subscription" if "subscription" in (a, b) else (b or a)


def _merge_results(a: AgentResult, b: AgentResult) -> AgentResult:
    """Sum of two attempts of one step (repair retry): usage adds up, the later attempt decides the rest."""
    tokens = TokenUsage(
        input=a.tokens.input + b.tokens.input, output=a.tokens.output + b.tokens.output,
        cache_read=a.tokens.cache_read + b.tokens.cache_read, cache_write=a.tokens.cache_write + b.tokens.cache_write,
    )
    turns = None if a.num_turns is None and b.num_turns is None else (a.num_turns or 0) + (b.num_turns or 0)
    return b.__class__(
        status=b.status, text=b.text, structured=b.structured, limit=b.limit, error=b.error,
        cost_usd=a.cost_usd + b.cost_usd, tokens=tokens, num_turns=turns, session_id=b.session_id or a.session_id,
        duration_ms=a.duration_ms + b.duration_ms, model=b.model or a.model,
        billing=_pick_billing(a.billing, b.billing), session=b.session or a.session, schema_failed=b.schema_failed,
    )


def _finding_counts(v: VerdictOutput) -> FindingCounts:
    return FindingCounts(**{sev: sum(1 for f in v.findings if f.severity == sev) for sev in ("blocking", "should_fix", "nice_to_have")})


def _effective_verdict(v: VerdictOutput) -> str:
    """Findings decide the verdict: any blocking or should-fix finding means `request_changes`."""
    if any(f.severity in ("blocking", "should_fix") and not spec_review.exempt_finding(f) for f in v.findings):
        return "request_changes"
    if any(spec_review.exempt_finding(f) for f in v.findings):
        return "approve"  # only "screenshot tests not run" findings are open: the Coder cannot fix them (#953)
    return v.verdict


def _verdict_summary(v: VerdictOutput) -> str:
    counts = _finding_counts(v).model_dump()
    parts = [v.verdict.replace("_", " ")]
    parts += [f"{n} {sev.replace('_', '-')}" for sev, n in counts.items() if n]
    return " · ".join(parts)


# --------------------------------------------------------------------------------------------
# Executor
# --------------------------------------------------------------------------------------------


FEATURE_BRAIN_PACK = "mifal-260-brain-pack"



class _BaselineTimeout(Exception):
    """The baseline run took longer than `baseline_timeout_min` (#472)."""


def _baseline_state(snap: dict[str, Any], waiting: bool, counts: bool, minutes: int) -> str:
    """The live text of the baseline run: `412 of 1,180 tests, 38 min` or `waiting for a test slot (2 ahead)`."""
    if waiting:
        ahead = snap.get("ahead")
        return "waiting for a test slot" + (f" ({ahead} ahead)" if ahead is not None else "") + f", {minutes} min"
    if counts and snap.get("total"):
        return f"{snap.get('done', 0):,} of {snap['total']:,} tests, {minutes} min"
    return f"running, {minutes} min"


_CLEAN_MERGES_MAX = 5  # clean merges of the base branch before CI in one run (#1314); conflicts keep `_MAIN_MERGES_MAX`
_MAIN_MERGES_MAX = 3  # merges of the base branch in one run (`_main_conflict_first`): a busy main must not keep a run going


def _kept_text(kept: list[str]) -> str:
    return f"; kept the lines both sides added in {', '.join(kept[:5])}" if kept else ""


QUESTIONS_PROMPT_MD = "prompt-questions.md"  # #1474: the one repair of the Planner's questions
FOLLOW_UP_PROMPT_MD = "prompt-missing-rows.md"  # #1161: the second Spec ask; `prompt.md` keeps the first


class RunExecutor(StepTimeMixin):
    def __init__(self, env: ExecEnv, record: RunRecord, workflow: WorkflowGraph | None) -> None:
        if record.default_model and record.default_model != env.settings.default_model:  # #1349: a started run keeps its model
            env = replace(env, settings=env.settings.model_copy(update={"default_model": record.default_model}))
        self.env = env
        self.record = record
        self.workflow = workflow
        self.graph = RunGraph(workflow) if workflow else None
        self.paths = env.paths
        #: phase 6: allow-listed env vars (agents, checks, setup), and a redactor that hides their values
        self._allowed = load_allowed_env(env.project)
        self.redactor = redactor_for(self._allowed)
        self.comment: StatusComment | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self._bg: set[asyncio.Task[None]] = set()
        self._abort: RunFailure | None = None
        self._killed_once: set[tuple[str, int | None]] = set()  # #1490: agents stopped from outside once already
        self._finished = False
        self._t0: dict[str, float] = {}
        self._label_lock = asyncio.Lock()
        self._feedback: FeedbackBrief | None = None
        self._conflict_files: list[str] | None = None
        self._uncounted_fail: str | None = None  # #579: a CI conflict sent to the Coder is not a CI failure
        self._issue: GhIssueDetail | None = None
        #: issue #205: when the issue was last read (or loaded), the issue and its criteria as the Coder last saw them
        self._issue_checked_at: float | None = None
        self._coder_issue: GhIssueDetail | None = None
        self._coder_criteria: str | None = None
        #: node id -> the "issue changed" markdown for the next step of that node (after a continue or a re-plan)
        self._node_change: dict[str, str] = {}
        self._node_why: dict[str, RerunReason] = {}  # #1206: why a node's carried text is there (a Planner re-run)
        self._cancelled_by: RunActor | None = None  # #1206: who asked for the stop, when an entry point said
        #: #828: notes of the umbrella inspector the next step has not read (under `INSPECTOR_ANY`; they are also on disk)
        self._inspector_notes: dict[str, str] = dict(inspector.pending_notes(env.paths, record))
        self._sync_inspector_notes()
        #: issue #206: the tickets the planner brief listed as in flight (its overlaps must name one of them), and the
        #: ticket the run ends waiting for ("wait" answer of an overlap review)
        self._in_flight: set[int] = set()
        #: the toggle block reason the Planner brief read, kept for `_finish_planner` (one `compute_state` per step)
        self._planner_block: str | None = _UNSET
        self._blocked_wait: int | None = None
        #: step id -> the "issue changed" markdown its brief carries
        self._step_change: dict[str, str] = {}
        self._step_why: dict[str, str] = {}  # Coder step -> why it runs again, when no failed step before it says so
        #: step ids that ended `skipped` (no script for the check kind)
        self._skipped: set[str] = set()
        #: #750: the UI and UX reviewers run together; one makes the run's phone shots, the other finds them made
        self._phone_lock = asyncio.Lock()
        # issue #257: the run's diff against its base, read once and reused by every reader of the same step
        self._diff_snap: _DiffSnap | None = None
        self._diff_lock = asyncio.Lock()
        #: #1392: step id -> the stopped step before it on the same node (the time limit text says the limit is the same)
        self._stopped_before: dict[str, stopped_step.Stopped] = {}
        self._time_setup()  # #1405
        count = getattr(self.env.ports.git, "count", None)
        self._git_count0 = count if isinstance(count, int) else None  # the run's share is what starts after this
        self._steps_running = 0
        self._local_plans: dict[str, local_tests.LocalPlan] = {}  # step id -> what a test check runs (#302)
        self._local_inputs: dict[str, tuple[str, list[str]]] = {}  # step id -> (test command, quarantined ids)
        #: step id -> the staggered-start gate of its reviewer round (issue #214)
        self._gates: dict[str, StaggerGate] = {}
        #: failed check step id -> (target, failed step, reason, output tail) of its environment problem (handled after the step ends)
        self._env_flags: dict[str, tuple[str, StepRecord, str, str]] = {}
        #: check step ids that failed only on known flaky tests (#243): rerun once, no traversal and no Repair step
        self._flaky_reruns: set[str] = set()
        #: check node id -> the known flaky test ids its rerun is narrowed to
        self._rerun_ids: dict[str, list[str]] = {}
        self._force_setup = False
        self._go_skip = ""  # #1563: the `-skip` pattern of this tests step
        self._autonomous_cache: bool | None = None  # `_autonomous`: an autonomous umbrella's run never asks
        #: stacked umbrellas: set when the blocker failed; the run then ends `waiting` instead of cancelled
        self._stack_pause: StackHold | None = None
        self._replan = False
        self.replanned = False  # True once the run stopped at the replan boundary
        #: #398: the Claude usage limit paused the run: when it resumes, and the failure a research agent met meanwhile
        self._usage_until: datetime | None = None
        self._usage_failure: RunFailure | None = None
        #: #713: the brokers of the agent steps running now (an answer from the UI wakes their held calls)
        self._web_brokers: list[web_req.WebBroker] = []

    # ---- small helpers ---------------------------------------------------------------------

    @property
    def run_dir(self) -> Path:
        return self.paths.run_dir(self.record.ticket, self.record.seq)

    @property
    def worktree(self) -> Path:
        return self.paths.worktree(self.record.ticket)

    def _event(self, type_: str, message: str, **data: object) -> None:
        append_event(self.paths, self.record.ticket, self.record.seq, type_, message, **data)

    def _save(self, step: StepRecord | None = None) -> None:
        r = self.record
        r.active = [s.node_id for s in r.steps if s.status == "running"]
        save_record(self.paths, r)
        if step is not None:
            save_step(self.paths, r, step.index)
        self.env.index.upsert(r)
        self.env.bus.run(r.ticket, r.seq)
        if step is not None:
            self.env.bus.step(r.ticket, r.seq, step.id)
        self.env.bus.board()
        if self.comment is not None:
            self._spawn_bg(self.comment.update())

    def _spawn_bg(self, coro: Any) -> None:
        t = asyncio.create_task(coro)
        self._bg.add(t)
        t.add_done_callback(self._bg.discard)

    async def _gh(self, fn: Callable[..., Any], *args: Any) -> Any:
        try:
            return await asyncio.to_thread(fn, *args)
        except GitHubError as exc:
            raise RunFailure("github_error", str(exc)) from exc

    async def _git(self, fn: Callable[..., Any], *args: Any) -> Any:
        try:
            return await asyncio.to_thread(fn, *args)
        except GitError as exc:
            raise RunFailure("git_error", str(exc)) from exc

    def cancel(self) -> None:
        """Stop the run: cancel running steps, finish as `cancelled`."""
        self._cancelled_by = self._cancelled_by or origin.actor_for("cancel")
        self._abort_run(RunFailure("cancelled", "Cancelled"))

    def pause_with_hold(self, hold: StackHold) -> None:
        """Stop the run because of a hold (the blocker it is stacked on failed, or the umbrella inspector's pause): it
        ends `waiting` with the hold (no failed label), and the stacker resumes it from the step that was stopped."""
        self._stack_pause = hold
        self._abort_run(RunFailure(HOLD_REASONS[hold.kind], hold.reason))

    pause_for_stack = pause_with_hold

    def request_replan(self) -> None:
        """The umbrella inspector's re-plan: stop at the next step boundary (never in the middle of a step) and end
        the run `cancelled` with reason `replan`; the runtime then starts a new run at the Planner."""
        self._replan = True
        self._cancelled_by = self._cancelled_by or origin.actor_for("replan")

    def _abort_run(self, failure: RunFailure) -> None:
        if self._abort is None:
            self._abort = failure
        for t in list(self._tasks):
            t.cancel()

    # ---- entry point -----------------------------------------------------------------------

    async def run(self) -> None:
        r = self.record
        watcher: asyncio.Task[None] | None = None
        try:
            if r.status == "queued" and r.started_at:
                await self._continue()  # phase 5: answered User review
            elif r.status == "queued":
                await self._start()
            else:
                self._begin_resumed()
            watcher = asyncio.create_task(self._watch())
            self._drop_stale_web_holds()
            await self._finish_answered()
            if r.kind not in ("explore", "review") and await self._run_inline(self._setup_phase()):
                await self._answer_autonomous_waits()  # never ask: a setup problem is answered at once, the walk goes on
                if self._abort is not None:
                    raise self._abort
                if self._waiting_unanswered():
                    await self._park()
                    return
            if await self._walk():
                await self._park()
                return
            if r.kind == "review":
                await self._post_rerun_comment()
            await self._finish("succeeded")
        except RunFailure as f:
            await self._finish("cancelled" if f.reason in ("cancelled", "replan") else "failed", f)
        except asyncio.CancelledError:
            await self._drain()  # engine shutdown: leave everything as it is, recovery resumes the run
            raise
        except Exception as exc:  # a bug or an unexpected adapter failure must still end the run cleanly
            log.exception("run %s/%s crashed", r.ticket, r.seq)
            await self._finish("failed", RunFailure("step_error", f"{type(exc).__name__}: {exc}"))
        finally:
            if watcher is not None:
                watcher.cancel()
            if self.comment is not None:
                self.comment.close()
            for t in list(self._bg):
                t.cancel()

    async def _run_inline(self, coro: Awaitable[Any]) -> Any:
        """Await `coro` as a tracked task, so a cancel or the run limit stops it like any step."""
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        try:
            return await task
        except asyncio.CancelledError:
            if self._abort is not None:
                raise self._abort from None
            raise
        finally:
            self._tasks.discard(task)

    # ---- run start -------------------------------------------------------------------------

    def _reset_request(self) -> tuple[bool, bool]:
        """(reset, replace_ok) from the `run.created` event: a reset was asked for, and a person confirmed that it
        may replace the work on an open PR."""
        try:
            for line in self.paths.events(self.record.ticket, self.record.seq).read_text(encoding="utf-8").splitlines():
                ev = json.loads(line)
                if ev.get("type") == "run.created":
                    data = ev.get("data", {})
                    return bool(data.get("reset")), bool(data.get("replace_ok"))
        except (OSError, ValueError):
            pass
        return False, False

    async def _decide_reset(self, git: Any, hub: Any, branch: str) -> bool:
        """Whether this run resets its branch. Only a person's confirmed start may reset a branch that has an open
        PR (the old head is kept at `refs/mifal/replaced/<n>-<seq>` and the PR gets a comment first); sync and every
        other path continue on the branch. A PR lookup that fails also continues: never reset without knowing."""
        reset, replace_ok = self._reset_request()
        r = self.record
        if not reset or r.kind != "issue" or r.issue is None:
            return reset
        try:
            pr = await self._gh(hub.find_pr, branch)
        except RunFailure as exc:
            self._event("warning", f"Could not look up the PR of {branch} ({exc}): continuing on the branch instead of resetting it")
            return False
        if pr is None or pr.state != "open":
            return True
        if not replace_ok:
            self._event(
                "info", f"PR #{pr.number} is open on {branch}: continuing on the branch instead of resetting it",
            )
            return False
        ref = f"refs/mifal/replaced/{r.issue.number}-{r.seq}"
        await self._git(git.fetch, branch)
        old = await self._git(git.rev_parse, f"origin/{branch}")
        await self._git(git.save_ref, old, ref)  # never reset without the ref
        try:  # the ref is what makes the reset safe; the comment is a courtesy
            await self._gh(
                hub.create_comment, pr.number,
                f"mifal run {r.seq} replaces the work on this PR. The previous head `{old[:7]}` is kept at `{ref}`.",
            )
        except RunFailure as exc:
            self._event("warning", f"Could not comment on PR #{pr.number} ({exc}): replacing its work anyway")
        r.replaced = ReplacedPr(pr=pr.number, old_head=old, ref=ref)
        self._event("info", f"Replacing the work on PR #{pr.number}: its head {old[:7]} is kept at {ref}")
        return True

    async def _merge_base_in(self, git: Any, branch: str, base: str) -> None:
        """Conflict run: bring the PR branch up to date, then merge the base into it. Conflict markers stay in the
        worktree for the Coder; the conflicted files go into its brief."""
        try:
            await self._git(git.fast_forward, self.worktree, branch)
        except RunFailure as exc:
            log.info("could not fast-forward %s: %s", branch, exc)  # a local-only commit: merge on top of it
        self._conflict_files, kept = await self._merge_main(git, base)
        self._event("info", f"Merged {base} into {branch}: {len(self._conflict_files)} conflicted file(s){_kept_text(kept)}")

    async def _merge_main(self, git: Any, base: str) -> tuple[list[str], list[str]]:
        """`git merge origin/<base>` in the worktree, under the caller's git lock: `(files still in conflict, files where
        both sides only added lines and both were kept)`. With no file left the merge is committed; the caller runs the
        checks on it. A git error leaves no merge behind."""
        conflicted = await self._git(git.merge_in, self.worktree, f"origin/{base}")
        if not conflicted:
            return [], []
        try:
            kept = await self._git(git.keep_both, self.worktree, conflicted)
            left = [f for f in conflicted if f not in kept]
            if not left:
                await self._git(git.commit_all, self.worktree, f"Merge {base}, both sides kept in {', '.join(kept)}")
        except RunFailure:
            await self._git(git.merge_abort, self.worktree)
            raise
        return left, kept

    async def _start_review(self) -> None:
        """Rerun reviews: the issue's worktree and branch as they are, plus whatever was pushed to the PR branch since.
        Fetch and fast-forward only: never a reset, no labels, no status comment, no setup."""
        r, ports = self.record, self.env.ports
        if ports.git is None:
            raise RunFailure("git_error", "This project is not a git repository")
        if ports.github is None:
            raise RunFailure("github_error", "No GitHub repository is configured")
        git = ports.git
        assert r.issue is not None
        base = r.base_branch or self.env.settings.base_branch or (await self._gh(ports.github.repo)).default_branch
        branch = r.branch or integration.final_branch(self.env.engine, r.issue.number) or issue_branch(r.issue.number)
        async with self.env.git("fetching the base for a run"):
            await self._git(git.fetch, base)
            await self._git(git.fetch, branch)  # unlike feedback, a branch we cannot fetch is fatal
            await self._git(git.ensure_worktree, self.worktree, branch, f"origin/{base}", False)
            await self._git(git.fast_forward, self.worktree, branch)
            r.base_branch, r.branch = base, branch
            r.base_sha = await self._git(git.merge_base, f"origin/{base}", "HEAD", self.worktree)
        r.worktree = self.worktree.relative_to(self.env.project.root).as_posix()
        self._load_issue()
        r.status = "running"
        r.started_at = now_iso()
        self._event("run.started", f"Run {r.seq} started: rerun of the reviews on {branch}")
        self._save()

    async def _post_rerun_comment(self) -> None:
        denv = DeliverEnv(paths=self.paths, git=self.env.ports.git, github=self.env.ports.github, emit=self._event)
        await post_rerun_comment(denv, self.record)

    async def _start(self) -> None:
        r, ports = self.record, self.env.ports
        if r.kind == "review":
            await self._start_review()
            return
        if r.kind != "explore":
            if ports.git is None:
                raise RunFailure("git_error", "This project is not a git repository")
            if ports.github is None:
                raise RunFailure("github_error", "No GitHub repository is configured")
            git, gh = ports.git, ports.github
            assert r.issue is not None
            own_base = (
                integration.target_base(self.env.engine, r.issue.number)  # a sub-ticket of an umbrella run as one
                if r.kind in ("issue", "feedback") else None
            ) or self.env.settings.base_branch or (await self._gh(gh.repo)).default_branch
            branch = integration.final_branch(self.env.engine, r.issue.number) or issue_branch(r.issue.number)
            async with self.env.git("fetching the base for a run"):
                stacked = r.stack_on is not None and r.kind in ("issue", "feedback")
                # looked up under the lock of the fetch: the wait for the lock can take a minute, and the blocker merges
                # (and GitHub deletes its branch) meanwhile
                keep_way_back = False  # #1489: the blocker merged: the stack fields stay until the move onto the base
                if stacked and not await self._fetch_stacked_base(git, issue_branch(r.stack_on)):  # type: ignore[arg-type]
                    keep_way_back = await self._blocker_merged(gh)
                    self._event("info", f"Base #{r.stack_on} is gone ({issue_branch(r.stack_on)} no longer exists): "  # type: ignore[arg-type]
                                        "starting on the base branch")
                    if not keep_way_back:
                        r.stack_on = r.stack_base_sha = r.stack_pr = None
                    stacked = False
                # stacked umbrellas: the blocker's branch is the base of this ticket
                base = issue_branch(r.stack_on) if stacked else own_base  # type: ignore[arg-type]
                if not stacked:
                    await self._git(git.fetch, base)
                if r.kind == "feedback":
                    try:  # the PR branch may have moved on GitHub; best effort
                        await asyncio.to_thread(git.fetch, branch)
                    except GitError as exc:
                        log.info("could not fetch %s: %s", branch, exc)
                r.base_branch = base
                r.base_sha = await self._git(git.rev_parse, f"origin/{base}")
                if keep_way_back and r.stack_base_sha is not None:
                    r.base_sha = r.stack_base_sha  # the branch still holds the blocker's commits below its own
                if stacked:
                    # a fresh start and a conflict run begin from the blocker's head; any other rerun keeps the head
                    # the branch was stacked on (the restack moves it), so its diff is still only this ticket's.
                    # A reset run never carries a recorded `stack_base_sha`: only a fresh issue run resets, and it
                    # decides its stack at start (the carry-over in `Runtime.create_run` is for resume/feedback/review)
                    conflict = r.feedback is not None and r.feedback.kind == "conflict"
                    if r.stack_base_sha is None or conflict:
                        r.stack_base_sha = r.base_sha
                    else:
                        r.base_sha = r.stack_base_sha
                r.branch = branch
                reset = await self._decide_reset(git, gh, branch)
                r.discarded = reset
                if keep_way_back and reset:  # a fresh branch on the base holds nothing of the blocker
                    r.stack_on = r.stack_base_sha = r.stack_pr = None
                    keep_way_back = False
                    r.base_sha = await self._git(git.rev_parse, f"origin/{base}")
                await self._git(git.ensure_worktree, self.worktree, branch, f"origin/{base}", reset)
                if not reset and not stacked and not keep_way_back and r.kind == "issue":
                    try:  # continuing on an existing branch: its diff starts where it left the base, not at today's base
                        r.base_sha = await self._git(git.merge_base, f"origin/{base}", "HEAD", self.worktree)
                    except RunFailure as exc:
                        log.info("could not find the merge base of %s: %s", branch, exc)
                if r.kind == "feedback" and r.feedback is not None and r.feedback.kind == "conflict":
                    if keep_way_back and await self._move_conflict_run_onto_base(git, branch, base):
                        pass  # the blocker's commits are dropped: nothing left to merge
                    else:
                        await self._merge_base_in(git, branch, base)
            r.worktree = self.worktree.relative_to(self.env.project.root).as_posix()
            self._load_issue()
            self._warn_without_spec_review()
            self._plan_first_for_feedback()
            self._prefetch_baselines()
            await self._reverify()
            await self._apply_labels(on_start(trigger_label(self.workflow), final_label(self.workflow)))
            self.comment = StatusComment(
                gh, r.issue.number, lambda: self.record, self._event, self.env.comment_debounce_s
            )
            r.status_comment_id = await self.comment.create()
        r.status = "running"
        r.started_at = now_iso()
        self._event("run.started", f"Run {r.seq} started")
        self._save()

    async def _move_conflict_run_onto_base(self, git: Any, branch: str, base: str) -> bool:
        """A `conflict` run on a branch that still holds a merged blocker's commits: the move onto the base (as the CI step
        does) first. True when the branch is on the base now; a conflict leaves the branch as it was (False)."""
        from .stack import move_onto_base, unstack_record

        r = self.record
        try:  # commits only on the PR branch (a person's push) must be in the head that is rebased, or the push drops them
            await self._git(git.fast_forward, self.worktree, branch)
        except RunFailure as exc:
            log.info("could not fast-forward %s before the move: %s", branch, exc)
            return False  # diverged: the merge path keeps both sides
        try:
            head = await self._git(git.rev_parse, "HEAD", self.worktree)
            outcome, _files = await move_onto_base(git, self.worktree, base, r.stack_base_sha, head, in_run=True)
            if outcome == "conflict":
                return False
            new_base = await self._git(git.merge_base, f"origin/{base}", "HEAD", self.worktree)
        except (RunFailure, GitError) as exc:
            self._event("warning", f"Could not move onto {base} before the merge: {exc}")
            return False
        unstack_record(r, base, new_base)
        self._event("stack.retargeted", f"Retargeted onto {base}", base=base)
        return True

    async def _blocker_merged(self, gh: Any) -> bool:
        """Is the blocker's PR merged (its branch is gone because of that), with the stack base recorded? Then a run
        keeps `stack_on`, `stack_base_sha` and `stack_pr`: the move onto the base branch drops the blocker's commits."""
        r = self.record
        if r.stack_pr is None or r.stack_base_sha is None:
            return False
        try:
            return (await self._gh(gh.get_pr, r.stack_pr)).state == "merged"
        except RunFailure as exc:
            self._event("warning", f"Could not read the base PR #{r.stack_pr}: {exc}")
            return False

    async def _fetch_stacked_base(self, git: Any, branch: str) -> bool:
        """Fetch the blocker's branch; False when it no longer exists (merged, and GitHub deleted it)."""
        if not await self._git(git.remote_branch_exists, branch):
            return False
        try:
            await self._git(git.fetch, branch)
        except RunFailure:
            if await self._git(git.remote_branch_exists, branch):
                raise
            return False
        return True

    def _warn_without_spec_review(self) -> None:
        """#940: a design ticket on a workflow with no Spec review is never compared with the design: say so."""
        from .design_state import DESIGN_MARKER_RE
        from .spec_review import SPEC_WARNING, has_spec_review

        r = self.record
        if self._issue is None or self.workflow is None or DESIGN_MARKER_RE.search(self._issue.body or "") is None:
            return
        if has_spec_review(self.workflow) or SPEC_WARNING in r.warnings:
            return
        r.warnings.append(SPEC_WARNING)
        self._event("warning", SPEC_WARNING)

    def _begin_resumed(self) -> None:
        r = self.record
        if r.kind == "review":
            self._load_issue()
        elif r.kind != "explore" and self.env.ports.github is not None and r.issue is not None:
            self._load_issue()
            self.comment = StatusComment(
                self.env.ports.github, r.issue.number, lambda: self.record, self._event,
                self.env.comment_debounce_s, comment_id=r.status_comment_id,
            )
        self._save()

    async def _continue(self) -> None:
        """A queued run that had already started: its User review was answered (docs/research-review.md §5)."""
        r, ports = self.record, self.env.ports
        if r.kind != "explore":
            if ports.git is None:
                raise RunFailure("git_error", "This project is not a git repository")
            if ports.github is None:
                raise RunFailure("github_error", "No GitHub repository is configured")
            assert r.issue is not None
            base = r.base_branch or self.env.settings.base_branch or "main"
            branch = r.branch or integration.final_branch(self.env.engine, r.issue.number) or issue_branch(r.issue.number)
            async with self.env.git("adding a worktree"):
                await self._git(ports.git.ensure_worktree, self.worktree, branch, f"origin/{base}", False)
            self._load_issue()
            self.comment = StatusComment(
                ports.github, r.issue.number, lambda: self.record, self._event, self.env.comment_debounce_s,
                comment_id=r.status_comment_id,
            )
            await self._apply_labels(lambda held: on_continue(held))
        r.status = "running"
        self._event("run.continued", f"Run {r.seq} continues after the answer")
        self._save()

    async def _finish_answered(self) -> None:
        """Waiting steps whose review was answered finish as `answered` and the run walks on from them."""
        r = self.record
        for step in sorted(r.steps, key=lambda s: s.index):
            review = step.review
            if step.status != "waiting" or review is None or not review.answered_at:
                continue
            step.outcome = "answered"
            step.summary = (
                f"Answered by @{review.answered_by}" if review.answered_by
                else "Answered by the manager" if review.answer_source == "manager"
                else "Answered by mifal (autonomous umbrella)" if review.answer_source == "autonomous" else "Answered in mifal"
            )
            started = _parse_iso(step.started_at)
            if started is not None:  # the wait counts: the step ran from its start until the answer
                self._t0[step.id] = time.monotonic() - (datetime.now(timezone.utc) - started).total_seconds()
            if r.waiting_step == step.id:
                r.waiting_step = None
            self._finish_step(step, "succeeded")
            if review.kind == "more_time":  # #1405: the stopped step goes on with the new limit, or the run ends as a timeout
                self._answer_more_time(review)
                continue
            if review.kind == "web_access":  # the parked agent step goes on, resuming its session; never traverse an edge
                self._apply_web_choices(review)
                r.frontier.append(Activation(node_id=review.target or "", parents=[step.id]))
                self._save()
                continue
            if review.web_choices:  # the hosts on the plan screen
                self._apply_web_choices(review)
            if review.kind == "text_changed":  # the new text, the old text, or stop (docs/security.md)
                await self._answer_text_changed(step, review)
                continue
            if review.kind == "ticket_changed":  # the held reviewers go on, or the planner starts again
                self._answer_ticket_changed(step, review)
                continue
            if review.kind == "overlap":  # the held Coder goes on, the planner narrows the plan, or the run waits
                self._answer_overlap(step, review)
                continue
            if review.kind == "screenshots":  # accept without screenshots, or run the tests again
                self._answer_screenshots(step, review)
                continue
            if review.kind == "no_change":  # accept the findings, one more Coder round, the ticket changed, or stop
                await self._answer_no_change(step, review)
                continue
            if review.kind == "not_done":  # merge anyway, or back to the Coder / the Planner with the note
                await self._answer_not_done(step, review)
                continue
            if review.kind == "environment" and review.answer_source == "autonomous":  # never run it again: go on, the gate checks
                await self._go_on_after_environment(review, step)
                continue
            if review.kind == "environment":  # run the target again; never traverse an edge
                if review.target == SETUP_TARGET:
                    self._force_setup = True
                elif review.target:
                    note = review.note.strip()
                    found = self._fail_coder(review.target) if note else None
                    if found is not None and not self._reaches(found[0].id, review.target):
                        found = None  # the Coder has no way back to the check: run the check again, as without a note
                    if found is not None:  # a note is for the Coder: a fix round; its edges run the check again
                        coder, _edge = found
                        self._node_change[coder.id] = (
                            f"A person answered the environment problem on {review.target} with this note:\n\n{note}")
                        r.frontier.append(Activation(node_id=coder.id, parents=[step.id]))
                    else:
                        r.frontier.append(Activation(node_id=review.target, parents=[step.id]))
                    self._save()
                continue
            if review.kind == "verify" and review.answer_source == "autonomous":  # the Coder found nothing: close, never loop
                await self._close_nothing_to_do(step)
                continue
            await self._traverse(step, "answered")

    async def _close_nothing_to_do(self, step: StepRecord) -> None:
        """Never ask: the Coder changed nothing and the Verify review was answered by the table. Where "Run as one" waits for
        a person's "Close: nothing to do", the run ends as succeeded without a PR and the ticket is closed with a note (as
        `Runtime.close_review` does): following the `answered` edge would send it round Planner, Coder, Verify again with no
        end. The ticket leaves the open ones of the umbrella and its dependants go on. The umbrella's own runs are not closed
        here: they fail as today."""
        r = self.record
        number = int(r.ticket) if r.ticket.isdigit() else 0
        if r.kind != "issue" or r.issue is None or integration.umbrella_of_sub(self.env.engine, number) is None:
            raise RunFailure("step_error", "The Coder found nothing to change, and nobody can be asked in an autonomous umbrella", step.id)
        source = next((s for s in r.steps if s.id == step.review.source_step), None) if step.review is not None else None
        why = self.redactor.text((source.summary if source is not None else "") or "the Coder found nothing to change")
        note = f"Closed by mifal (autonomous umbrella): nothing to do. {why.strip()[:500]}"
        gh = self.env.ports.github
        if gh is not None:
            await self._gh(gh.close_issue, number, note, "completed")
        with Session(self.env.engine) as s:
            row = s.get(IssueRow, number)
            if row is not None:
                row.state = "closed"
                s.add(row)
                s.commit()
        step.summary = "Closed: nothing to do (autonomous umbrella)"
        never_ask.log_row(self.env, number, "decided", f"#{number} is closed: nothing to do. {why.strip()[:300]} The gate checks it.")
        r.frontier = []
        self._finished = True
        self._save(step)

    async def _go_on_after_environment(self, review: StepReview, step: StepRecord) -> None:
        """Never ask: the check or step that had an environment problem counts as passed (`pass` for a check, `done` for
        an agent) and the walk follows that edge; a setup problem just goes on. The gate checks the result."""
        failed = next((s for s in self.record.steps if s.id == review.source_step), None)
        if review.target == SETUP_TARGET or failed is None:
            self._save()
            return
        await self._traverse(failed, "pass" if failed.node_type == "check" else "done")

    def _waiting_unanswered(self) -> bool:
        return any(s.status == "waiting" and not (s.review is not None and s.review.answered_at) for s in self.record.steps)

    def _waiting_steps(self) -> list[StepRecord]:
        return sorted((s for s in self.record.steps if s.status == "waiting"), key=lambda s: s.index)

    async def _park(self) -> None:
        """Nothing runs and a User review waits: end the executor without finishing the run (frees the slot)."""
        r = self.record
        waiting = self._waiting_steps()
        r.status = "waiting"
        r.waiting_step = waiting[0].id
        r.waiting_since = r.waiting_since or now_iso()
        self._event("run.waiting", f"Run {r.seq} waits for an answer at {waiting[0].node_name}", step=waiting[0].id)
        self._save()
        if self.comment is not None:
            await self.comment.flush()

    def _load_issue(self) -> None:
        try:
            self._issue = GhIssueDetail.model_validate_json(
                self.paths.issue_json(self.record.ticket).read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            self._issue = None
        self._issue_checked_at = self.env.issue_clock()
        if self._issue is not None and any(s.role == "coder" for s in self.record.steps):  # a resumed run
            self._coder_issue = self._issue
            self._coder_criteria = criteria_of(self._issue.body)

    # ---- labels ----------------------------------------------------------------------------

    async def _apply_labels(self, make_change: LabelChange | Callable[[list[str]], LabelChange]) -> None:
        gh, r = self.env.ports.github, self.record
        if gh is None or r.issue is None or r.kind in ("explore", "review"):
            return  # a rerun of the reviews never changes labels
        async with self._label_lock:
            change = make_change(r.labels) if callable(make_change) else make_change
            if not change:
                return
            n = r.issue.number
            present = set(r.labels) | set(self._cached_labels())
            try:
                if change.remove:
                    await asyncio.to_thread(gh.remove_labels, n, list(change.remove))
                if change.add:
                    await asyncio.to_thread(gh.add_labels, n, list(change.add))
            except GitHubError as exc:
                self._event("error", f"Could not update labels: {exc}")
                return
            r.labels = apply(r.labels, change)
            for name in change.remove:
                if name in present:  # removing a label the issue never had is not news
                    self._event("label.removed", f"Removed label {name}", label=name)
            for name in change.add:
                self._event("label.added", f"Added label {name}", label=name)
            self._mirror_labels(change)

    def _save_follow_ups(self, step: StepRecord, verdict: VerdictOutput) -> None:
        """Keep the reviewer's `nice_to_have` findings as pending follow-ups. Never fails the review; a retried
        step does not save the same item twice."""
        items = [f for f in verdict.findings if f.severity == "nice_to_have"]
        if not items:
            return
        r = self.record
        try:
            with Session(self.env.engine) as s:
                for f in items:
                    summary = self.redactor.text(f.summary.strip())[:_FOLLOW_UP_MAX]
                    if not summary:
                        continue
                    # one item per reviewer and summary in a run: a review loop re-reports the same finding each pass
                    stmt = select(FollowUp.id).where(
                        FollowUp.run_ticket == r.ticket, FollowUp.run_seq == r.seq,
                        FollowUp.reviewer == step.node_name, FollowUp.summary == summary,
                    )
                    if s.exec(stmt).first() is not None:
                        continue
                    file = self.redactor.text(f.file.strip())[:500] if f.file else None
                    twin = followup_triage.find_duplicate(s, file or None, summary)
                    if twin is not None:  # the same finding again: count it, do not store it twice
                        followup_triage.bump_seen(twin, r.ticket, r.seq)
                        s.add(twin)
                        continue
                    detail = f"Suggested fix: {self.redactor.text(f.fix.strip())}" if f.fix else ""
                    s.add(FollowUp(
                        summary=summary, detail=detail[:_FOLLOW_UP_MAX], reviewer=step.node_name,
                        run_ticket=r.ticket, run_seq=r.seq, step_id=step.id,
                        impact=f.impact, effort=f.effort, category=f.category,
                        file=file or None, line=f.line if file else None,
                        pr_number=r.pr.number if r.pr else None, workflow_id=r.workflow_id,
                        ranked_by="reviewer" if f.impact else None,
                    ))
                s.commit()
        except Exception:  # noqa: BLE001 - a DB hiccup must not fail the review
            log.warning("could not save follow-ups of %s run %s", r.ticket, r.seq, exc_info=True)

    def _cached_labels(self) -> list[str]:
        assert self.record.issue is not None
        with Session(self.env.engine) as s:
            row = s.get(IssueRow, self.record.issue.number)
            return list(json.loads(row.labels_json)) if row is not None else []

    def _mirror_labels(self, change: LabelChange) -> None:
        """Keep the cached issue row in step with GitHub so the board does not wait for the next sync."""
        assert self.record.issue is not None
        with Session(self.env.engine) as s:
            row = s.get(IssueRow, self.record.issue.number)
            if row is None:
                return
            labels = [x for x in json.loads(row.labels_json) if x not in change.remove]
            labels += [a for a in change.add if a not in labels]
            row.labels_json = json.dumps(labels)
            s.add(row)
            s.commit()

    # ---- the walk --------------------------------------------------------------------------

    async def _walk(self) -> bool:
        """Run the graph until nothing is left. True = parked: no task, no frontier and a User review is waiting."""
        r, env = self.record, self.env
        while self._abort is None:
            await self._answer_autonomous_waits()
            if self._abort is not None:
                break
            if self._replan and not self._tasks:  # the inspector's re-plan: the step boundary (nothing in flight)
                self.replanned = True  # the run stopped at the replan boundary, not by a cancel or a failure
                self._abort_run(RunFailure("replan", "Sent back to the Planner by the umbrella inspector"))
                break
            if r.frontier and not env.is_paused() and not self._replan:
                await self._admit_all()
                await self._answer_autonomous_waits()
            if not self._tasks:
                if not r.frontier:
                    break
                await asyncio.sleep(env.pause_poll_s)  # parked by Pause
                continue
            done, _ = await asyncio.wait(
                self._tasks, timeout=env.pause_poll_s if r.frontier else None, return_when=asyncio.FIRST_COMPLETED
            )
            for t in done:
                self._tasks.discard(t)
                if not t.cancelled() and (exc := t.exception()) is not None:
                    failure = exc if isinstance(exc, RunFailure) else RunFailure("step_error", f"{type(exc).__name__}: {exc}")
                    self._abort_run(failure)
        await self._drain()
        if self._abort is not None:
            raise self._abort
        if not self._finished and self._waiting_steps():
            return True
        if r.kind == "review":
            self._finished = True  # reviewers without a join end the run when the last one is done
        if not self._finished:
            raise RunFailure("step_error", "The run ended without reaching the End node")
        return False

    async def _drain(self) -> None:
        for t in list(self._tasks):
            t.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    async def _admit_all(self) -> None:
        r = self.record
        change = ""
        if any(self._agent_node(a) is not None for a in r.frontier):
            change = await self._issue_gate()
        acts, r.frontier = list(r.frontier), []
        acts = await self._main_conflict_first(acts)
        if await self._held_for_text_changed(acts):  # another author's ticket changed after the OK: nothing starts
            self._save()
            return
        held = await self._held_for_criteria(acts, change)
        held += await self._held_for_overlap([a for a in acts if not any(a is h for h in held)])
        held += await self._held_for_screenshots([a for a in acts if not any(a is h for h in held)])
        held += await self._held_for_no_change([a for a in acts if not any(a is h for h in held)])
        held += await self._held_for_not_done([a for a in acts if not any(a is h for h in held)])
        if held:
            acts = [a for a in acts if not any(a is h for h in held)]
        reviewer_steps: list[tuple[int, str]] = []
        for act in acts:
            step = self._admit_join(act) if self._is_join(act) else self._begin_step(act)
            if step is not None:
                node = self._agent_node(act)
                if node is not None:
                    if self._role_of(node) == "reviewer" and self.graph is not None:
                        order = [n.id for n in self.graph.workflow.nodes]
                        reviewer_steps.append((order.index(node.id) if node.id in order else len(order), step.id))
                    carried = self._node_change.pop(node.id, "")
                    why = self._node_why.pop(node.id, None)
                    if self._inspector_notes:  # #828: read now; the file on disk is emptied with it
                        why = why or "inspector"
                        carried = "\n\n".join(x for x in (carried, self._node_change.pop(self.INSPECTOR_ANY, "")) if x)
                        self._inspector_notes = {}
                        inspector.clear_pending(self.paths, self.record)
                    if why and self._role_of(node) == "coder":
                        self._step_why[step.id] = why
                    if why and step.attempt > 1 and self._role_of(node) == "planner":  # #1206: why the Planner ran again
                        step.rerun = StepRerun(reason=why, via_edge=act.via_edge, note=carried[:RERUN_NOTE_CHARS])
                    if change or carried:
                        self._step_change[step.id] = "\n\n".join(x for x in (carried, change) if x)
                    if self._role_of(node) == "coder":
                        self._coder_issue = self._issue
                        self._coder_criteria = criteria_of(self._issue.body) if self._issue else None
                task = asyncio.create_task(self._run_step(step))
                self._tasks.add(task)
        if len(reviewer_steps) >= 2:  # one reviewer in a round starts as it always did
            gate = StaggerGate([sid for _, sid in sorted(reviewer_steps, key=lambda x: x[0])], self.env.stagger_timeout_s)
            for _, sid in reviewer_steps:
                self._gates[sid] = gate
        self._save()

    # ---- the base branch moved and conflicts (docs/workflows.md, "Main moved during the run") --------------------

    async def _main_conflict_first(self, acts: list[Activation]) -> list[Activation]:
        """What to start instead of `acts` when the base branch moved during the run and the branch conflicts with it. Asked
        when the Coder is done and when GitHub CI or the reviews are about to start, with nothing else running: found
        later, the reviews that read the old code are lost. Where both sides only added lines both stay and the checks run;
        the rest goes to the Coder. Once per base sha, `_MAIN_MERGES_MAX` times per run. A base branch that merges cleanly
        is brought in only when CI is about to start on a new head anyway (`_clean_merge_wanted`, #1314): the merge stage
        then finds the branch up to date. Once per base sha, `_CLEAN_MERGES_MAX` times per run. Never raises."""
        from .stack import carried_anywhere  # local: the stacker imports this module

        r, git = self.record, self.env.ports.git
        base = r.base_branch
        if (git is None or self.graph is None or not base or r.stack_on is not None or r.kind not in ("issue", "feedback")
                or self._tasks or not self.worktree.exists()):
            return acts
        conflicts_open = len(r.main_merges) < _MAIN_MERGES_MAX
        coder = max((s for s in r.steps if s.role == "coder" and s.node_type == "agent" and s.status == "succeeded"),
                    key=lambda s: s.index, default=None)
        if coder is None or coder.outcome != "done":
            return acts
        nodes = [self.graph.nodes.get(a.node_id) for a in acts]
        after_coder = bool(acts) and all(a.parents == [coder.id] for a in acts)
        if not after_coder and not any(
            (isinstance(n, CheckNode) and n.check_kind == "ci") or (isinstance(n, AgentNode) and self._role_of(n) == "reviewer")
            for n in nodes
        ):
            return acts
        if any(isinstance(n, AgentNode) and self._role_of(n) != "reviewer" for n in nodes):
            return acts  # a Coder or Planner round starts now: it is asked again after that
        ci_next = any(isinstance(n, CheckNode) and n.check_kind == "ci" for n in nodes)
        clean_ok = (after_coder or ci_next) and len(r.clean_merges) < _CLEAN_MERGES_MAX and await self._clean_merge_wanted()
        if not clean_ok and not conflicts_open:
            return acts
        clean_done: list[tuple[str, str]] | None = None
        try:
            async with self.env.git("looking for conflicts with the base"):
                await self._git(git.fetch, base)
                main_sha = await self._git(git.rev_parse, f"origin/{base}")
                if main_sha == r.base_sha or main_sha in r.main_merges or main_sha in r.clean_merges:
                    return acts  # it did not move, or this was asked
                is_clean = not await self._git(git.merge_conflicts, "HEAD", main_sha, self.worktree)
                if not (clean_ok if is_clean else conflicts_open):
                    return acts
                if is_clean and self._ci_pushed_head() == await self._git(git.rev_parse, "HEAD", self.worktree):
                    return acts  # CI passed on this head: a merge would force a new CI
                ahead = await self._git(git.commits_ahead, main_sha, "HEAD", self.worktree)
                if (await self._git(carried_anywhere, git, self.worktree, base, r, ahead))[0]:
                    return acts  # commits of a merged blocker: the CI step drops them, a merge would keep them
                behind = await self._git(git.behind_commits, main_sha, "HEAD", self.worktree)
                if is_clean:
                    r.clean_merges.append(main_sha)  # one try per base sha, whatever happens next
                    try:
                        conflicted = await self._git(git.merge_in, self.worktree, f"origin/{base}")
                        if conflicted:  # main moved between the check and the merge
                            raise RunFailure("git_error", f"the merge conflicted in {', '.join(conflicted[:3])}")
                    except RunFailure as exc:
                        await self._git(git.merge_abort, self.worktree)
                        self._event("warning", f"Could not bring in {base} before CI: {exc}")
                        return acts
                    clean_done = behind
                else:
                    r.main_merges.append(main_sha)  # one try per base sha, whatever happens next
                    left, kept = await self._merge_main(git, base)
        except RunFailure as exc:
            self._event("warning", f"Could not check the branch against {base}: {exc}")
            return acts
        r.base_sha = main_sha  # the diff of the run starts at the new base: main's changes are not this branch's
        self._diff_snap = None
        if clean_done is not None:
            nums = [f"#{m.group(1)}" for _, subj in reversed(clean_done) if (m := re.search(r"\(#(\d+)\)\s*$", subj))]
            what = f"{len(clean_done)} commit{'s' if len(clean_done) != 1 else ''}" + (f": {', '.join(nums)}" if nums else "")
            self._event("info", f"Brought in {base} ({what}) before CI")
            if after_coder:
                try:
                    problem = await self._ensure_setup()  # a lock file that came with main: no missing module in the checks
                except Exception as exc:  # noqa: BLE001 - the run goes on with what it has
                    problem = (str(exc), "")
                if problem is not None:
                    self._event("warning", f"Setup after bringing in {base} failed: {problem[0]}")
            return acts
        if not left:
            self._event("info", f"{base} moved and conflicted with this branch{_kept_text(kept)}; the checks run on the result")
            if after_coder:
                return acts
            edges = [e for e in self.graph.out[coder.node_id] if e.outcome == "done"]
            group = f"{coder.id}:done" if len(edges) > 1 else None
            return [Activation(node_id=e.target, via_edge=e.id, parents=[coder.id], group=group) for e in edges]
        self._conflict_files = left
        self._node_change[coder.node_id] = self._merge_main_task(base, behind, left, [], kept)
        self._node_why[coder.node_id] = f"`{base}` moved during the run and conflicts with this branch"
        self._event("info", f"{base} moved and conflicts with this branch in {', '.join(left[:5])}{_kept_text(kept)}: "
                            "the Coder resolves it before the reviews")
        return [Activation(node_id=coder.node_id, parents=list(acts[0].parents))]

    async def _clean_merge_wanted(self) -> bool:
        """#1314: would the merge stage bring main in itself (rule `require_up_to_date`, a CI step in the workflow)?"""
        from .. import merge_manager as mm  # late: the merge manager imports the runtime

        r = self.record
        if self.graph is None or not any(isinstance(n, CheckNode) and n.check_kind == "ci" for n in self.graph.nodes.values()):
            return False
        try:
            rules = await asyncio.to_thread(mm.get_rules, self.env.engine, r.workflow_id or "")
        except Exception as exc:  # noqa: BLE001 - without the rule, leave it to the merge stage
            log.warning("could not read the merge rules: %s", exc)
            return False
        return bool(rules.require_up_to_date)

    # ---- issue changes during the run (issue #205) -----------------------------------------

    def _is_code_entry(self, act: Activation) -> bool:
        """The planner's `done` edge starts an agent, or the Net first check that sits in front of the Coder (#693)."""
        node = self.graph.nodes.get(act.node_id) if self.graph is not None else None
        return isinstance(node, AgentNode) or (isinstance(node, CheckNode) and node.check_kind == "net_first")

    def _agent_node(self, act: Activation) -> AgentNode | None:
        node = self.graph.nodes.get(act.node_id) if self.graph is not None else None
        return node if isinstance(node, AgentNode) else None

    def _role_of(self, node: AgentNode) -> str:
        assert self.workflow is not None
        meta = load_agent_meta(self.env.project, node.agent) if node.agent else None
        return resolve_role(node, self.workflow, meta)

    async def _issue_gate(self) -> str:
        """Before agent steps start: read the issue (at most once per `issue_check_s`); if a person changed the body
        or commented, refresh the snapshot and return the markdown of what changed ("" = nothing). Never fails the run."""
        r, env, hub = self.record, self.env, self.env.ports.github
        if hub is None or r.issue is None or r.kind in ("explore", "review") or self._issue is None:
            return ""
        if self._autonomous:  # never ask: the run goes on with the text it started with (docs/autonomous-umbrella.md)
            return ""
        now = env.issue_clock()
        if self._issue_checked_at is not None and now - self._issue_checked_at < env.issue_check_s:
            return ""
        self._issue_checked_at = now
        try:
            detail = await asyncio.to_thread(hub.get_issue, r.issue.number)
            detail = ticket_ok.pinned(env.engine, detail)  # another author's text stays the one the owner said OK to
            text = project_redactor(env.project).text(detail.model_dump_json(indent=1))
            fresh = GhIssueDetail.model_validate_json(text)
        except (GitHubError, ValueError) as exc:
            log.info("could not check issue #%s for changes: %s", r.issue.number, exc)
            return ""
        change = diff_issue(self._issue, fresh)
        if change is None:
            return ""
        self._issue = fresh
        try:
            atomic_write(self.paths.issue_json(r.ticket), text)
        except OSError as exc:
            log.warning("could not save the changed issue: %s", exc)
        self._event("info", "The issue changed during the run: the next steps see the new text")
        return render_change_md(change)

    async def _held_for_text_changed(self, acts: list[Activation]) -> list[Activation]:
        """Another author's ticket (it has a stored OK) whose title or body differs from the text the owner confirmed: hold
        every activation and ask (docs/security.md). Read before any agent step; a text changed back, or only in spaces,
        asks nothing. A ticket of the owner has no stored OK, so it costs no GitHub read. A GitHub failure goes on with the
        stored text. Never fails the run."""
        r, env, hub = self.record, self.env, self.env.ports.github
        if (hub is None or r.issue is None or r.kind not in ("issue", "feedback") or not acts
                or not any(self._agent_node(a) is not None for a in acts)):
            return []
        stored = await asyncio.to_thread(ticket_ok.get, env.engine, r.issue.number)
        if stored is None:
            return []
        try:
            fresh = await asyncio.to_thread(hub.get_issue, r.issue.number)
        except (GitHubError, ValueError) as exc:
            log.info("could not check the text of issue #%s: %s", r.issue.number, exc)
            return []
        live = ticket_ok.text_sha(fresh.title, fresh.body)
        if live == stored.sha or live == stored.refused_sha:
            return []
        redact = project_redactor(env.project).text
        step = self._new_step(
            Activation(node_id=acts[0].node_id, parents=list(acts[0].parents)), ("review", "Ticket text changed", None, None)
        )
        review = StepReview(
            kind="text_changed", target=live, held=[a.model_copy() for a in acts],
            change_md=redact(text_changed_mod.change_md(stored.title, stored.body, fresh.title, fresh.body)),
        )
        self._event("info", f"The text of #{r.issue.number} changed after the OK: asking before the next step", step=step.id)
        await self._wait_for_answer(step, review, render_review_md(review, None))
        return list(acts)

    async def _answer_text_changed(self, step: StepRecord, review: StepReview) -> None:
        """new: the text as it is now becomes the confirmed one and the held steps go on, told what changed; old: they go
        on with the confirmed text, and this change is not asked about again; stop: the run ends."""
        r = self.record
        choice = text_changed_mod.choice_of(review.answers[0] if review.answers else "")
        if r.issue is None:
            r.frontier.extend(review.held)
            self._save()
            return
        number = r.issue.number
        if choice == "stop":
            step.status = "cancelled"  # a cancelled step is what a resume starts from (plan_resume); the held steps ask again
            self._save()
            raise RunFailure("cancelled", "Stopped by the person: the text of the ticket changed after the OK", step.id)
        if choice == "new":
            try:
                fresh = await asyncio.to_thread(self.env.ports.github.get_issue, number)
            except (GitHubError, ValueError) as exc:
                log.info("could not read #%s to take its new text: %s", number, exc)
                fresh = None
            if fresh is not None and ticket_ok.text_sha(fresh.title, fresh.body) == review.target:
                await asyncio.to_thread(ticket_ok.store, self.env.engine, fresh, "owner")
                text = project_redactor(self.env.project).text(fresh.model_dump_json(indent=1))
                self._issue = GhIssueDetail.model_validate_json(text)
                atomic_write(self.paths.issue_json(r.ticket), text)
                note = "The owner said OK to the new text of the ticket. What changed:\n\n" + review.change_md
                for act in review.held:
                    if (node := self._agent_node(act)) is not None:
                        self._node_change[node.id] = note
                self._event("info", "Going on with the new text of the ticket", step=step.id)
            else:  # it changed again while the question waited: ask again with what it is now
                self._event("info", "The text changed again while waiting: asking again", step=step.id)
        else:
            await asyncio.to_thread(ticket_ok.refuse, self.env.engine, number, review.target or "")
            self._event("info", "Going on with the text the owner confirmed", step=step.id)
        r.frontier.extend(review.held)
        self._save()

    async def _held_for_criteria(self, acts: list[Activation], change: str) -> list[Activation]:
        """The acceptance criteria changed after the Coder started: hold the reviewers and ask (User review)."""
        issue = self._issue
        if issue is None or self._coder_issue is None or self.workflow is None:
            return []
        now = criteria_of(issue.body)
        if now is None or now == self._coder_criteria:
            return []
        held = [a for a in acts if (n := self._agent_node(a)) is not None and self._role_of(n) == "reviewer"]
        if not held:
            return []
        diff = diff_issue(self._coder_issue, issue)
        md = render_change_md(diff) if diff is not None else change
        step = self._new_step(
            Activation(node_id=held[0].node_id, parents=list(held[0].parents)), ("review", "Ticket changed", None, None)
        )
        review = StepReview(kind="ticket_changed", held=[a.model_copy() for a in held], change_md=md)
        await self._wait_for_answer(step, review, render_review_md(review, None))
        return held

    async def _held_for_overlap(self, acts: list[Activation]) -> list[Activation]:
        """The planner found a ticket in flight that already does what this one would (`same_change`): hold the
        activations its `code` edge started and ask (User review) before the Coder runs. Each planner step asks once."""
        r = self.record
        by_id = {s.id: s for s in r.steps}
        groups: dict[str, list[Activation]] = {}
        for act in acts:
            parent = by_id.get(act.parents[0]) if len(act.parents) == 1 else None
            if parent is None or parent.role != "planner" or parent.outcome != "done" or not self._is_code_entry(act):
                continue
            groups.setdefault(parent.id, []).append(act)
        held: list[Activation] = []
        for parent_id, group in groups.items():
            plan = self._planner_output(by_id[parent_id])
            asked = [o for o in (plan.overlaps if plan else []) if o.kind == "same_change" and o.ticket not in r.overlap_answered]
            if not asked:
                continue
            step = self._new_step(
                Activation(node_id=group[0].node_id, parents=list(group[0].parents)), ("review", "Overlap", None, None)
            )
            review = StepReview(
                kind="overlap", overlaps=asked, source_step=parent_id, held=[a.model_copy() for a in group],
            )
            await self._wait_for_answer(step, review, render_review_md(review, None))
            held += group
        return held

    # ---- a design ticket whose screenshots cannot be taken (#1059) ---------------------------

    async def _held_for_screenshots(self, acts: list[Activation]) -> list[Activation]:
        """The run reaches an End that delivers, the ticket is a design ticket with `verify: screenshot` requirements
        that have no shot, and the tools to take them are missing (`no_runner`, `no_chromium`): hold the End and ask the
        person to install them (retry) or to accept without screenshots (logged)."""
        r = self.record
        if r.kind != "issue" or r.shots_waived is not None or self.graph is None or not self._design_ticket():
            return []
        held = [a for a in acts if isinstance(end := self.graph.nodes.get(a.node_id), EndNode) and end.deliver]
        if not held or self._issue is None:
            return []
        status = spec_shots.read_status(self.run_dir, spec_review.SHOTS_DIR)
        reason = str((status or {}).get("reason") or "")
        if not status or status.get("state") != "not_run" or reason not in spec_shots.ENVIRONMENT_REASONS:
            return []
        have = {i.lower() for s in spec_review.built_shots(self.run_dir) for i in s["requirements"]}
        missing = [
            q.id for q in spec_review.parse_requirements(self._issue.body)
            if q.verify == "screenshot" and q.id.lower() not in have
            and spec_review.stub_ref(self._latest_plan_md(), q.id) is None
        ]
        if not missing:
            return []
        step = self._new_step(
            Activation(node_id=held[0].node_id, parents=list(held[0].parents)), ("review", "Screenshots?", None, None)
        )
        review = StepReview(
            kind="screenshots", held=[a.model_copy() for a in held],
            reasons=[f"{spec_shots.reason_text(reason)}; no screenshot for: {', '.join(missing)}"],
        )
        self._event("info", f"Design screenshots missing for {', '.join(missing)}: {spec_shots.reason_text(reason)}", step=step.id)
        await self._wait_for_answer(step, review, render_review_md(review, None))
        return held

    def _answer_screenshots(self, step: StepRecord, review: StepReview) -> None:
        """accept: log who and why, the held End goes on; retry: the Run tests step runs again (the gate looks again)."""
        r = self.record
        answer = spec_shots.screenshots_choice(review.answers[0] if review.answers else "")
        if answer == "accept":
            who = f"@{review.answered_by}" if review.answered_by else "manager" if review.answer_source == "manager" else _MIFAL_AUTONOMOUS if review.answer_source == "autonomous" else "ui"
            why = review.note.strip()
            r.shots_waived = ShotsWaiver(by=who, why=why, at=now_iso())
            self._event("info", f"Accepted without screenshots by {who}: {why}", step=step.id)
            r.frontier.extend(review.held)
        else:
            tests = next(
                (s for s in sorted(r.steps, key=lambda s: s.index, reverse=True)
                 if s.node_type == "check" and s.check_kind == "test"), None)
            if tests is None:  # no Run tests step to run again: the End asks again at once
                r.frontier.extend(review.held)
            else:
                r.frontier.append(Activation(node_id=tests.node_id, parents=[step.id]))
        self._save()

    # ---- a Coder round that changed nothing (#1243) -----------------------------------------------

    def _round_join(self, coder: StepRecord) -> StepRecord | None:
        """The failed join whose findings this Coder round answered (directly, or through the Planner that fixed the plan)."""
        by_id = {s.id: s for s in self.record.steps}
        parent = by_id.get(coder.parents[0]) if len(coder.parents) == 1 else None
        if parent is not None and parent.role == "planner" and parent.node_type == "agent" and len(parent.parents) == 1:
            parent = by_id.get(parent.parents[0])
        if parent is None or parent.node_type != "join" or parent.outcome != "fail":
            return None
        return parent

    def _confirmed_groups(self, coder: StepRecord) -> list[finding_merge.MergedFinding]:
        """The blocking findings of the round's join that the Check step confirmed, that are about the code, and that
        no open stub of this run declared for their requirement."""
        join = self._round_join(coder)
        if join is None:
            return []
        declared = set(self._declared_stubs())
        out = []
        for g in self._join_groups(join):
            f = g.finding
            if f.severity != "blocking" or spec_review.is_plan_finding(f) or f.check is None or f.check.status != "confirmed":
                continue
            if any(spec_review._id_in(f.summary.lower(), rid) for rid in declared):  # the Coder declared a stub for it
                continue
            out.append(g)
        return out

    def _earlier_no_change_round(self, coder: StepRecord) -> StepRecord | None:
        """#1485: the latest earlier round of this Coder node that committed nothing, when no step has committed since:
        the code is still the one that round's findings were raised on."""
        earlier = [
            s for s in self.record.steps
            if s.index < coder.index and s.node_id == coder.node_id and s.role == "coder" and s.node_type == "agent"
            and s.status == "succeeded" and not s.commit
        ]
        if not earlier:
            return None
        prior = max(earlier, key=lambda s: s.index)
        if any(s.commit and prior.index < s.index < coder.index for s in self.record.steps):
            return None
        return prior

    def _repeated_groups(self, coder: StepRecord) -> list[finding_merge.MergedFinding]:
        """#1485: the findings of this round's join (blocking or should-fix, not about the plan) that an earlier join also
        had, when the Coder committed nothing in that round and nothing was committed by any step since: the same
        finding on an unchanged commit. Confirmed or not, a second answer of "nothing to change" goes to the owner."""
        join = self._round_join(coder)
        if join is None:
            return []
        prior = self._earlier_no_change_round(coder)
        if prior is None:
            return []
        before = self._round_join(prior)
        if before is None:
            return []
        old = [g.finding for g in self._join_groups(before) if finding_merge.is_active(g)]
        out = []
        for g in self._join_groups(join):
            f = g.finding
            if f.severity not in ("blocking", "should_fix") or spec_review.is_plan_finding(f) or not finding_merge.is_active(g):
                continue
            if any(finding_merge.same_problem(f, o) for o in old):
                out.append(g)
        return out

    def _only_picture_findings(self, groups: list[finding_merge.MergedFinding]) -> bool:
        """Every one of these findings comes from UI or UX reviewers only: they judge pictures, which may be the wrong ones."""
        by_id = {s.id: s for s in self.record.steps}
        return bool(groups) and all(
            g.members and all((src := by_id.get(sid)) is not None and phone_audit_mod.is_ui_reviewer(src.agent) for sid, _ in g.members)
            for g in groups
        )

    def _no_change_findings(self, coder: StepRecord) -> list[finding_merge.MergedFinding]:
        """What a Coder round without a commit is asked about (#1243, #1485). The same finding on an unchanged commit, raised
        again after the Coder's earlier "nothing to change", always asks, and so does any open finding on a second round
        without a commit, however it is worded. A first answer to findings that only picture reviewers raised asks
        nothing: the reviews run again with the answer in the brief and check it. Otherwise the blocking findings the
        Check step confirmed."""
        repeated = self._repeated_groups(coder)
        confirmed = self._confirmed_groups(coder)
        if repeated:
            return repeated + [g for g in confirmed if not any(g is r for r in repeated)]
        prior = self._earlier_no_change_round(coder)
        if prior is None or self._round_join(prior) is None:  # no earlier round, or it answered a failed check, not a review
            return [] if self._only_picture_findings(confirmed) else confirmed  # a first answer to pictures: re-review
        if confirmed:
            return confirmed  # the second round on the same commit: ask, whatever the words of the finding
        join = self._round_join(coder)
        declared = set(self._declared_stubs())
        return [
            g for g in (self._join_groups(join) if join is not None else [])
            if g.finding.severity in ("blocking", "should_fix") and not spec_review.is_plan_finding(g.finding)
            and finding_merge.is_active(g) and not any(spec_review._id_in(g.finding.summary.lower(), rid) for rid in declared)
        ]

    async def _held_for_no_change(self, acts: list[Activation]) -> list[Activation]:
        """A Coder round that changed nothing after findings it is asked about (`_no_change_findings`: blocking ones the
        Check step confirmed, or findings raised again on the same code), and declared no stub for them: the code is the same, so the reviews would say the same. Hold what follows the Coder and ask (User review).
        Unconfirmed or unclear findings, a commit, or a round whose only change is a stub: the reviews run as usual."""
        r = self.record
        if r.kind not in ("issue", "feedback") or self.graph is None or not acts:
            return []
        by_id = {s.id: s for s in r.steps}
        coder = next((c for a in acts if len(a.parents) == 1 and (c := by_id.get(a.parents[0])) is not None
                      and c.role == "coder" and c.node_type == "agent"), None)
        if coder is None or coder.status != "succeeded" or coder.commit:
            return []
        if any(s.review is not None and s.review.kind == "no_change" and s.review.source_step == coder.id for s in r.steps):
            return []  # asked about this round already: the answer decides, it is not asked again
        held = [a for a in acts if a.parents == [coder.id]]
        groups = self._no_change_findings(coder)
        if not groups:
            return []
        reasons = [
            f"{g.finding.summary.strip()}" + (f" ({g.finding.file}{f':{g.finding.line}' if g.finding.line else ''})" if g.finding.file else "")
            for g in groups
        ]
        said = coder.summary or ""
        if coder.handoff is not None:
            said = " ".join(x for x in [said, *coder.handoff.deviations, *coder.handoff.unsure] if x)
        redact = project_redactor(self.env.project).text
        step = self._new_step(
            Activation(node_id=held[0].node_id, parents=list(held[0].parents)), ("review", "Nothing changed?", None, None)
        )
        review = StepReview(
            kind="no_change", reasons=[redact(x) for x in reasons], coder_says=redact(said)[:1000], source_step=coder.id,
            held=[a.model_copy() for a in held],
        )
        self._event("info", f"{coder.node_name} changed nothing for {len(reasons)} finding(s) (confirmed, or raised again on the same code): asking", step=step.id)
        await self._wait_for_answer(step, review, render_review_md(review, None))
        return held

    async def _answer_no_change(self, step: StepRecord, review: StepReview) -> None:
        """accept: the findings no longer block (logged with the name and the reason), the held steps go on; again: one
        more Coder round with the note; ticket_changed: the held steps go on and read the new ticket; stop: the run fails."""
        r = self.record
        answer = no_change_mod.no_change_choice(review.answers[0] if review.answers else "")
        note = review.note.strip()
        coder = next((s for s in r.steps if s.id == review.source_step), None)
        groups = self._no_change_findings(coder) if coder is not None else []
        if answer == "stop":
            # `retries_exhausted`: the run ends failed with its findings left, which is what "Send back" reads
            raise RunFailure(
                "retries_exhausted",
                "Stopped by the person: the Coder changed nothing for the findings" + (f" ({note})" if note else ""), step.id,
            )
        if answer == "accept" and not note and review.answer_source != "github":
            answer = "again"  # a reason is required; the engine refuses the answer, this is the safety net
        if answer == "accept":
            who = f"@{review.answered_by}" if review.answered_by else "manager" if review.answer_source == "manager" else _MIFAL_AUTONOMOUS if review.answer_source == "autonomous" else "ui"
            for g in groups:
                item, kind, _ = finding_merge.item_of(g.finding.summary)
                r.accepted_findings.append(AcceptedFinding(
                    by=who, why=note, at=now_iso(), file=g.finding.file, line=g.finding.line, summary=g.finding.summary,
                    item=item, kind=kind,
                ))
            self._event("info", f"Accepted {len(groups)} finding(s) by {who}: {note}", step=step.id)
            r.frontier.extend(review.held)
        elif answer == "ticket_changed":
            self._issue_checked_at = None  # read the ticket now
            change = await self._issue_gate()
            if self._issue is not None:
                self._coder_issue, self._coder_criteria = self._issue, criteria_of(self._issue.body)
            for act in review.held:
                if change and (node := self._agent_node(act)) is not None:
                    self._node_change[node.id] = change
            r.frontier.extend(review.held)
        else:  # again
            join = self._round_join(coder) if coder is not None else None
            if coder is None or join is None:
                r.frontier.extend(review.held)
            else:
                lines = "\n".join(f"- {x}" for x in review.reasons)
                self._node_change[coder.node_id] = (
                    "Your last round changed nothing for these findings (confirmed, or raised again on the same code). A person "
                    "asks you to try again" + (f" and says:\n\n{note}\n\n" if note else ":\n\n")
                    + "The findings:\n" + lines
                )
                r.frontier.append(Activation(node_id=coder.node_id, parents=[join.id]))
        self._save()

    # ---- a run that fixed nothing (issue #710) -----------------------------------------------

    async def _held_for_not_done(self, acts: list[Activation]) -> list[Activation]:
        """The run reaches an End that delivers, but it looks like nothing was done (`runtime/not_done.py`): hold the
        End and ask (User review). The PR says `Refs #N` while it waits, so nothing closes the issue by accident."""
        r = self.record
        if r.kind != "issue" or r.not_done == "waived" or self.graph is None or r.issue is None:
            return []
        held = [
            a for a in acts
            if isinstance(end := self.graph.nodes.get(a.node_id), EndNode) and end.deliver
        ]
        coders = [s for s in r.steps if s.role == "coder" and s.node_type == "agent" and s.status == "succeeded"]
        if not held or not coders:
            return []
        coder = max(coders, key=lambda s: s.index)
        pr = await self._open_pr()
        reasons = await self._not_done_reasons(coder, pr)
        if not reasons:
            return []
        step = self._new_step(
            Activation(node_id=held[0].node_id, parents=list(held[0].parents)), ("review", "Not done?", None, None)
        )
        review = StepReview(
            kind="not_done", reasons=reasons, nothing_fixed=nothing_fixed(reasons), source_step=coder.id,
            held=[a.model_copy() for a in held],
        )
        r.not_done = "hold"
        self._event("info", f"{NOTHING_FIXED if review.nothing_fixed else MAYBE_MISSING}: " + "; ".join(reasons), step=step.id)
        await self._not_done_link(closes=False, pr=pr)
        await self._wait_for_answer(step, review, render_review_md(review, None))
        return held

    async def _not_done_reasons(self, coder: StepRecord, pr: Any) -> list[str]:
        r, env = self.record, self.env
        assert r.issue is not None
        issue = self._issue
        try:
            output = (self.paths.step_dir(r.ticket, r.seq, coder.id) / (coder.files.output or OUTPUT_MD)).read_text(
                encoding="utf-8", errors="replace")
        except OSError:
            output = ""
        files: list[str] | None = None
        title = issue.title if issue is not None else r.issue.title
        labels = issue.labels if issue is not None else []
        plan_md = self._latest_plan_md()
        if env.ports.git is not None and r.base_sha and needs_diff(title, labels, plan_md):
            try:
                files = list(await asyncio.to_thread(env.ports.git.worktree_changes, self.worktree, r.base_sha))
            except Exception as exc:  # noqa: BLE001 - an unknown diff skips the rules that read it
                log.info("changed files of %s unavailable for the not-done gate: %s", r.ticket, exc)
        redact = project_redactor(env.project).text  # the reasons go to GitHub and to the manager
        return [redact(x) for x in detect_not_done(
            title=title, labels=labels, plan_md=plan_md, coder_output=output, handoff=coder.handoff,
            pr_body=pr.body if pr is not None else "", files=files,
            issue_body=issue.body if issue is not None else "", accepted=r.accepted_findings,
        )]

    async def _open_pr(self) -> Any:
        """The run's open PR (the draft the `ci` step opened, say); None when there is none or GitHub cannot say."""
        r, hub = self.record, self.env.ports.github
        if hub is None or r.issue is None:
            return None
        try:
            pr = await asyncio.to_thread(
                hub.find_pr, r.branch or integration.final_branch(self.env.engine, r.issue.number) or issue_branch(r.issue.number))
        except GitHubError as exc:
            log.info("could not look for the PR of #%s: %s", r.issue.number, exc)
            return None
        return pr if pr is not None and pr.state == "open" else None

    async def _not_done_link(self, closes: bool, pr: Any = None) -> None:
        """Set the PR's link line to `Closes #N` / `Refs #N`. Never fails the run."""
        r, hub = self.record, self.env.ports.github
        pr = pr or await self._open_pr()
        if pr is None or hub is None or r.issue is None:
            return
        body = set_issue_link(pr.body, r.issue.number, closes)
        if body == pr.body:
            return
        try:
            await asyncio.to_thread(hub.update_pr_body, pr.number, body)
        except GitHubError as exc:
            self._event("error", f"Could not set the link in the body of PR #{pr.number}: {exc}")

    async def _answer_not_done(self, step: StepRecord, review: StepReview) -> None:
        """merge: the held End goes on (the gate does not ask again); coder / planner: that node runs again with the
        person's note, and the gate looks again at the new round. wontfix / backlog end the run in the engine."""
        r = self.record
        answer = not_done_choice(review.answers[0] if review.answers else "")
        if answer in ("wontfix", "backlog"):
            raise RunFailure("cancelled", f"The person chose {answer}")
        r.not_done = "waived" if answer == "merge" else ""
        await self._not_done_link(closes=True)
        role = "planner" if answer == "planner" else "coder"
        target = None if answer == "merge" else next(
            (s for s in sorted(r.steps, key=lambda s: s.index, reverse=True) if s.role == role and s.node_type == "agent"),
            None,
        )
        if target is None:  # merge, or the workflow has no such node: the End goes on
            r.not_done = "waived"
            r.frontier.extend(review.held)
        else:
            note = review.note.strip()
            if not note:  # no note is not empty: the parked items are the note (#740)
                note = "Finish these, or explain why each can't be done:\n" + "\n".join(f"- {x}" for x in review.reasons)
            if role == "planner":
                note += "\n\nThe work already exists on the branch. Do not plan from scratch: plan only what is missing."
            self._node_why[target.node_id] = "sent_back"
            self._node_change[target.node_id] = (
                "A person sent this run back instead of delivering it with this note:\n\n" + note
                + "\n\nThe run looked unfinished because: " + "; ".join(review.reasons)
            )
            r.frontier.append(Activation(node_id=target.node_id, parents=[step.id]))
        self._save()

    def _answer_overlap(self, step: StepRecord, review: StepReview) -> None:
        """drop: the planner starts again and narrows the plan; wait: add `Blocked by` and end the run so the ticket
        goes back to Ready (the scheduler holds it while the blocker is open); go: the held activations go on."""
        r = self.record
        answer = overlap_choice(review.answers[0] if review.answers else "", review.note)
        tickets = [o.ticket for o in review.overlaps]
        if answer == "wait":
            hub = self.env.ports.github
            waits = list(tickets)
            if hub is not None and r.issue is not None:
                for n in tickets:
                    try:  # a ticket that already waits for this one would make the two wait for each other
                        if any(b.number == r.issue.number for b in hub.list_blocked_by(n)):
                            self._event("warning", f"#{n} already waits for #{r.issue.number}: not waiting for it")
                            waits.remove(n)
                            continue
                    except GitHubError as exc:
                        log.info("could not read what blocks #%s: %s", n, exc)
                    try:
                        hub.add_blocked_by(r.issue.number, n)
                    except GitHubError as exc:
                        self._event("error", f"Could not mark #{r.issue.number} as blocked by #{n}: {exc}")
            if waits:
                self._blocked_wait = waits[0]
                self._event("info", "Waiting for " + ", ".join(f"#{n}" for n in waits) + ": the ticket goes back to Ready")
                raise RunFailure("cancelled", "Waiting for " + ", ".join(f"#{n}" for n in waits))
            answer = "go"  # every one of them waits for this ticket: going on is the only way out
        r.overlap_answered = sorted({*r.overlap_answered, *tickets})
        if answer == "drop":
            planner = next((s for s in r.steps if s.id == review.source_step), None)
            if planner is not None:
                what = "; ".join(f"#{o.ticket} ({o.note.strip() or 'the same change'})" for o in review.overlaps)
                self._node_why[planner.node_id] = "overlap_drop"
                self._node_change[planner.node_id] = (
                    f"The person chose to **drop** what {what} already does from this ticket. Narrow the plan to "
                    "what is left, and do not do that part again."
                )
                r.frontier.append(Activation(node_id=planner.node_id, parents=[step.id]))
                self._save()
                return
        r.frontier.extend(review.held)  # go (or a planner step that is gone)
        self._save()

    def _answer_ticket_changed(self, step: StepRecord, review: StepReview) -> None:
        """re-plan: the planner runs again with the change; continue: the held reviewers go on and see the change;
        ignore: they go on without it. Either way the criteria now in the issue are the ones judged against."""
        answer = (review.answers[0] if review.answers else "").strip().lower()
        r = self.record
        if answer == "replan":
            planner = next((s for s in sorted(r.steps, key=lambda s: s.index) if s.role == "planner"), None)
            if planner is not None:
                self._node_why[planner.node_id] = "ticket_changed"
                self._node_change[planner.node_id] = review.change_md
                r.frontier.append(Activation(node_id=planner.node_id, parents=[step.id]))
                self._save()
                return
        if self._issue is not None:
            self._coder_issue, self._coder_criteria = self._issue, criteria_of(self._issue.body)
        for act in review.held:
            if answer != "ignore" and (node := self._agent_node(act)) is not None and review.change_md:
                self._node_change[node.id] = review.change_md
            r.frontier.append(act)
        self._save()

    def _is_join(self, act: Activation) -> bool:
        return self.graph is not None and isinstance(self.graph.nodes.get(act.node_id), JoinNode)

    def _admit_join(self, act: Activation) -> StepRecord | None:
        """Record an arrival; returns the join step once one branch per incoming edge has arrived."""
        assert self.graph is not None
        state = self.record.joins.setdefault(act.node_id, JoinState())
        by_id = {s.id: s for s in self.record.steps}
        state.arrived += [p for p in act.parents if p not in state.arrived]
        # a branch that arrived in an earlier round and again now counts once, with its newest step (#393: the `ci`
        # step can fail while the reviewers are done, and the next round brings both again)
        newest = {by_id[p].node_id if p in by_id else p: p for p in state.arrived}
        state.arrived = list(newest.values())
        incoming = self.graph.into[act.node_id]
        if self.record.kind == "review":  # only the reviewers run: other inputs of the join never arrive
            reviewers = {n.id for n in reviewer_nodes(self.graph.workflow, self.env.project)}
            incoming = [e for e in incoming if e.source in reviewers]
        # one arrival per incoming *branch* (source node): a check may reach the join on both pass and fail edges
        covered = {
            e.source for e in incoming
            for sid in state.arrived if sid in by_id and by_id[sid].node_id == e.source and by_id[sid].outcome == e.outcome
        }
        if len(covered) < len({e.source for e in incoming}):
            return None
        step = self._begin_step(Activation(node_id=act.node_id, via_edge=act.via_edge, parents=list(state.arrived)))
        state.arrived = []
        return step

    def _begin_step(self, act: Activation) -> StepRecord:
        desc = self._describe(act.node_id)
        if act.rerun == "flake":
            desc = (desc[0], f"{desc[1]}{RERUN_SUFFIX}", *desc[2:])
        return self._new_step(act, desc)

    def _new_step(self, act: Activation, desc: tuple[Any, str, str | None, int | None]) -> StepRecord:
        """Record a started step; `desc` = (node type, name, agent file, check id). Synthetic steps (repair,
        environment review) use node ids that may not be in the graph."""
        r = self.record
        node_type, name, agent, check_id = desc
        index = max((s.index for s in r.steps), default=0) + 1
        via = self.graph.edges.get(act.via_edge or "") if self.graph else None
        step = StepRecord(
            id=step_id(index, name), index=index, node_id=act.node_id, node_type=node_type, node_name=name,
            agent=agent, check_id=check_id, status="running", via_edge=act.via_edge, parents=list(act.parents),
            group=act.group, started_at=now_iso(),
            attempt=1 + sum(
                1 for s in r.steps if s.node_id == act.node_id and s.node_type == node_type and s.status != "interrupted"
            ),
            max_attempts=1 + via.max_retries if via is not None and via.max_retries is not None else None,
        )
        r.steps.append(step)
        self._t0[step.id] = time.monotonic()
        self.paths.step_dir(r.ticket, r.seq, step.id).mkdir(parents=True, exist_ok=True)
        self._event("step.started", f"Started {step.id}", step=step.id)
        self._save(step)
        return step

    def _describe(self, node_id: str) -> tuple[Any, str, str | None, int | None]:
        if self.record.kind == "explore":
            if node_id == EXPLORE_NODE:
                return "agent", "Explore", explorer.EXPLORER_AGENT, None
            return "check", "Verify" if node_id == VERIFY_NODE else "Materialize", None, None
        assert self.graph is not None
        node = self.graph.nodes[node_id]
        return (
            node.type, node.name, node.agent if isinstance(node, (AgentNode, ResearchNode)) else None,
            node.check_id if isinstance(node, CheckNode) and not node.check_kind else None,
        )

    def _finish_step(self, step: StepRecord, status: StepStatus, error: RunError | None = None) -> None:
        step.status = status
        step.error = error or step.error
        step.finished_at = now_iso()
        step.duration_ms = int((time.monotonic() - self._t0.get(step.id, time.monotonic())) * 1000)
        trace_ref = last_trace_ref(self.paths.step_dir(self.record.ticket, self.record.seq, step.id) / TRACE_JSONL)
        self._event(
            "step.finished", f"Finished {step.id}: {step.summary or status}", step=step.id, status=status,
            refs=[trace_ref] if trace_ref else None,
        )
        self._save(step)
        if step.role == "reviewer" and status == "succeeded":
            self._record_findings()
            v = self._load_verdict(step)
            if v is not None and v.verdict != "approve" and any(f.severity != "nice_to_have" for f in v.findings) and any(
                s.role == "coder" and s.status == "running" for s in self.record.steps
            ):
                self._event(
                    "info", "Review findings arrived during the Coder round; they go to the next round", step=step.id,
                )

    def _record_findings(self) -> None:
        """Write the finding rows and their outcomes (finding_outcomes). Never fails the run."""
        r = self.record
        try:
            finding_outcomes.record_run(self.env.engine, self.paths, r)
        except Exception:  # noqa: BLE001 - bookkeeping; a DB hiccup must not fail the run
            log.warning("could not record the findings of %s run %s", r.ticket, r.seq, exc_info=True)

    async def _run_step(self, step: StepRecord) -> None:
        try:
            outcome = await self._execute(step)
            if step.status == "waiting":  # a User review: the run parks (or other branches go on), no traversal
                return
            step.outcome = outcome
            status: StepStatus = "skipped" if step.id in self._skipped else "failed" if outcome == "fail" else "succeeded"
            self._finish_step(step, status)
            self._check_cost(step)
            if step.id in self._flaky_reruns:  # queued its rerun in `_analyse_failure`: the fail edge is not followed
                self._flaky_reruns.discard(step.id)
                return
            problem = self._env_flags.pop(step.id, None) or self._no_progress(step)
            if problem is not None:  # an environment problem replaces the normal traversal (§6)
                target, failed, reason, tail = problem
                await self._environment_problem(target, reason, failed=failed, tail=tail)
                return
            await self._traverse(step, outcome)
        except asyncio.CancelledError:
            if self._abort is not None and step.status == "running":
                self._finish_step(step, "cancelled")
            raise
        except RunFailure as f:
            f.step = f.step or step.id
            if f.reason == "web_parked" and step.status == "running":  # #713: not failed: the run waits for the owner
                self._finish_step(step, "interrupted")
                await self._web_park(step)
                return
            if f.reason == "time_parked" and step.status == "running":  # #1405: not failed: the run waits for a person
                self._finish_step(step, "interrupted", RunError(reason="limit:agent_timeout", message=f.message, step=step.id))
                await self._time_park(step)
                return
            if f.reason == "time_update" and step.status == "running":  # #1405: a mifal update goes first
                self._finish_step(step, "interrupted")
                self._time_update_pause(step)
                return
            if step.status == "running":
                if f.reason == "usage_limit":  # paused, not failed: the step starts again when the limit is over
                    self._finish_step(step, "cancelled")
                else:
                    self._finish_step(step, "failed", RunError(reason=f.reason, message=f.message, step=step.id))
            raise
        except Exception as exc:
            log.exception("step %s of run %s/%s crashed", step.id, self.record.ticket, self.record.seq)
            failure = RunFailure("step_error", f"{type(exc).__name__}: {exc}", step.id)
            self._finish_step(step, "failed", RunError(reason=failure.reason, message=failure.message, step=step.id))
            raise failure from exc

    def _check_cost(self, step: StepRecord) -> None:
        r = self.record
        if r.cost_usd > r.limits.run_max_cost_usd:
            msg = f"Run cost ${r.cost_usd:.2f} exceeded the limit of ${r.limits.run_max_cost_usd:.2f}"
            self._event("limit.hit", msg, limit="run_cost")
            raise RunFailure("limit:run_cost", msg, step.id)

    async def _execute(self, step: StepRecord) -> Outcome:
        """Run one step and note how many `git` processes started meanwhile (approximate when steps overlap)."""
        git = self.env.ports.git
        counter = getattr(git, "count", None)
        before = counter if isinstance(counter, int) else None
        ports = await self._lease_ports(step)  # #1348: before the step counts as running, so a cancel here leaves nothing
        if self._steps_running == 0 and self._diff_snap is not None:  # a person may have committed since: HEAD is
            self._diff_snap.checked = False                           # compared again by the first reader
        self._steps_running += 1
        token = _STEP_PORTS.set(ports)
        wall_token = None
        step_wall = None
        try:
            step_wall = await self._enter_wall(step, ports)  # #1472: raises when the wall is `on` and cannot start
            wall_token = wall.use(step_wall)
            return await self._execute_node(step)
        finally:
            try:
                if wall_token is not None:
                    wall.reset(wall_token)
                await self._leave_wall(step, step_wall)  # a cancel in its grace wait must not skip the cleanup below
            finally:
                _STEP_PORTS.reset(token)
                self._steps_running -= 1
                try:
                    await self._reap(step)
                finally:  # after the reap: nothing of the step still listens on the block; also when cancelled
                    await port_blocks.arelease(ports)
                after = getattr(git, "count", None)
                if before is not None and isinstance(after, int):
                    step.git_calls = after - before

    async def _enter_wall(self, step: StepRecord, ports: port_blocks.Lease) -> wall.Wall | None:
        """#1472: the wall around the programs of this step (docs/security.md). `on` and it cannot start: the step fails
        with the reason; it never runs without the wall in silence. `report` that cannot count here runs without it."""
        if step.node_type in _NO_PORTS_NODES:
            return None
        mode = self.env.settings.agent_wall
        reopen = [ports.env["MIFAL_TEST_TMP"]] if ports.env.get("MIFAL_TEST_TMP") else []
        try:
            w = await wall_scope.enter(
                mode, self.env.project.home, f"{self.record.ticket}-{self.record.seq}-{step.id}", reopen=reopen,
                fake=bool(self.env.ports.fake), warn=lambda text: self._event("warning", text, step=step.id))
        except wall_scope.WallRefused as exc:
            self._event("error", str(exc), step=step.id)
            raise RunFailure("wall_unavailable", str(exc), step.id) from exc
        if w is not None:
            step.wall_mode = mode
        return w

    async def _leave_wall(self, step: StepRecord, w: wall.Wall | None) -> None:
        """Count the tries of the step (the denial log is read a moment after the program ran) and forget its tag."""
        if w is not None:
            step.wall_blocked = await wall_scope.leave(w)

    async def _lease_ports(self, step: StepRecord) -> port_blocks.Lease:
        """#1348: the step's own block of 10 ports and temp folder (`MIFAL_PORT_BASE`, `MIFAL_TEST_TMP`). None free: the step
        starts without them and an event says so. Never raises."""
        if step.node_type in _NO_PORTS_NODES:
            return port_blocks.Lease()
        label = f"{self.record.ticket}/{self.record.seq} {step.node_name}"
        try:
            held = await port_blocks.alease(self.env.project.home, label)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - a port block is a help; the step runs without it
            log.exception("could not lease a port block for %s", label)
            return port_blocks.Lease()
        if not held.held and self.env.project.home is not None:
            self._event(
                "warning", f"No free port block: {step.node_name} starts without MIFAL_PORT_BASE and MIFAL_TEST_TMP",
                step=step.id,
            )
        return held

    @staticmethod
    def _step_ports_env() -> dict[str, str]:
        held = _STEP_PORTS.get()
        return dict(held.env) if held is not None else {}

    async def _reap(self, step: StepRecord | None = None) -> None:
        """Stop what an agent left running (#487): the step's marked processes, or the whole run's. Runs in a thread, shielded,
        so a cancelled step still stops them; says what it stopped in a `warning` event. Never raises."""
        if step is not None and step.node_type == "join":
            return  # nothing ran there
        run = f"{self.record.ticket}/{self.record.seq}"
        role = (step.node_name if step is not None else "") or "agent"

        def work() -> None:
            stopped = leftovers.reap(run, step.id if step is not None else None, self.env.project.root, leftovers.STEP_GRACE_S)
            if stopped:
                self._event(
                    "warning", leftovers.describe(stopped, role), step=step.id if step is not None else None,
                    pids=[p.pid for p in stopped], commands=[leftovers.short(p.command) for p in stopped],
                )
                # #1482: the mifal-* temp folders their command lines name go too (a folder no program names waits for
                # the 3-day sweep)
                keep = temp_folders.keep_list(self.env.project.root, self.env.project.home)
                if keep is not None:
                    temp_folders.remove_named([p.command for p in stopped], keep=keep)

        try:
            await asyncio.shield(asyncio.to_thread(work))
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - cleanup never fails a step
            log.exception("could not stop the processes left by %s", step.id if step is not None else run)

    async def _execute_node(self, step: StepRecord) -> Outcome:
        if self.record.kind == "explore":
            return await self._run_explore_step(step)
        assert self.graph is not None
        node = self.graph.nodes[step.node_id]
        if isinstance(node, AgentNode):
            return await self._run_agent(step, node)
        if isinstance(node, ResearchNode):
            return await self._run_research(step, node)
        if isinstance(node, ReviewNode):
            return await self._run_review(step, node)
        if isinstance(node, StudioNode):
            return await self._run_studio(step, node)
        if isinstance(node, NetNode):
            return await self._run_net(step, node)
        if isinstance(node, CheckNode):
            return await self._run_check(step)
        if isinstance(node, JoinNode):
            return await self._run_join(step)
        if node.type == "end":
            await self._run_end(step)
            return "done"
        return "done"  # start

    # ---- edge traversal --------------------------------------------------------------------

    async def _traverse(self, step: StepRecord, outcome: Outcome) -> None:
        r = self.record
        if r.kind == "explore":
            if (nxt := _EXPLORE_NEXT.get(step.node_id)) is not None:
                r.frontier.append(Activation(node_id=nxt, parents=[step.id]))
                self._save()
            else:
                self._finished = True
            return
        assert self.graph is not None
        if self._finished:
            return
        if r.kind == "review" and isinstance(self.graph.nodes.get(step.node_id), JoinNode):
            self._finished = True  # the join's verdict ends a rerun: no coder, no End step
            return
        if outcome == "done" and step.role == "planner" and step.node_type == "agent" and self._ask_for_plan_gaps(step):
            return
        edges = [e for e in self.graph.out[step.node_id] if e.outcome == outcome]
        if r.kind == "review":  # reviewers reach their join; nothing else is followed
            edges = [e for e in edges if isinstance(self.graph.nodes.get(e.target), JoinNode)]
            if not edges:
                return
        if not edges:
            raise RunFailure("step_error", f"No edge leaves '{step.node_name}' for outcome '{outcome}'", step.id)
        if outcome == "pass" and step.node_type == "join" and self._wait_for_ci_after_early(step):
            return
        if self._soft_fix_applies(step, outcome):
            if r.soft_fix.get(step.node_id, 0) >= 1:  # the one fix round is used up: deliver
                return await self._traverse_pass_after_retries(step)
            r.soft_fix[step.node_id] = 1  # take the one fix round on the normal fail edge
        uncounted = outcome == "fail" and self._uncounted_fail == step.id
        self._uncounted_fail = None
        for e in edges:
            if e.max_retries is None or uncounted:
                continue
            taken = r.retries.get(e.id, 0) + 1
            r.retries[e.id] = taken
            if taken > e.max_retries:
                if self._deliver_with_open_items(step, outcome):
                    return await self._traverse_pass_after_retries(step)
                what = "failed" if outcome == "fail" else outcome
                raise RunFailure(
                    "retries_exhausted",
                    f"{step.node_name} {what} {taken} times; limit is {e.max_retries} retries", step.id,
                )
        if outcome == "fail" and step.node_type == "join" and r.kind != "review":
            plan_findings, _code = spec_review.split_findings(self._join_findings(step))
            planner_node = self._planner_node_id() if plan_findings else None
            if planner_node is not None:  # #1059, #1243: the Planner fixes the plan first; the Coder then gets the rest
                self._node_why[planner_node] = "review_findings"
                self._node_change[planner_node] = (
                    "The Spec review found gaps in the plan: a screenshot requirement it names no Playwright spec for, "
                    "a design ticket's plan with no `## Layout` section, or a `## Layout` that differs from the design's shots. Fix each (plan a screenshot spec; write the "
                    "layout from the shots):\n" + "\n".join(f"- {f.summary}" for f in plan_findings))
                r.frontier.append(Activation(node_id=planner_node, parents=[step.id]))
                self._save()
                return
        group = f"{step.id}:{outcome}" if len(edges) > 1 else None
        for e in edges:
            r.frontier.append(Activation(node_id=e.target, via_edge=e.id, parents=[step.id], group=group))
        self._save()
        for e in edges:
            if e.label:
                await self._apply_labels(lambda held, label=e.label: on_edge(held, label))  # type: ignore[misc]

    def _planner_node_id(self) -> str | None:
        """#1243: the node that fixes a plan: this run's latest Planner step, else (a send-back run has none) the
        workflow's own Planner node."""
        own = next((s for s in sorted(self.record.steps, key=lambda s: s.index, reverse=True)
                    if s.role == "planner" and s.node_type == "agent"), None)
        if own is not None:
            return own.node_id
        if self.graph is None:
            return None
        return next((n.id for n in self.graph.workflow.nodes if isinstance(n, AgentNode) and self._role_of(n) == "planner"), None)

    def _declared_stubs(self) -> dict[str, int]:
        """#1243: requirement id (lower case) -> the open ticket a stub the Coder declared for it waits on. A stub that
        waits on the ticket's own umbrella does not count."""
        r = self.record
        umbrella = integration.parent_of(self.env.engine, int(r.ticket)) if r.ticket.isdigit() else None
        return stubs_mod.open_requirements(self.env.engine, r.ticket, r.seq, umbrella)

    def _without_plan_findings(self, reason: str | None, findings: list[Finding]) -> tuple[str | None, list[Finding]]:
        """#1243: the Coder is never given a plan finding as something to fix: only the Planner can."""
        plan, rest = spec_review.split_findings(findings)
        if not plan:
            return reason, findings
        if reason and reason.startswith("Reviewers requested changes"):
            blocking = sum(1 for f in rest if f.severity == "blocking")
            reason = f"Reviewers requested changes ({blocking} blocking, {len(rest) - blocking} should fix)"
        return reason, rest

    def _plan_gap_lines(self, plan_md: str) -> list[str]:
        """#1243: what a design ticket's plan lacks before any code is written (the Layout, a screenshot spec)."""
        from .design_state import DESIGN_MARKER_RE

        body = self._issue.body if self._issue is not None else ""
        lines: list[str] = []
        if layout_spec.has_layout_gap(plan_md, body):
            lines.append("The plan has no `## Layout` section for this design ticket: write it from the design's shots.")
        if DESIGN_MARKER_RE.search(body or "") is not None:
            lines += [
                f"The plan names no screenshot spec for {q.id} ({q.text[:80]}), a `verify: screenshot` requirement: plan one."
                for q in spec_review.plan_gaps(plan_md, spec_review.parse_requirements(body))
            ]
        return lines

    def _ask_for_plan_gaps(self, step: StepRecord) -> bool:
        """#1243: the Planner's plan of a design ticket has a gap (no `## Layout`, or no screenshot spec for a
        `verify: screenshot` requirement): ask the Planner once more, naming it, before any code is written. Once per
        run: when the gap is still there the run goes on with the warning and the `## Plan gaps` section."""
        r = self.record
        if r.kind not in ("issue", "feedback"):
            return False
        plan = self._planner_output(step)
        gaps = self._plan_gap_lines(plan.plan_md) if plan is not None else []
        if r.kind == "feedback":
            # only the Planner that `_plan_first_for_feedback` started, and only once more
            first = next((s for s in r.steps if s.role == "planner" and s.node_type == "agent"), None)
            if not r.plan_gap_asked or (first is not None and first.id != step.id and not r.plan_gap_rechecked):
                return False
            if not r.plan_gap_rechecked:
                if not gaps:
                    return False
                r.plan_gap_rechecked = True
                return self._queue_plan_gap_ask(step, gaps)
        elif not r.plan_gap_asked:
            if not gaps:
                return False
            r.plan_gap_asked = True
            return self._queue_plan_gap_ask(step, gaps)
        if any("`## Layout`" in g for g in gaps):  # asked once already and the gap is still there: the run goes on
            self._event(
                "warning", f"{step.node_name}: the plan still has no `## Layout` section; the run goes on without it", step=step.id,
            )
        return False

    def _queue_plan_gap_ask(self, step: StepRecord, gaps: list[str]) -> bool:
        r = self.record
        self._event("warning", f"{step.node_name}: the plan has gaps ({len(gaps)}); asking the Planner once more", step=step.id)
        self._node_why[step.node_id] = "review_findings"
        self._node_change[step.node_id] = (
            "Your plan has a gap that would only show in the Spec review, after all the code is written. Fix it and "
            "return the whole plan:\n" + "\n".join(f"- {x}" for x in gaps)
        )
        r.frontier.append(Activation(node_id=step.node_id, parents=[step.id]))
        self._save()
        return True

    def _plan_first_for_feedback(self) -> None:
        """#1243: a send-back run continues the plan of an earlier run. When that plan has a Layout gap, the Planner
        fixes it before the Coder starts, so the run does not spend a round finding out."""
        r = self.record
        if r.kind != "feedback" or r.plan_gap_asked or r.steps or r.feedback is None or r.feedback.kind == "conflict":
            return
        carried = self._carried_plan()
        if carried is None or not layout_spec.has_layout_gap(carried[1], self._issue.body if self._issue is not None else ""):
            return
        planner = self._planner_node_id()
        if planner is None:
            return
        r.plan_gap_asked = True
        self._node_why[planner] = "review_findings"
        self._node_change[planner] = (
            "The plan this run continues has no `## Layout` section for this design ticket. Fix the plan: write the "
            "layout from the design's shots, and keep the rest of the plan as it is."
        )
        r.frontier = [Activation(node_id=planner)]
        self._event("warning", "The plan this run continues has no Layout: the Planner fixes it before the Coder starts")

    def _soft_fix_applies(self, step: StepRecord, outcome: Outcome) -> bool:
        """A failed join whose findings are should-fix only, on a join that keeps the review loop lean."""
        if step.node_type != "join" or outcome != "fail" or self.record.kind == "review" or self.graph is None:
            return False
        node = self.graph.nodes.get(step.node_id)
        if not isinstance(node, JoinNode) or not node.lean_review_rounds:
            return False
        return self._deliver_with_open_items(step, outcome)

    def _deliver_with_open_items(self, step: StepRecord, outcome: Outcome) -> bool:
        """A failed review join out of retries with only should-fix findings left (no blocking) and a `pass` edge."""
        if self.record.kind == "review" or step.node_type != "join" or outcome != "fail" or self.graph is None:
            return False
        if not any(e.outcome == "pass" for e in self.graph.out[step.node_id]):
            return False
        findings = self._join_findings(step)
        return not any(f.severity == "blocking" for f in findings) and any(f.severity == "should_fix" for f in findings)

    def _wait_for_ci_after_early(self, join: StepRecord) -> bool:
        """#1481: a join that passes although its CI step ended early (the reviews asked for changes, then the findings were
        not confirmed or the loop ended): CI was never waited for, so it runs again before the pass edges are taken. The
        reviewers stay arrived, so the join fires again once CI is done."""
        by_id = {s.id: s for s in self.record.steps}
        early = next((by_id[p] for p in join.parents if p in by_id and by_id[p].ci_early), None)
        if early is None:
            return False
        state = self.record.joins.setdefault(join.node_id, JoinState())
        state.arrived = [p for p in join.parents if p != early.id]
        self._event("info", "The reviews did not need changes after all: waiting for CI before going on", step=join.id)
        self.record.frontier.append(Activation(node_id=early.node_id, parents=[join.id]))
        self._save()
        return True

    async def _traverse_pass_after_retries(self, step: StepRecord) -> None:
        assert self.graph is not None
        if self._wait_for_ci_after_early(step):
            return
        open_items = sum(1 for f in self._join_findings(step) if f.severity == "should_fix")
        self._event("info", f"Review loop ended; delivering with {open_items} should-fix items open", step=step.id)
        edges = [e for e in self.graph.out[step.node_id] if e.outcome == "pass"]
        group = f"{step.id}:pass" if len(edges) > 1 else None
        for e in edges:
            self.record.frontier.append(Activation(node_id=e.target, via_edge=e.id, parents=[step.id], group=group))
        self._save()
        for e in edges:
            if e.label:
                await self._apply_labels(lambda held, label=e.label: on_edge(held, label))  # type: ignore[misc]

    # ---- upstream context for briefs ---------------------------------------------------------

    def _load_verdict(self, step: StepRecord) -> VerdictOutput | None:
        try:
            raw = (self.paths.step_dir(self.record.ticket, self.record.seq, step.id) / VERDICT_JSON).read_text(encoding="utf-8")
            return VerdictOutput.model_validate_json(raw)
        except (OSError, ValueError):
            return None

    def _upstream(self, step: StepRecord) -> tuple[str | None, list[Finding]]:
        """Why this step runs (the failing parent) and the merged reviewer findings of a failed join."""
        by_id = {s.id: s for s in self.record.steps}
        parent = by_id.get(step.parents[0]) if step.parents else None
        if parent is None or parent.outcome != "fail":
            return self._step_why.get(step.id), []
        if parent.node_type == "join":
            findings = self._join_findings(parent)
            blocking = sum(1 for f in findings if f.severity == "blocking")
            should_fix = sum(1 for f in findings if f.severity == "should_fix")
            return f"Reviewers requested changes ({blocking} blocking, {should_fix} should fix)", findings
        return f"{parent.node_name} failed: {parent.summary}", []

    def _raised_counts(self, step: StepRecord, findings: list[Finding]) -> list[int]:
        """How many rounds in a row the reviewer node of `step` raised each finding (earlier succeeded steps of it)."""
        earlier = []
        for s in self.record.steps:
            if s.node_id == step.node_id and s.index < step.index and s.status == "succeeded":
                v = self._load_verdict(s)
                if v is not None:
                    earlier.append(list(v.findings))
        return finding_merge.repeat_counts(earlier, findings)

    def _open_findings(self, step: StepRecord | None = None) -> list[Finding]:
        """The open blocking and should-fix findings of every reviewer node: its latest finished verdict, whatever
        edge started this round and even if it arrived after the round was queued. Findings the checker did not
        confirm stay out. Each carries how often the reviewer raised it (`raised`). A verdict that an earlier Coder
        round (not `step`) started after is stale: that round had it, and the re-review has not answered yet."""
        started = [
            t for c in self.record.steps
            if c.role == "coder" and step is not None and c.index < step.index and c.started_at
            and (t := _parse_iso(c.started_at)) is not None
        ]
        latest: dict[str, StepRecord] = {}
        for s in self.record.steps:
            if s.role == "reviewer" and s.node_type == "agent" and s.status == "succeeded":
                done = _parse_iso(s.finished_at) if s.finished_at else None
                if done is not None and any(t >= done for t in started):
                    continue
                if s.node_id not in latest or s.index > latest[s.node_id].index:
                    latest[s.node_id] = s
        ids = {s.id for s in latest.values()}
        rejected: list[Finding] = []
        for j in self.record.steps:
            if j.node_type == "join" and any(p in ids for p in j.parents):
                rejected += [g.finding for g in self._join_groups(j) if not finding_merge.is_active(g)]
        items: list[finding_merge.Item] = []
        for s in latest.values():
            v = self._load_verdict(s)
            if v is None or v.verdict == "approve":
                continue
            kept = [
                f for f in v.findings
                if f.severity != "nice_to_have" and not any(finding_merge.same_problem(f, r) for r in rejected)
            ]
            counts = self._raised_counts(s, kept)
            items += [
                finding_merge.Item(s.node_name, s.id, i, f.model_copy(update={"raised": n}))
                for i, (f, n) in enumerate(zip(kept, counts))
            ]
        out = []
        for g in finding_merge.merge(items):
            members = set(g.members)
            raised = max(it.finding.raised for it in items if (it.step_id, it.ordinal) in members)
            out.append(g.finding.model_copy(update={"raised": raised}))
        return out

    def _with_open_findings(
        self, step: StepRecord, reason: str | None, findings: list[Finding],
    ) -> tuple[str | None, list[Finding]]:
        """The upstream cause and findings of a Coder round plus every open reviewer finding (#521)."""
        opened = self._open_findings(step)
        findings = [
            f.model_copy(update={"raised": max([o.raised for o in opened if finding_merge.same_problem(o, f)], default=1)})
            for f in findings
        ]
        extra = [f for f in opened if not any(finding_merge.same_problem(f, g) for g in findings)]
        if not extra:
            return reason, findings
        findings = findings + extra
        blocking = sum(1 for f in findings if f.severity == "blocking")
        should_fix = len(findings) - blocking
        counts = f"{blocking} blocking, {should_fix} should fix"
        if reason and not reason.startswith("Reviewers requested changes"):
            return f"{reason}; and open review findings ({counts})", findings
        return f"Reviewers requested changes ({counts})", findings

    def _merge_join(self, join: StepRecord) -> list[finding_merge.MergedFinding]:
        """The findings of the reviewers that arrived at a join, duplicates merged (finding_merge)."""
        by_id = {s.id: s for s in self.record.steps}
        items: list[finding_merge.Item] = []
        for sid in join.parents:
            src = by_id.get(sid)
            v = self._load_verdict(src) if src else None
            if src and v:
                items += [finding_merge.Item(src.node_name, src.id, i, f) for i, f in enumerate(v.findings)]
        return finding_merge.merge(items)

    def _join_groups(self, join: StepRecord) -> list[finding_merge.MergedFinding]:
        """The join's merged findings with the checker's answers (its `findings.json`, else merged afresh)."""
        stored = finding_merge.load(self.paths.step_dir(self.record.ticket, self.record.seq, join.id))
        return stored if stored is not None else self._merge_join(join)

    def _join_findings(self, join: StepRecord) -> list[Finding]:
        """The merged findings of the reviewers that arrived at a join, without the ones the checker did not confirm.
        A review run ("Rerun reviews") keeps the findings as the reviewers gave them."""
        if self.record.kind == "review":
            by_id = {s.id: s for s in self.record.steps}
            items = []
            for sid in join.parents:
                src = by_id.get(sid)
                v = self._load_verdict(src) if src else None
                if src and v:
                    items.append((src.node_name, v))
            return merge_findings(items)
        return [g.finding for g in self._join_groups(join) if finding_merge.is_active(g)]

    def _earlier_unfinished(self, step: StepRecord, role: str) -> bool:
        """#1329: the latest earlier step of this Coder node ended before its tests finished."""
        if role != "coder":
            return False
        earlier = [s for s in self.record.steps if s.node_id == step.node_id and s.index < step.index]
        if not earlier:
            return False
        last = max(earlier, key=lambda s: s.index)
        return UNFINISHED_TESTS_SUMMARY in (last.summary or "") or (
            last.error is not None and UNFINISHED_TESTS_SUMMARY in last.error.message
        )

    def _previous_findings(self, step: StepRecord) -> list[Finding]:
        """A reviewer's findings from its latest earlier finished step of the same node (a re-review round)."""
        earlier = [
            s for s in self.record.steps
            if s.node_id == step.node_id and s.index < step.index and s.status == "succeeded"
        ]
        if not earlier:
            return []
        v = self._load_verdict(max(earlier, key=lambda s: s.index))
        return list(v.findings) if v else []

    def _unchanged_coder(self, step: StepRecord) -> StepRecord | None:
        """#1485: the Coder round between this reviewer's previous round and now, when it committed nothing (it answered the
        findings with "the picture is wrong, the code is right" or the like); None when there is none."""
        mine = [s for s in self.record.steps if s.node_id == step.node_id and s.index < step.index and s.status == "succeeded"]
        if not mine:
            return None
        since = max(s.index for s in mine)
        coders = [
            s for s in self.record.steps
            if s.role == "coder" and s.node_type == "agent" and since < s.index < step.index and s.status == "succeeded"
        ]
        if not coders:
            return None
        latest = max(coders, key=lambda s: s.index)
        return None if any(c.commit for c in coders) else latest

    def _coder_answer(self, step: StepRecord) -> str:
        """What the Coder said in a round that committed nothing, for the re-review's brief (redacted, capped)."""
        coder = self._unchanged_coder(step)
        if coder is None:
            return ""
        said = coder.summary or ""
        if coder.handoff is not None:
            said = " ".join(x for x in [said, *coder.handoff.deviations, *coder.handoff.unsure] if x)
        return project_redactor(self.env.project).text(said)[:1500]

    # ---- step: agents ----------------------------------------------------------------------

    def _feedback_brief(self) -> FeedbackBrief | None:
        fb = self.record.feedback
        gh = self.env.ports.github
        if fb is None or gh is None:
            return None
        if fb.kind == "conflict":
            git = self.env.ports.git
            if self._conflict_files is None and git is not None and self.worktree.exists():
                try:  # a resumed run never ran the merge: read what is still unmerged
                    self._conflict_files = git.unmerged_files(self.worktree)
                except GitError as exc:
                    log.info("could not list unmerged files: %s", exc)
            return FeedbackBrief(
                review_body="", reviewer=fb.reviewer, comments=[], conflict=True,
                conflict_files=list(self._conflict_files or []),
                base=self.record.base_branch or "the base branch",
            )
        if fb.kind == "stub":
            return FeedbackBrief(
                review_body=fb.note or "", reviewer=fb.reviewer, comments=[], base=self.record.base_branch or "",
                stub_text=fb.note or "",
            )
        if fb.kind == "sendback":
            return FeedbackBrief(
                review_body=fb.note or "", reviewer=fb.reviewer, comments=[], base=self.record.base_branch or "",
                note=fb.note or "", failure_text=fb.failure_text, findings_text=fb.findings_text,
            )
        if fb.kind == "checks":
            return FeedbackBrief(review_body="", reviewer=fb.reviewer, comments=[], base=self.record.base_branch or "",
                                 checks_text=fb.ci_text or "_(the failing tests are missing: see the CI run)_")
        if fb.kind == "verify":
            if self._feedback is None:
                from .verify_recovery import bundle_text, load_bundle

                bundle = load_bundle(self.paths, self.record.ticket, fb.verify_seq or 0)
                self._feedback = FeedbackBrief(
                    review_body="", reviewer=fb.reviewer, comments=[], base=self.record.base_branch or "",
                    verify_text=bundle_text(bundle) if bundle else "_(the failure details are missing: see the verify run)_",
                )
            return self._feedback
        if self._feedback is None:
            body, comments = "", []
            try:
                review = next((x for x in gh.list_reviews(fb.pr_number) if x.id == fb.review_id), None)
                body = review.body if review else ""
                comments = gh.list_review_comments(fb.pr_number, fb.review_id)
            except GitHubError as exc:
                self._event("error", f"Could not load the review: {exc}")
            self._feedback = FeedbackBrief(review_body=body, reviewer=fb.reviewer, comments=comments)
        return self._feedback

    def _remaining_budget(self, step: StepRecord) -> float:
        remaining = self.record.limits.run_max_cost_usd - self.record.cost_usd
        if remaining <= 0:
            msg = f"Run cost ${self.record.cost_usd:.2f} reached the limit of ${self.record.limits.run_max_cost_usd:.2f}"
            self._event("limit.hit", msg, limit="run_cost")
            raise RunFailure("limit:run_cost", msg, step.id)
        return remaining

    def _profile(self) -> Any:
        """The repo profile, fresh from disk (None when there is none or it cannot be read)."""
        try:
            return repo_profile.load_profile(self.env.project)
        except Exception as exc:  # noqa: BLE001
            log.warning("could not load the repo profile: %s", exc)
            return None

    def _agent_env(self, role: str | None = None, step: StepRecord | None = None) -> dict[str, str]:
        """Allow-listed env + the Bash timeouts that match this repo (§1, §5). The Coder and Repair also get the pytest
        plugin that records their test sessions with the tree they ran on (#395), when the check can reuse them."""
        limits = self.record.limits
        try:
            default_ms, max_ms = repo_profile.bash_timeouts(self._profile(), limits)
        except Exception:  # noqa: BLE001
            default_ms, max_ms = 300_000, min(max(limits.agent_timeout_s * 1000, 600_000), 3_600_000)
        default_ms = repo_profile.role_bash_default(default_ms, max_ms, role)  # #1329
        env = {
            **self._allowed, **worker_env(self._allowed),
            "BASH_DEFAULT_TIMEOUT_MS": str(default_ms), "BASH_MAX_TIMEOUT_MS": str(max_ms),
            **self._step_ports_env(),  # #1348
        }
        if step is not None:  # #487: every process the agent starts carries these, so what it leaves can be found
            env.update(leftovers.marker_env(self.record.ticket, self.record.seq, step.id, self.env.project.root, self.env.project.home))
        if role in ("coder", "repairer") and self._reuses_agent_tests():
            env.update(agent_tests.plugin_env(env, self.run_dir / agent_tests.DIR_NAME, self.worktree))
        return env

    def _reuses_agent_tests(self) -> bool:
        """The repo setting `reuse_agent_tests` is on and the Run tests check narrows its tests (`local_tests:
        near_change`, no own `MIFAL_TEST_CMD`). Whether CI runs the full suite is decided when the check plans."""
        return self.env.settings.reuse_agent_tests and self._narrows_tests()

    def _read_dirs(self) -> list[Path]:
        """Read-only roots besides the worktree: the repo's Claude Code memory and Claude Code's temp dirs (§5)."""
        dirs: list[Path] = []
        try:
            dirs.append(claude_memory.memory_dir(self.env.project.root))
        except Exception:  # noqa: BLE001
            pass
        dirs += claude_temp_dirs()
        dirs += self._brain_read_dirs()
        return dirs

    def _step_read_dirs(self, step: Any, agent: Any = None) -> list[Path]:
        """`_read_dirs()`, plus the run's `spec-shots` folder for the Spec review step itself (#1255): it opens the built
        screenshots there. Only that folder, and nothing else of the run folder. The UI and UX reviewers get the run's
        `phone-audit/before` and `phone-audit/after` the same way (#1284), not `phone-audit/` itself."""
        dirs = self._read_dirs()
        if agent is None and spec_review.is_spec_agent(step.agent):
            dirs.append((self.run_dir / spec_review.SHOTS_DIR).resolve())
        elif agent is None and phone_audit_mod.is_ui_reviewer(step.agent):
            dirs += [(self.run_dir / "phone-audit" / side).resolve() for side in ("before", "after")]
        return dirs

    async def _record_phone_opened(self, step: Any, diff: str, step_dir: Path) -> None:
        """#1284: how many of the listed phone screenshots the UI/UX reviewer opened and how many Read refused, to
        `phone-opened.json`; a warning when one was refused. Never raises, never fails the review."""
        try:
            listed = await asyncio.to_thread(phone_audit_mod.listed_shots, self.worktree, self.run_dir, diff)
            if not listed:
                return
            opened, refused, refused_paths = await asyncio.to_thread(
                phone_audit_mod.opened_counts, step_dir / TRACE_JSONL, self.run_dir,
            )
            data = {"listed": len(listed), "opened": opened, "refused": refused, "refused_paths": refused_paths}
            await asyncio.to_thread((step_dir / "phone-opened.json").write_text, json.dumps(data, indent=2) + "\n", "utf-8")
            msg = f"Phone audit: opened {opened} of {len(listed)} screenshots, {refused} refused"
            self._event("info", msg, step=step.id)
            if refused:
                log.warning("%s (%s)", msg, ", ".join(refused_paths[:3]))
                self._event("warning", f"{step.node_name}: {refused} phone screenshot(s) could not be opened", step=step.id)
        except Exception:  # noqa: BLE001
            log.exception("phone-opened count failed for step %s", getattr(step, "id", "?"))

    def _brain_repo(self) -> str | None:
        try:
            return self.env.settings.repo or (self.env.ports.github.repo().full_name if self.env.ports.github else None)
        except Exception:  # noqa: BLE001
            return None

    def _brain_hub(self) -> str:
        repo = self._brain_repo()
        if repo is None:
            return ""
        try:
            return brain.hub_for_repo(brain.Vault(brain.brain_dir(self.env.settings.brain_dir)), repo)
        except Exception:  # noqa: BLE001
            return ""

    def _brain_vault(self) -> brain.Vault | None:
        """The vault, or None when it does not exist yet (no git repo) or the repo is unknown."""
        if self._brain_repo() is None:
            return None
        try:
            vault = brain.Vault(brain.brain_dir(self.env.settings.brain_dir))
            return vault if (vault.path / ".git").exists() else None
        except Exception:  # noqa: BLE001
            return None

    def _relevance_text(self, paths: list[str] | None = None) -> str:
        """What the note menu is ranked against: the issue text and the changed or planned files."""
        issue = self._issue
        return "\n".join([issue.title, issue.body, *(paths or [])] if issue is not None else list(paths or []))

    def _brain_context(
        self, relevance: str = "", *, role: str = "", files: list[str] | None = None, failure_text: str = "",
    ) -> dict[str, Any]:
        """issue #19: the hub, note menu, vault path and repo for a brief; all empty without notes (docs/brain.md §5).
        The menu is ranked by `relevance` (the issue text and the changed files).

        With toggle `mifal-260-brain-pack` on and a `role` (planner, coder, reviewer, repairer): a scoped pack of full
        notes chosen by `files` (and by `failure_text` after a failed check) replaces the hub and the menu."""
        repo, vault = self._brain_repo(), self._brain_vault()
        empty = {"brain_hub": "", "brain_menu": "", "brain_vault": "", "brain_repo": ""}
        if repo is None or vault is None:
            return empty
        if role and features.is_on(FEATURE_BRAIN_PACK, self.env.project.home):
            try:
                issue = self._issue
                text = "\n".join([issue.title, issue.body]) if issue is not None else ""
                use = None  # the reviewers of a round share one prompt (#214): no counters, which change while they run
                if role != "reviewer":
                    use = {nid: r.opened + r.cited for nid, r in brain_usage.counters(self.env.engine).items()}
                off = brain_impact.filler_off_set(self.env.engine, vault, repo, runtime_root=RuntimePaths(self.env.project).root)
                pack = brain_pack.select(
                    vault, repo, role, files or [], text, failure_text=failure_text, use=use,
                    project_root=self.env.project.root, filler_off=off,
                )
            except Exception as exc:  # noqa: BLE001 - the brain never fails a step
                log.warning("brain pack failed: %s", exc)
                return empty
            if not pack.core and not pack.notes:
                return empty
            return {**empty, "brain_vault": str(vault.path), "brain_repo": repo, "brain_pack": pack}
        try:
            hub = brain.hub_for_repo(vault, repo)
            menu = brain_index.note_menu(vault, repo, relevance)
        except Exception:  # noqa: BLE001
            return empty
        if not hub and not menu:
            return empty
        return {"brain_hub": hub, "brain_menu": menu, "brain_vault": str(vault.path), "brain_repo": repo}

    def _brain_shown(self, ctx: Mapping[str, Any], failure_notes: list[tuple[str, str]] | None = None) -> BrainShown | None:
        """What a prompt's brain section showed: the menu notes and the hub, and the notes inlined after a failure.
        With a pack: the notes injected in full. None when the prompt had no brain section."""
        vault = str(ctx.get("brain_vault") or "")
        if not vault:
            return None
        pack = ctx.get("brain_pack")
        if pack is not None:
            size = sum(len(f"\n\n### [[{i}]]\n\n{b}".encode("utf-8")) for i, b in pack.notes) + len(pack.core.encode("utf-8"))
            return BrainShown(
                vault=vault, shown=list(pack.ids), injected=list(pack.ids), reasons=dict(pack.reasons), pack_bytes=size,
            )
        shown = brain_usage.menu_ids(str(ctx.get("brain_menu") or ""))
        repo = str(ctx.get("brain_repo") or "")
        if ctx.get("brain_hub") and repo:
            shown.append(f"repos/{repo}/_hub")
        return BrainShown(vault=vault, shown=shown, inlined=[nid for nid, _ in failure_notes or []])

    def _pack_files(self, role: str, stat_names: list[str], fix_round: bool) -> list[str]:
        """The files a step touches, for the brain pack: the plan's for the Planner's and the first Coder step (the
        issue text's paths when the plan has none), the diff's for fix rounds and reviewers."""
        issue = self._issue
        issue_paths = brain_pack.paths_in_text("\n".join([issue.title, issue.body]) if issue is not None else "")
        if role == "planner":
            return list(dict.fromkeys([*issue_paths, *stat_names]))
        if role == "reviewer" or (role == "coder" and fix_round and stat_names):
            return stat_names
        plan = self._latest_plan()
        return list(plan.files) if plan is not None and plan.files else issue_paths

    def _failure_notes(self, command: str, tail: str) -> list[tuple[str, str]]:
        """The notes that match a failed command and its output tail (up to 3, capped); [] on no match or no brain."""
        repo, vault = self._brain_repo(), self._brain_vault()
        if repo is None or vault is None or not (command.strip() or tail.strip()):
            return []
        try:
            return brain_index.failure_notes(vault, repo, command, tail)
        except Exception as exc:  # noqa: BLE001 - the notes are a courtesy; never fail a step over them
            log.warning("brain search for the failure failed: %s", exc)
            return []

    def _failed_check_notes(self, parent: StepRecord) -> list[tuple[str, str]]:
        """Notes matching the failed check `parent` (its command and output tail from result.json)."""
        r = self.record
        try:
            res = CheckRunResult.model_validate_json(
                (self.paths.step_dir(r.ticket, r.seq, parent.id) / RESULT_JSON).read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            return self._failure_notes("", parent.summary or "")
        return self._failure_notes(
            str(res.details.get("command") or ""), str(res.details.get("output_tail") or parent.summary or "")
        )

    def _failed_check_text(self, parent: StepRecord) -> str:
        """The output tail (else the summary) of the failed check `parent`: what the brain pack matches a failure on."""
        r = self.record
        try:
            res = CheckRunResult.model_validate_json(
                (self.paths.step_dir(r.ticket, r.seq, parent.id) / RESULT_JSON).read_text(encoding="utf-8")
            )
            return str(res.details.get("output_tail") or parent.summary or "")
        except (OSError, ValueError):
            return parent.summary or ""

    def _brain_read_dirs(self) -> list[Path]:
        """docs/brain.md §5: only this repo's brain folder, topics/ and index.md, read-only."""
        repo = self._brain_repo()
        if repo is None:
            return []
        try:
            vault = brain.Vault(brain.brain_dir(self.env.settings.brain_dir))
            return vault.read_scope(repo) if (vault.path / ".git").exists() else []
        except Exception:  # noqa: BLE001
            return []

    def _check_env(self, step_dir: Path) -> dict[str, str]:
        r = self.record
        return {
            **self._allowed, **worker_env(self._allowed),
            "MIFAL_PROJECT": str(self.env.project.root), "MIFAL_TICKET": r.ticket, "MIFAL_RUN_DIR": str(self.run_dir),
            "MIFAL_STEP_DIR": str(step_dir), "MIFAL_WORKTREE": str(self.worktree),
            "MIFAL_PYTHON": sys.executable,  # the publish checks run mifal's own code (`python -m mifal.publish_guard`)
            **self._step_ports_env(),  # #1348
        }

    async def _check_script_env(self, step_dir: Path, step: StepRecord | None = None) -> dict[str, str]:
        """The env of a check script: the check worker share, plus the run's base and the files that differ from it
        (`MIFAL_BASE_SHA`, `MIFAL_CHANGED_FILES`; neither when the base or the diff is unknown: run everything).
        For a test check under the repo setting `local_tests: near_change`, also `MIFAL_TEST_CMD`: the repo's test
        command narrowed to the tests near the change (`runtime/local_tests.py`)."""
        r = self.record
        env = self._check_env(step_dir)
        env.update(check_env(self._allowed, check_slots=self.env.settings.max_concurrent_checks))
        env[JUNIT_ENV] = str(step_dir / JUNIT_FILE)  # a test check may write its JUnit report here
        git = self.env.ports.git
        files: list[str] | None = None
        if git is not None and r.base_sha:
            try:
                files = list(await asyncio.to_thread(git.worktree_changes, self.worktree, r.base_sha))
                listing = step_dir / "changed-files.txt"
                listing.parent.mkdir(parents=True, exist_ok=True)
                listing.write_text("".join(f"{f}\n" for f in files), encoding="utf-8")
                env = {**env, "MIFAL_BASE_SHA": r.base_sha, "MIFAL_CHANGED_FILES": str(listing)}
            except Exception as e:  # noqa: BLE001
                log.warning("changed files of %s unavailable: %s", r.ticket, e)
                files = None
        umbrella = self._work_ticket() if step is not None and step.check_kind == "test" else None
        listed = local_tests.match_list(integration.test_list(self.env.engine, umbrella), files) if umbrella is not None \
            else local_tests.ListMatch([], [], list(files or []))
        use_list = bool(listed.runs) and self._narrows_tests()
        mapped = None
        if step is not None and step.check_kind == "test" and not use_list:
            mapped = await self._plan_mapped(step, files)
        if use_list:  # #1526: the umbrella's list first; the files it did not match are picked as always
            assert step is not None
            env["MIFAL_TEST_CMD"] = await self._plan_listed(step, listed, env, step_dir)
        elif mapped is not None:
            assert step is not None
            near = await self._plan_local_tests(step, files) if mapped.mode == "mapped" else None
            mapped = await self._apply_reuse(step, mapped, env, step_dir)
            if mapped.mode == "mapped" and near is not None:
                mapped = self._mapped_command(step, mapped, near)
            self._local_plans[step.id] = local_tests.at_the_gate(mapped) if umbrella is not None else mapped
            if mapped.mode == "mapped":
                listing = step_dir / "selected-tests.txt"
                listing.parent.mkdir(parents=True, exist_ok=True)
                listing.write_text("".join(f"{t}\n" for t in mapped.tests), encoding="utf-8")
                env["MIFAL_SELECTED_TESTS"] = str(listing)
                if mapped.env_cmd is not None:
                    env["MIFAL_TEST_CMD"] = mapped.env_cmd
        elif step is not None and step.check_kind == "test" and self._narrows_tests():
            plan = await self._plan_local_tests(step, files)
            plan = await self._apply_reuse(step, plan, env, step_dir)
            self._local_plans[step.id] = local_tests.at_the_gate(plan) if umbrella is not None else plan
            if plan.env_cmd is not None:
                env["MIFAL_TEST_CMD"] = plan.env_cmd
        if step is not None and step.check_kind == "test" and step.node_id in self._rerun_ids:
            # Only the rerun step itself is narrowed; the entry is spent once it runs, so later activations of this check
            # (after the Coder, or a reviewer sending the issue back) run the whole suite.
            if step.node_name.endswith(RERUN_SUFFIX):
                try:
                    plan_of_step = self._local_plans.get(step.id)
                    # #1526: a plan with the umbrella's listed commands reruns whole: narrowing to the failed ids would
                    # leave the other listed commands unrun in both attempts
                    cmd = None if plan_of_step is not None and plan_of_step.listed else await self._rerun_command(step.node_id)
                finally:
                    self._rerun_ids.pop(step.node_id, None)
                if cmd is not None:
                    env["MIFAL_TEST_CMD"] = cmd
            else:
                self._rerun_ids.pop(step.node_id, None)
        if step is not None:  # #1482: what a check script starts and leaves running is found by this mark
            env.update(leftovers.marker_env(r.ticket, r.seq, step.id, self.env.project.root, self.env.project.home))
        return env

    async def _plan_listed(self, step: StepRecord, listed: local_tests.ListMatch, env: dict[str, str],
                           step_dir: Path) -> str:
        """#1526: the plan of a work ticket whose changed files match the umbrella's test list: the listed commands, then
        the picked tests of the files the list did not match (none when nothing is left). Stored for the step; returns the
        `MIFAL_TEST_CMD`."""
        plan = local_tests.LocalPlan("none")
        if listed.left:
            plan = await self._apply_reuse(step, await self._plan_local_tests(step, listed.left), env, step_dir)
        else:
            await self._set_local_inputs(step)
        base_command, quarantined = self._local_inputs.get(step.id, ("", []))
        plan = local_tests.with_listed(plan, listed, base_command, quarantined, root=self.worktree)
        self._local_plans[step.id] = local_tests.at_the_gate(plan)
        return plan.env_cmd or ""

    def _mapped_command(self, step: StepRecord, mapped: local_tests.LocalPlan,
                        near: local_tests.LocalPlan) -> local_tests.LocalPlan:
        """The map's Python test files plus the JS tests near the change, as the `MIFAL_TEST_CMD` of the repo's test
        command. A check script only has to honour `MIFAL_TEST_CMD` (the explorer's generated `mifal-test.sh` never
        read `MIFAL_SELECTED_TESTS`, so a mapped selection ran the whole suite). `mapped` unchanged when the command
        cannot be narrowed."""
        base_command, quarantined = self._local_inputs.get(step.id, ("", []))
        if not base_command:
            return mapped
        js = [t for t in near.tests if not t.endswith(".py")] if near.mode == "narrowed" else []
        cmds = targeted_tests.build_commands(base_command, [*mapped.tests, *js], quarantined, progress=True,
                                            root=self.worktree)
        if not cmds:
            return mapped
        cmd = " && ".join(f"(cd {shlex.quote(c.cwd)} && {c.command})" if c.cwd else c.command for c in cmds)
        return replace(mapped, env_cmd=cmd)

    async def _apply_reuse(self, step: StepRecord, plan: local_tests.LocalPlan, env: dict[str, str],
                           step_dir: Path) -> local_tests.LocalPlan:
        """#395: drop from a narrowed or mapped selection the test files a Coder or Repair pytest session already passed
        on exactly the code being checked (the worktree's tree hash now), and record them in `step.reused_tests`. With
        nothing left the plan becomes `none` (the step passes without starting a test). Never raises: a failure here
        means the whole selection runs, as without reuse. Not for the baseline, the merge stage or a rerun after a flake."""
        if (plan.mode not in ("narrowed", "mapped") or not plan.tests or not self._reuses_agent_tests()
                or step.node_name.endswith(RERUN_SUFFIX)):
            return plan
        from .. import flaky

        git = self.env.ports.git
        try:
            sessions = await asyncio.to_thread(agent_tests.load_sessions, self.run_dir / agent_tests.DIR_NAME)
            if not sessions or git is None:
                return plan
            tree = await asyncio.to_thread(git.tree_hash, self.worktree)
            quarantined = sorted(await asyncio.to_thread(flaky.quarantined_ids, self.env.engine))
            reused = agent_tests.reusable(sessions, tree, list(plan.tests), quarantined)
            if not reused:
                return plan
            done = {x.file for x in reused}
            rest = [t for t in plan.tests if t not in done]
            n, k, short = len(plan.tests), len(done), tree[:7]
            note = f"Ran {len(rest)} of {n} selected: {k} already passed in the Coder's run on this code (`{short}`); " \
                   "CI runs the full suite"
            if not rest:
                new = local_tests.LocalPlan("none", note=note)
            elif plan.mode == "mapped":
                listing = step_dir / "selected-tests.txt"
                listing.parent.mkdir(parents=True, exist_ok=True)
                listing.write_text("".join(f"{t}\n" for t in rest), encoding="utf-8")
                new = replace(plan, tests=rest, note=note)
            else:
                base_command = self._local_inputs.get(step.id, ("", []))[0]
                cmds = targeted_tests.build_commands(base_command, rest, quarantined, progress=True,
                                                root=self.worktree) if base_command else []
                if not cmds:
                    return plan
                cmd = " && ".join(f"(cd {shlex.quote(c.cwd)} && {c.command})" if c.cwd else c.command for c in cmds)
                new = replace(plan, env_cmd=cmd, tests=rest, note=note)
        except Exception as exc:  # noqa: BLE001
            log.warning("reusing the agent's tests for %s failed: %s", step.id, exc)
            return plan
        step.reused_tests = [ReusedTest(file=x.file, session=x.session, tree=x.tree) for x in reused]
        sessions_txt = ", ".join(str(i) for i in sorted({x.session for x in reused}))
        self._event("info", f"{step.node_name}: {k} of {n} selected test files already passed on this code "
                    f"(agent session {sessions_txt})", step=step.id)
        return new

    async def _rerun_command(self, node_id: str) -> str | None:
        """`MIFAL_TEST_CMD` that reruns only the known flaky tests of `node_id`; None runs the whole check (the repo sets
        its own command, or its test command is not a pytest one)."""
        from .. import flaky

        profile = self._profile()
        command = profile.commands.get("test") if profile is not None else None
        if command is None or "MIFAL_TEST_CMD" in self._allowed:
            return None
        quarantined = sorted(await asyncio.to_thread(flaky.quarantined_ids, self.env.engine))
        cmds = targeted_tests.build_node_commands(command.command, self._rerun_ids[node_id], quarantined)
        return targeted_tests.join_commands(cmds) if cmds else None

    def _flake_excerpts(self, steps: list[StepRecord], ids: list[str]) -> dict[str, str]:
        """The failure text of each of `ids` in the JUnit files of `steps` (empty where there is none)."""
        out: dict[str, str] = {}
        for st in steps:
            report = self.paths.step_dir(self.record.ticket, self.record.seq, st.id) / JUNIT_FILE
            try:
                xml = report.read_bytes() if report.is_file() else b""
                for i in ids:
                    if i not in out and xml:
                        text = junit.failure_text(xml, [i])
                        if text.strip():
                            out[i] = junit.excerpt(text)
            except (OSError, ValueError) as exc:
                log.info("no failure text in %s: %s", report, exc)
        return out

    def _under_load(self, text: str) -> bool:
        """A timeout recorded while 3 or more runs execute checks: the machine was busy, not the test at fault (#726)."""
        from .. import flaky

        if not flaky.is_timeout(text) or self.env.checking_runs is None:
            return False
        try:
            runs = set(self.env.checking_runs())
        except Exception:  # noqa: BLE001 - unknown load: count it
            return False
        runs.add(f"{self.record.ticket}/{self.record.seq}")
        return len(runs) >= flaky.LOAD_RUNS

    async def _record_local_flakes(self, step: StepRecord, ids: list[str], source: str,
                                   text_from: list[StepRecord] | None = None) -> None:
        """Record `ids` in the flaky-test registry as seen in a local check or repair (#243). Never raises: the registry
        is a side record, and a failure to write it must not fail the run."""
        from .. import flaky, flaky_guard

        ids = [flaky.clean_id(i) for i in dict.fromkeys(ids) if i.strip()]
        if not ids:
            return
        r = self.record
        # The registry dedups per (head, source): without a commit, key on the base sha or the run so flakes still count.
        head = await self._head_sha() or r.base_sha or f"{r.ticket}/{r.seq}"
        try:
            text = await asyncio.to_thread(self._flake_excerpts, text_from or [step], ids)
            ids = await asyncio.to_thread(
                flaky_guard.admit, self.env.engine, source, head, ids, on_change=self.env.bus.attention,
                run=f"{r.ticket}/{r.seq}", event=lambda kind, msg: self._event(kind, msg, step=step.id))
            for tid in ids:
                await asyncio.to_thread(
                    flaky.record_flake, self.env.engine, tid, pr=r.pr.number if r.pr else None, head=head, run_url="",
                    source=source, run=f"{r.ticket}/{r.seq}", step=step.id, excerpt=text.get(tid, ""),
                    load=self._under_load(text.get(tid, "")),
                )
            if self.env.flake_tickets is not None:
                await self.env.flake_tickets(ids)
        except Exception:  # noqa: BLE001
            log.exception("could not record the flaky tests of %s", step.id)

    async def _ci_failures_text(self, role: str) -> str:
        """#1481: the `## CI failures` section of a Coder's brief: what CI reported and is not yet seen passing."""
        if role != "coder":
            return ""
        await ci_failures.refresh(self)
        return ci_failures.render(self.record)

    def _failing_ids_of(self, step: StepRecord) -> list[str]:
        """The failing test ids a check step's result.json recorded (empty when unknown)."""
        try:
            res = CheckRunResult.model_validate_json(
                (self.paths.step_dir(self.record.ticket, self.record.seq, step.id) / RESULT_JSON).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return list(res.failed_tests or [])

    async def _record_check_flakes(self, step: StepRecord, step_dir: Path, result: CheckRunResult) -> None:
        """Flakes of a local test check: tests the JUnit file shows failing and then passing in this run (a retry), and,
        when this step is the one rerun of a check that failed, the tests of the first failure (they passed now)."""
        from .. import flaky, flaky_guard

        ids: list[str] = []
        try:
            report = step_dir / JUNIT_FILE
            if report.is_file():
                ids += [t.nodeid for t in junit.parse_junit(report.read_bytes()) if t.flaky]
        except (OSError, ValueError) as exc:
            log.info("no retry flakes in %s: %s", step_dir, exc)
        if flaky.overloaded(len(ids), result.error):  # an overloaded machine teaches the registry nothing (#383)
            head = await self._head_sha() or self.record.base_sha or f"{self.record.ticket}/{self.record.seq}"
            await asyncio.to_thread(
                flaky_guard.admit, self.env.engine, "check", head, ids, error=result.error, on_change=self.env.bus.attention,
                run=f"{self.record.ticket}/{self.record.seq}", event=lambda kind, msg: self._event(kind, msg, step=step.id))
            return
        first_id = self.record.flake_reruns.get(step.node_id)
        text_from = [step]
        if result.status == "pass" and first_id and first_id != step.id and step.node_name.endswith(RERUN_SUFFIX):
            first = next((x for x in self.record.steps if x.id == first_id), None)
            if first is not None:
                ids += first.flaky_known or self._failing_ids_of(first)
                text_from.append(first)
        await self._record_local_flakes(step, ids, "check", text_from)

    def _narrows_tests(self) -> bool:
        """The repo wants the tests near the change, and its env has no `MIFAL_TEST_CMD` of its own (that one wins)."""
        if "MIFAL_TEST_CMD" in self._allowed:
            return False
        return self.env.settings.local_tests == "near_change" or self._work_ticket() is not None  # #1526: always picked

    async def _plan_mapped(self, step: StepRecord, files: list[str] | None) -> local_tests.LocalPlan | None:
        """The test files the test map selects (#255), or None: toggle off, the repo sets its own test command, no map,
        or the board's merge does not wait for CI. Never raises: a failure here means today's behaviour."""
        env = self.env
        if (not features.is_on("mifal-255-test-map-selection", env.project.home) or "MIFAL_TEST_CMD" in self._allowed
                or "MIFAL_SELECTED_TESTS" in self._allowed or not self.record.base_sha or env.ports.git is None):
            return None
        try:
            return await asyncio.to_thread(self._plan_mapped_sync, step, files)
        except Exception as exc:  # noqa: BLE001
            log.warning("test map selection of %s failed: %s", step.id, exc)
            return None

    def _plan_mapped_sync(self, step: StepRecord, files: list[str] | None) -> local_tests.LocalPlan | None:
        env, base_sha = self.env, self.record.base_sha or ""
        ci_ok, _why = self._ci_covers_tests()
        if not ci_ok:
            return None
        ctx = env.project.mifal_dir / "context"
        branch = self.record.base_branch or env.settings.base_branch or "main"
        testmap.refresh(env.ports.github, ctx, branch)
        tm, unusable = testmap.choose(ctx, base_sha, env.ports.git, self.worktree)
        return local_tests.plan_mapped_tests(
            self.worktree, files, self._previous_failed_tests(step), tm, unusable, ci_ok,
            list(env.settings.test_map_global_files),
        )

    async def _set_local_inputs(self, step: StepRecord) -> tuple[str | None, list[str]]:
        """The repo's test command and the quarantined tests, kept for the step (the baseline and the reuse need them)."""
        from .. import flaky

        profile = self._profile()
        command = profile.commands.get("test") if profile is not None else None
        quarantined = sorted(await asyncio.to_thread(flaky.quarantined_ids, self.env.engine))
        self._local_inputs[step.id] = (command.command if command else "", quarantined)
        return (command.command if command else None), quarantined

    async def _plan_local_tests(self, step: StepRecord, files: list[str] | None) -> local_tests.LocalPlan:
        command_text, quarantined = await self._set_local_inputs(step)
        ci_ok, why = await asyncio.to_thread(self._ci_covers_tests)
        failed = await asyncio.to_thread(self._previous_failed_tests, step)
        return await asyncio.to_thread(
            local_tests.plan_local_tests, self.worktree, files, failed, command_text, quarantined, ci_ok, why,
        )

    async def _baseline_command(self, step: StepRecord, plan: local_tests.LocalPlan) -> str | None:
        """The narrowed command for the base commit: the selected tests that exist there (a test the change adds
        cannot run on the base). None when none of them does (no baseline: the failure stays `code`)."""
        base_command, quarantined = self._local_inputs.get(step.id, ("", []))
        git = self.env.ports.git
        if git is None or not base_command:
            return plan.env_cmd
        base_sha = self.record.base_sha or ""
        found = {name for name, _ in await asyncio.to_thread(git.ls_tree, base_sha, list(plan.tests))}
        tests = [t for t in plan.tests if t in found]
        if len(tests) == len(plan.tests):
            return plan.env_cmd
        cmds = targeted_tests.build_commands(base_command, tests, quarantined, root=self.worktree) if tests else []
        picked = [f"(cd {shlex.quote(c.cwd)} && {c.command})" if c.cwd else c.command for c in cmds]
        parts = [*plan.listed, *([" && ".join(picked)] if picked else [])]  # #1526: the umbrella's list stays in front
        return " && ".join(parts) or None

    def _ci_covers_tests(self, worktree: Path | None = None) -> tuple[bool, str]:
        """Whether GitHub runs the full suite on a pull request and the board's merge waits for it (#302). One place,
        so the rule is easy to change: a workflow file that runs on `pull_request`, the merge manager on, and the
        board's merge rules wait for checks (the merge stage waits for the required checks on the exact commit)."""
        from .. import merge_manager

        if worktree is None and self._work_ticket() is not None:  # #1526: the umbrella's gate runs all tests later, whatever GitHub does
            return True, ""
        has_ci = repo_profile.has_pr_ci(worktree or self.worktree)
        if not has_ci:
            return False, "the repo has no CI check on pull requests"
        if not merge_manager.enabled(self.env.project):
            return False, "the merge manager is off, so nothing waits for CI before a merge"
        rules = merge_manager.get_rules(self.env.engine, self.record.workflow_id or "")
        if not (rules.required_checks or rules.wait_for_checks):
            return False, "the board's merge does not wait for checks"
        return True, ""

    def _previous_failed_tests(self, step: StepRecord) -> list[str]:
        """The test files that failed in the latest earlier failed attempt of this check in this run."""
        r = self.record
        earlier = [s for s in r.steps if s.node_id == step.node_id and s.id != step.id and s.index < step.index
                   and s.outcome == "fail"]
        if not earlier:
            return []
        prev = max(earlier, key=lambda s: s.index)
        d = self.paths.step_dir(r.ticket, r.seq, prev.id)
        parts: list[str] = []
        try:
            res = CheckRunResult.model_validate_json((d / RESULT_JSON).read_text(encoding="utf-8"))
            parts += [str(v) for v in res.details.values() if isinstance(v, str)]
        except (OSError, ValueError):
            pass
        parts += [_read_text(d / STDOUT_LOG), _read_text(d / STDERR_LOG)]
        ids = junit.parse_log("\n".join(parts))
        return sorted({junit.file_of(i) for i in ids})

    async def _call_agent(
        self, step: StepRecord, *, brief: Brief, role: AgentRole, meta: AgentMeta | None, cwd: Path,
        schema: dict[str, Any] | None, parse: Callable[[dict[str, Any] | None], Any | None],
        agent: ResearchAgentRecord | None = None, tools: list[str] | None = None,
        disallowed: list[str] | None = None, retry_note: str = REPAIR_NOTE, invalid_message: str | None = None,
        depth: Callable[[int], ReviewDepth] | None = None, brain_shown: BrainShown | None = None,
        caps: tuple[int, int, float] | None = None, follow_up: bool = False, second_ask: bool = True,
        resume: str | None = None, prompt_file: str | None = None, own_time: bool = False,
    ) -> tuple[AgentResult, Any | None]:
        """Run the agent (with one repair retry when a structured result is required but invalid).

        With `invalid_message`, a result that is still invalid after the retry fails the step with `invalid_output`.

        `depth` (reviewers) measures a result's trace from a line offset: a shallow review is retried once with
        the extra brief text, and stays flagged (`step.shallow`) when the retry is still shallow. Without `second_ask` the
        depth is only recorded.

        `agent` targets a research sub-agent of `step`: its own folder, trace and accounting (also summed into the
        step and the run).

        `brain_shown` (the brain section of the prompt, if it had one) makes the step write `brain.json`.

        `caps` = (max turns, timeout seconds, budget USD): upper bounds under the run's own limits.

        `resume` (#1474) continues an earlier session of the step and sends `brief.prompt` as it is (the session holds the
        rest); `prompt_file` names the file the prompt is written to (default: the first prompt, or the follow-up one).

        `own_time` (#1583): a follow-up call that has the step's time limit and its watch, as a first call has (a later session
        of a lane's Coder step: it continues the trace and has the full limit)."""
        r = self.record
        step_dir = self.paths.step_dir(r.ticket, r.seq, step.id)
        max_turns, timeout_s = step_limits(meta, r.limits)
        cap_budget = float("inf")
        if caps is not None:
            max_turns, timeout_s, cap_budget = min(max_turns, caps[0]), min(timeout_s, caps[1]), caps[2]
        timed = self._time_begin(step, timeout_s) if agent is None and caps is None and (not follow_up or own_time) else None  # #1405
        if timed is not None:
            timeout_s = timed.limit_s
        brief = with_time_limit(brief, time_limit_text(role, timeout_s, self._stopped_before.get(step.id)))  # #1392
        if agent is None and resume is None:  # #1206: the turn limit this step really got (a research sub-agent has its own)
            step.max_turns = max_turns
        if agent is not None:
            step_dir = step_dir / agent.dir
            step_dir.mkdir(parents=True, exist_ok=True)
            model, effort, node_name = agent.model, agent.effort, f"{step.node_name} #{agent.index}"
            on_line = lambda n: self.env.bus.trace(r.ticket, r.seq, step.id, n, agent.index)  # noqa: E731
        else:
            step.model = step.model or self.env.settings.default_model
            model, effort, node_name = step.model, step.effort, step.node_name
            on_line = lambda n: self.env.bus.trace(r.ticket, r.seq, step.id, n)  # noqa: E731
        first_line = 0
        if follow_up:  # #1161: a second ask on a step continues its trace; the first prompt and context stay
            try:
                with (step_dir / TRACE_JSONL).open("rb") as fh:
                    first_line = sum(1 for _ in fh)
            except OSError:
                first_line = 0
        writer = TraceWriter(step_dir, self.redactor, on_line, first_line)
        web = self._web_access(role)
        broker: web_req.WebBroker | None = None
        if web is not None and web.ask and not web.open and agent is None:  # #713: an unknown host is asked for
            broker = web_req.WebBroker(
                lambda: self.record, self._save, self._event, web, role=role, step_id=step.id, node_id=step.node_id,
                node_name=node_name, config_path=self.env.project.config_path,
                never_ask=self._web_denied_at_once if self._autonomous else None,
            )
            self._web_brokers.append(broker)
        resume_id = r.web_sessions.pop(step.node_id, None) if broker is not None else None  # the step parked on a host
        if resume_id is None and timed is not None and timed.resume_id:  # #1405: after more time or an update
            resume_id = timed.resume_id
        if resume_id is None:
            resume_id = resume
        watches: list[TimeWatch] = []

        own_resume = resume  # #1474: the caller's own session (the questions repair)
        sent: list[int] = []  # the characters of the first prompt sent (a retry note is not part of what the step started with)

        killed_flag: list[bool] = []  # #1490: the agent was stopped from outside twice: the step fails as `killed_outside`

        def feed(entry: Any) -> None:
            """The trace sink, which also tells the server-wide command log what this agent ran (#1490)."""
            killed_outside.commands.note(r.ticket, r.seq, step.id, role, entry)
            writer.sink(entry)

        async def once_raw(note: str, resume: str | None = None, prompt_override: str | None = None) -> AgentResult:
            if self.env.usage_limit is not None and self.env.usage_limit.active():  # #398: no new agent work meanwhile
                raise self._usage_paused(step, self.env.usage_limit.until)
            prompt = brief.prompt + note
            if prompt_override is not None:  # #1490: stopped from outside: the session holds the brief
                prompt = prompt_override
            elif resume and own_resume is not None and resume == own_resume:  # #1474: the session holds the rest
                self.redactor.write_text(
                    step_dir / (prompt_file or FOLLOW_UP_PROMPT_MD), brief.system_prompt + PROMPT_SEPARATOR + prompt,
                )
            elif resume and timed is not None and resume == timed.resume_id:  # #1405: the session holds the brief
                prompt = self._time_resume_prompt(timed)
            elif resume:  # the session already holds the brief: tell it what the owner answered
                prompt = self._web_resume_prompt()
            else:
                if not sent:
                    sent.append(len(brief.system_prompt) + len(PROMPT_SEPARATOR) + len(brief.prompt))
                self.redactor.write_text(
                    step_dir / (prompt_file or (FOLLOW_UP_PROMPT_MD if follow_up else PROMPT_MD)),
                    brief.system_prompt + PROMPT_SEPARATOR + prompt,
                )
            # announce the prompt and the live trace before the agent starts, so the run view can follow it
            if agent is None and not follow_up:
                step.files.prompt = PROMPT_MD
                step.files.trace = TRACE_JSONL
            self._save(step)
            watch = None
            if timed is not None:  # #1405: every call of a timed step is watched, with what is left of its limit
                watch = self._time_watch(step, timed if not watches else self._time_later_call(timed))
            if watch is not None:
                watches.append(watch)
            req = AgentRequest(
                step_dir=step_dir, cwd=cwd, role=role, agent_file=step.agent, node_name=node_name,
                system_prompt=brief.system_prompt, prompt=prompt, model=model or "",
                tools=tools if tools is not None else tools_for(role, meta),
                max_turns=max_turns, timeout_s=timeout_s, max_budget_usd=min(self._remaining_budget(step), cap_budget),
                output_schema=schema, ticket=r.ticket, attempt=step.attempt, effort=effort,
                disallowed_tools=disallowed if disallowed is not None else denied_tools_for(role),
                env=self._agent_env(role, step), read_dirs=self._step_read_dirs(step, agent),
                web=web, web_asker=broker, resume_session=resume, time=watch,
                prompt_shared=brief.shared_len if not resume and agent is None else 0,
                images=list(brief.images) if getattr(self.env.ports.agents, "supports_images", False) else [],  # #1303
            )
            gate = self._gates.get(step.id) if agent is None else None
            if gate is None:
                return self._time_after(step, watch, await self.env.ports.agents.run(req, feed))
            await gate.enter(step.id)

            def sink(entry: Any) -> None:  # the leader's first model response starts the other reviewers
                if gate.is_leader(step.id) and entry.kind in ("text", "thinking", "tool_use"):
                    gate.first_response()
                feed(entry)

            return self._time_after(step, watch, await self.env.ports.agents.run(req, sink))

        async def once(note: str, resume: str | None = None) -> AgentResult:
            result = await once_raw(note, resume)
            if result.status != "error" or result.killed_by is None:
                return result
            return await self._after_kill(step, agent, node_name, result, once_raw, killed_flag)

        try:
            start = writer.lines
            result = await once("", resume_id)
            if resume_id and resume_id != own_resume and result.status == "error" and not result.num_turns:  # the session is gone: run the step again
                self._event("info", f"{node_name} could not resume its session; the step runs again", step=step.id)
                result = await once("" if timed is not None and resume_id == timed.resume_id else self._web_resume_note())
            parked = broker is not None and bool(broker.pending())  # the hold ran out: the step ends, the run waits
            parsed = parse(result.structured) if schema and result.status == "ok" and not parked else None
            if schema and result.status == "ok" and parsed is None and not parked:
                self._event("info", f"{node_name} returned no valid structured result; retrying once")
                start = writer.lines
                result = _merge_results(result, await once(retry_note))
                parsed = parse(result.structured) if result.status == "ok" else None
            if depth is not None and parsed is not None and result.status == "ok":
                measured = await asyncio.to_thread(depth, start)
                if not second_ask:
                    measured = measured.model_copy(update={"shallow": False})
                if measured.shallow:
                    self._event("info", f"{node_name} review was shallow; retrying once")
                    start = writer.lines
                    again = await once(retry_note_fn(measured))
                    merged = _merge_results(result, again)
                    reparsed = parse(again.structured) if again.status == "ok" else None
                    if reparsed is not None:
                        result, parsed = merged, reparsed
                        measured = await asyncio.to_thread(depth, start)
                    elif again.status in ("cancelled", "limit"):
                        result, parsed = merged, None
                    else:  # the retry produced nothing usable: keep the first verdict (and pay for both)
                        result = replace(
                            merged, status=result.status, text=result.text, structured=result.structured,
                            limit=result.limit, error=result.error, session_id=result.session_id,
                        )
                step.depth, step.shallow = measured, measured.shallow
        finally:
            writer.close()
            if broker is not None:
                broker.close()
                self._web_brokers.remove(broker)
            if not writer.lines and agent is None:
                step.files.trace = None
        self._account(step, result, agent)
        if result.unfinished_tests:  # #1329
            self._event(
                "warning", f"{node_name} {UNFINISHED_TESTS_SUMMARY}: {'; '.join(result.unfinished_tests)}"[:500],
                step=step.id,
            )
        if not follow_up:
            await self._record_context(step, step_dir, brief, sent[0] if sent else 0, result, role, node_name)
        if broker is not None and broker.pending():  # #713: no answer within the hold: the run waits for the owner
            if result.session_id:
                r.web_sessions[step.node_id] = result.session_id
            hosts = ", ".join(q.host for q in broker.pending())
            step.summary = f"Waiting for the owner to allow {hosts}"
            raise RunFailure("web_parked", step.summary, step.id)
        if web is not None:  # #709: a fetch the guard refused for its host is a stop for the person, never a silent skip
            refused = web_access_mod.read_refusals(step_dir)
            if refused:
                step.summary = web_access_mod.refusal_message(refused)
                self._event("warning", step.summary, step=step.id)
                raise RunFailure("web_refused", step.summary, step.id)
        if brain_shown is not None:
            self._record_brain(step, step_dir, brain_shown, _final_text(result, parsed), agent)
        if result.status == "cancelled":
            if self._abort is not None:
                raise asyncio.CancelledError
            raise RunFailure("step_error", result.error or "The agent was cancelled", step.id)
        if result.status == "usage_limited":
            limit = self.env.usage_limit
            until = limit.hit(result.limit_until) if limit is not None else result.limit_until
            self._event("usage_limit.hit", result.error or "Claude usage limit", until=until.isoformat() if until else None)
            raise self._usage_paused(step, until)
        if result.status == "ok" and self.env.usage_limit is not None:
            self.env.usage_limit.ok()
        if result.status == "limit" and watches and (failure := self._time_failure(step, watches[-1])) is not None:
            raise failure  # #1405: the step ran long: the run waits for a person (or for a mifal update), nothing failed
        if result.status == "limit":
            reason = result.limit or "agent_timeout"
            self._event("limit.hit", result.error or f"Hit limit {reason}", limit=reason)
            raise RunFailure(f"limit:{reason}", result.error or f"The agent hit the {reason} limit", step.id)
        if result.status == "error":
            raise RunFailure(
                "killed_outside" if killed_flag else "step_error", result.error or "The agent failed", step.id,
            )
        if schema and parsed is None and result.schema_failed:  # #1349: retried once already
            raise RunFailure("invalid_output", result.error or "The agent's answer did not match the schema", step.id)
        if schema and parsed is None and invalid_message:
            raise RunFailure("invalid_output", invalid_message, step.id)
        return result, parsed

    async def _after_kill(
        self, step: StepRecord, agent: ResearchAgentRecord | None, node_name: str, result: AgentResult,
        rerun: Callable[..., Awaitable[AgentResult]], killed_flag: list[bool],
    ) -> AgentResult:
        """#1490: the agent's process ended by a signal. When mifal did not send it (cancel, time limit, a stop of the
        step's leftovers, the service stopping), the step was stopped from outside: it continues once with its session and
        its uncommitted work (the worktree is untouched), the second time the run fails as `killed_outside`. Every death is
        kept for the attention card (`killed_outside.py`)."""
        r = self.record
        root = self.env.project.root
        ref = f"{r.ticket}/{r.seq}"

        def by_mifal() -> bool:
            return (
                self._abort is not None or shutdown_mod.stop_requested_at() is not None
                or leftovers.stopped_by_mifal(root, ref, step.id) or leftovers.stopped_by_mifal(root, ref, "")
            )

        out, twice = await killed_outside.continue_once(
            result, rerun, stopped_by_mifal=by_mifal, seen=self._killed_once, data_root=self.paths.root, repo=root.name,
            ticket=r.ticket, seq=r.seq, step=step.id, agent=agent.index if agent is not None else None, role=step.role or "",
            node_name=node_name, redact=self.redactor.text, event=lambda level, text: self._event(level, text, step=step.id),
        )
        if twice:
            killed_flag.append(True)
        return out

    def _usage_paused(self, step: StepRecord, until: datetime | None) -> RunFailure:
        """The pause for the Claude usage limit (#398): no retry or fix round is used; `_finish` parks the run."""
        self._usage_until = until
        step.summary = "Paused: Claude usage limit" + (f", resumes at {clock_text(until)}" if until else "")
        return RunFailure("usage_limit", step.summary, step.id)

    async def _record_context(
        self, step: StepRecord, step_dir: Path, brief: Brief, total_chars: int, result: AgentResult, role: AgentRole,
        node_name: str,
    ) -> None:
        """Write the step's `context.json` (docs/context.md): the prompt by section, what the session loaded, the
        context per turn. The file work runs in a worker thread (it listed and read every report of the repo on the
        event loop, #1328). Never fails a step."""
        if not total_chars:
            return

        def work() -> None:
            project = self.paths.project
            now = context_report.now_utc()
            report = context_report.build(
                brief.sections, result.session, context_report.read_trace_entries(step_dir / TRACE_JSONL),
                total_chars=total_chars, role=role, node_name=node_name, model=result.model,
                created_at=now.isoformat(), repo_root=project.root, home=Path.home(),
                mifal_dir=context_report.mifal_plugins_dir(),
            )
            history = context_report.scan(self.paths.root, now=now, role=role, exclude=step_dir / CONTEXT_JSON)
            report.warnings = context_report.warnings(report, history, context_report.warn_threshold(project))
            self.redactor.write_text(step_dir / CONTEXT_JSON, report.model_dump_json(indent=1))

        try:
            await asyncio.to_thread(work)
        except Exception as exc:  # noqa: BLE001 - the report is a courtesy
            log.warning("could not write the context report of step %s: %s", step.id, exc)

    def _record_brain(
        self, step: StepRecord, step_dir: Path, shown: BrainShown, text: str, agent: ResearchAgentRecord | None,
    ) -> None:
        """Write the step's `brain.json` and add it to the note counters (docs/brain.md §11). Never fails a step."""
        try:
            data = brain_usage.build(
                Path(shown.vault), step_dir / TRACE_JSONL, text, shown.shown, shown.inlined, shown.injected,
                reasons=shown.reasons or None, pack_bytes=shown.pack_bytes or None,
            )
            self.redactor.write_text(step_dir / BRAIN_JSON, json.dumps(data, indent=1))
            if agent is None:
                step.files.brain = BRAIN_JSON
            brain_usage.apply(self.env.engine, data)
        except Exception as exc:  # noqa: BLE001 - usage records are a courtesy
            log.warning("could not record the brain use of step %s: %s", step.id, exc)

    def _account(self, step: StepRecord, result: AgentResult, agent: ResearchAgentRecord | None = None) -> None:
        r = self.record
        step.cost_usd += result.cost_usd
        step.num_turns = (step.num_turns or 0) + (result.num_turns or 0) if result.num_turns is not None else step.num_turns
        targets = [step.tokens, r.tokens]
        if agent is not None:
            agent.cost_usd += result.cost_usd
            if result.num_turns is not None:
                agent.num_turns = (agent.num_turns or 0) + result.num_turns
            agent.model = result.model or agent.model
            targets.append(agent.tokens)
        for target in targets:
            target.input += result.tokens.input
            target.output += result.tokens.output
            target.cache_read += result.tokens.cache_read
            target.cache_write += result.tokens.cache_write
        r.cost_usd += result.cost_usd
        r.billing = _pick_billing(r.billing, result.billing)
        if agent is None:
            step.model_started = step.model_started or step.model  # #1308: what the step was started with
            step.model = real_model(result.model) or step.model

    def _planner_options(self, node: AgentNode) -> tuple[list[str], int, int]:
        """(next options, research rounds left, question cap) of a planner node (docs/research-review.md §3)."""
        assert self.graph is not None
        options = ["code"]
        research_left, max_research = 0, 10
        edges = self.graph.out.get(node.id, [])
        target = next((self.graph.nodes.get(e.target) for e in edges if e.outcome == "research"), None)
        if isinstance(target, ResearchNode):
            max_research = target.max_agents
            used = sum(1 for s in self.record.steps if s.node_id == target.id and s.status not in ("interrupted", "pending"))
            research_left = max(0, target.max_rounds - used)
            if research_left > 0:
                options.append("research")
        if any(e.outcome == "ask" for e in edges):
            options.append("ask")
        if any(e.outcome == "deep" for e in edges):
            options.append("deep")
        return options, research_left, max_research

    async def _snap(self) -> _DiffSnap | None:
        """The run's diff snapshot, valid for the worktree as it is now: reused while HEAD and base are what they were
        (an uncommitted edit is not part of `base..HEAD`), dropped when a person moved HEAD between steps."""
        git, base = self.env.ports.git, self.record.base_sha
        if git is None or not base:
            return None
        snap = self._diff_snap
        if snap is not None and (snap.base != base or not snap.checked):
            if snap.base == base and snap.head is not None:
                try:
                    snap.checked = await asyncio.to_thread(git.rev_parse, "HEAD", self.worktree) == snap.head
                except Exception:  # noqa: BLE001 - unreadable HEAD: read everything again
                    snap.checked = False
            if not snap.checked:
                snap = None
        if snap is None:
            snap = self._diff_snap = _DiffSnap(base)
        return snap

    async def _step_head(self) -> str | None:
        """HEAD of the worktree, read once per step and shared by its readers."""
        async with self._diff_lock:
            snap = await self._snap()
            if snap is None:
                return await self._head_sha()
            if snap.head is None:
                snap.head = await self._head_sha()
            return snap.head

    async def _step_diff(self, want_patch: bool) -> tuple[list[tuple[str, int, int]] | None, str | None]:
        """The stat and (when wanted) the patch of `base..HEAD`, read once per step and shared by its readers
        (issue #257). Dropped when HEAD moves. (None, None) when unavailable (no git, no base)."""
        git = self.env.ports.git
        async with self._diff_lock:  # parallel reviewers wait for one read instead of making their own
            snap = await self._snap()
            if snap is None:
                return None, None
            if snap.head is None:
                snap.head = await self._head_sha()  # what the stat and patch below describe
            if snap.stat is None and hasattr(git, "diff_stat"):
                try:  # read-only, so not under the repository lock
                    snap.stat = list(await asyncio.to_thread(git.diff_stat, self.worktree, snap.base))
                except Exception as exc:  # noqa: BLE001 - no filter / no depth measure rather than a failed run
                    log.warning("could not read the diff stat: %s", exc)
            if want_patch and snap.patch is None and hasattr(git, "diff_patch"):
                try:
                    snap.patch = str(await asyncio.to_thread(git.diff_patch, self.worktree, snap.base))
                except Exception as exc:  # noqa: BLE001 - the brief falls back to "inspect with git diff"
                    log.warning("could not read the diff for the review brief: %s", exc)
            return snap.stat, snap.patch

    async def _ensure_phone_shots(self, review_diff: str, step: StepRecord | None = None) -> None:
        """#750: before/after phone shots of the routes the diff touches, for the UI and UX reviewers' brief. Never fails the step."""
        shooter = self.env.ports.phone_shooter
        if shooter is None:
            return
        s = self.env.settings
        unchanged = self._unchanged_coder(step) if step is not None else None
        async with proc_group.work(
            self.record.ticket, self.record.seq, step.id if step is not None else "phone-shots", self.env.project.root,
            self.env.project.home,
        ):  # #1482: the programs of the audit carry the step's mark, and a cancel ends them
            await phone_shots.ensure_shots(
                shooter=shooter, lock=self._phone_lock, worktree=self.worktree, run_dir=self.run_dir, base_sha=self.record.base_sha,
                diff=review_diff, max_routes=s.phone_audit_max_routes, timeout_s=s.phone_audit_timeout_s, event=self._event,
                reshoot_for=unchanged.id if unchanged is not None else None,
            )

    async def _review_diff(self) -> str:
        """`git diff <base>..HEAD` of the worktree for a reviewer's brief; "" when unavailable (no git, no base)."""
        return (await self._step_diff(True))[1] or ""

    async def _diff_stat(self) -> list[tuple[str, int, int]] | None:
        """[(path, added, deleted)] of the run's change; None when unavailable (no git, no base)."""
        return (await self._step_diff(False))[0]

    async def _worktree_state(self) -> WorktreeState | None:
        """The worktree against the run's base with its uncommitted and new files (#1392); None when unavailable (no git,
        no base, a git that cannot tell): the brief then shows the committed diff only."""
        git, base = self.env.ports.git, self.record.base_sha
        if git is None or not base or not hasattr(git, "worktree_state"):
            return None
        try:  # read-only (a snapshot through a temporary index), so not under the repository lock
            return await asyncio.to_thread(git.worktree_state, self.worktree, base)
        except (GitError, OSError) as exc:
            log.warning("could not read the worktree state: %s", exc)
            return None

    def _coder_timeout_s(self) -> int:
        """The time limit of the shortest Coder step of the workflow, in seconds (0 = the workflow has no Coder)."""
        if self.workflow is None:
            return 0
        limits: list[int] = []
        for n in self.workflow.nodes:
            if not isinstance(n, AgentNode):
                continue
            meta = load_agent_meta(self.env.project, n.agent) if n.agent else None
            if resolve_role(n, self.workflow, meta) == "coder":
                limits.append(step_limits(meta, self.record.limits)[1])
        return min(limits, default=0)

    async def _refresh_where_to_look(self) -> None:
        """Rebuild the "Where to look" block of the whole run (issue #249). Never fails the step."""
        git, base, r = self.env.ports.git, self.record.base_sha, self.record
        if git is None or not base:
            return
        try:
            name_status = await asyncio.to_thread(git.changed_name_status, self.worktree, base)
            plan = self._latest_plan()
            coders = [s for s in r.steps if s.role == "coder" and s.node_type == "agent"]
            latest = max((s for s in coders if s.commit), key=lambda s: s.index, default=None)
            file_steps: dict[str, str] = {}
            for s in sorted((s for s in coders if s.commit and s.files.diff), key=lambda s: s.index):  # the latest wins
                patch = await asyncio.to_thread(_read_text, self.paths.step_dir(r.ticket, r.seq, s.id) / s.files.diff, 4_000_000)
                file_steps.update({p: s.id for p in patch_files(patch)})
            r.where_to_look = build_where_to_look(
                plan.files if plan is not None else None, name_status, self.env.settings.shared_files,
                round_notes(coders), latest.id if latest is not None else None, file_steps,
            )
        except Exception as exc:  # noqa: BLE001 - a missing block rather than a failed run
            log.warning("could not build the where-to-look block: %s", exc)
            self._event("info", f"Where to look: could not be built ({exc})")

    async def _phone_audit_result(self, step: StepRecord) -> tuple[str, str, str] | None:
        """#1351: (sha, state, url) of the `phone-audit` check of the commit the Spec review reads; None = no result yet
        (no commit, no GitHub, GitHub failed, or the check does not exist for that commit)."""
        from .. import merge_manager  # late: the merge manager imports the runtime

        hub = self.env.ports.github
        sha = step.reviewed_sha or await self._head_sha()
        if hub is None or not sha:
            return None
        try:
            checks = await asyncio.to_thread(hub.list_checks, sha)
        except Exception as exc:  # noqa: BLE001 - no result is a line in the brief, never a failed review
            log.info("phone-audit check of %s unavailable for the Spec review: %s", sha[:7], exc)
            return None
        found = next((c for c in checks if c.name == merge_manager.PHONE_AUDIT_CHECK), None)
        return (sha, found.state, found.url) if found is not None else None

    async def _head_sha(self) -> str | None:
        git = self.env.ports.git
        if git is None:
            return None
        try:
            return str(await asyncio.to_thread(git.rev_parse, "HEAD", self.worktree))
        except Exception as exc:  # noqa: BLE001 - without it the reviewer is simply re-run next round
            log.warning("could not read HEAD for the review: %s", exc)
            return None

    def _join_after(self, node_id: str) -> JoinNode | None:
        """The join node a reviewer feeds (the first one, if several)."""
        if self.graph is None:
            return None
        for e in self.graph.out.get(node_id, []):
            target = self.graph.nodes.get(e.target)
            if isinstance(target, JoinNode):
                return target
        return None

    async def _kept_approval(self, step: StepRecord, node: AgentNode) -> tuple[StepRecord | None, str]:
        """(the earlier step whose approval stands in this fix round, why the reviewer runs again).

        (None, "") when the reviewer must run for another reason or no approval exists. A reviewer that approved is not run
        again unless the fix touched a file under its own `paths`. A reviewer without `paths` runs again when the fix is
        big or the acceptance criteria changed since its approval (#1580).
        Off for "Rerun reviews" and for a join with `lean_review_rounds` off.
        """
        if self.record.kind == "review":
            return None, ""
        join = self._join_after(step.node_id)
        if join is None or not join.lean_review_rounds:
            return None, ""
        earlier = [s for s in self.record.steps if s.node_id == step.node_id and s.index < step.index]
        if not earlier:
            return None, ""
        last = max(earlier, key=lambda s: s.index)
        approved = (last.status == "succeeded" and last.verdict == "approve") or (
            last.status == "skipped" and last.approved_round is not None
        )
        if not approved:
            return None, ""
        git = self.env.ports.git
        if node.paths:
            if not last.reviewed_sha or git is None:
                return None, ""
            try:
                base = self.record.base_sha
                if last.reviewed_base and base and last.reviewed_base != base:
                    # main was merged in since: only the ticket's own changes count (#1314)
                    then = await asyncio.to_thread(git.diff_stat, self.worktree, last.reviewed_base, last.reviewed_sha)
                    now = await asyncio.to_thread(git.diff_stat, self.worktree, base, "HEAD")
                    own = {name for name, _, _ in then} | {name for name, _, _ in now}
                    moved = await asyncio.to_thread(git.changed_between, self.worktree, last.reviewed_sha, "HEAD")
                    stat = [(name, 0, 0) for name in moved if name in own]
                else:
                    stat = list(await asyncio.to_thread(git.diff_stat, self.worktree, last.reviewed_sha, "HEAD"))
            except Exception as exc:  # noqa: BLE001 - cannot tell what the fix touched: run the reviewer
                log.warning("could not read the fix's diff stat: %s", exc)
                return None, ""
            if any(matches_paths(name, node.paths) for name, _, _ in stat):
                return None, ""
            return last, ""
        rnd = last.approved_round or last.attempt
        if last.reviewed_criteria is not None and self._issue is not None and last.reviewed_criteria != kept_approval.criteria_key(self._issue.body or ""):
            return None, f"the acceptance criteria changed since round {rnd}"
        if last.reviewed_sha and git is not None:
            r = self.record
            try:
                lines = await asyncio.to_thread(
                    kept_approval.lines_since, git, self.worktree, last.reviewed_sha, r.base_branch, r.base_sha,
                )
            except Exception as exc:  # noqa: BLE001 - cannot tell how big the fix is: run the reviewer
                log.warning("could not count the lines of the fix: %s", exc)
                return None, f"the size of the fix since round {rnd} could not be read"
            if lines > kept_approval.REREVIEW_LINES:
                return None, f"{lines} lines changed since round {rnd}"
        return last, ""

    async def _run_agent(self, step: StepRecord, node: AgentNode) -> Outcome:
        gate = self._gates.get(step.id)
        try:
            return await self._run_agent_body(step, node)
        finally:
            if gate is not None:  # skipped, failed or done: the others no longer wait for this one
                gate.leave(step.id)
                self._gates.pop(step.id, None)

    def _record_tip_effort(self, step: StepRecord, record: TipEffortRecord | None) -> None:
        """Issue #1308: keep what the effort tip decided in `run.json`; say it once when it raised the effort."""
        r = self.record
        if record is None or (r.tip_effort is not None and r.tip_effort.model_dump() == record.model_dump()):
            return
        first = r.tip_effort is None
        r.tip_effort = record
        efforts = model_override.EFFORTS
        if first and record.to in efforts and record.from_ in efforts and efforts.index(record.to) > efforts.index(record.from_):
            self._event(
                "tip.effort", f"{step.node_name}: the Coder runs at {record.to} (raised from {record.from_} by the tip)",
                step=step.id, mode=record.mode, **{"from": record.from_, "to": record.to},
            )

    def _record_tip_model(self, step: StepRecord, record: TipModelRecord | None) -> None:
        """Issue #1350: keep what the model tip decided in `run.json` once per run (the first Coder step's record stays,
        so a run that has started keeps its model, even with the tip off, which is recorded as mode "off" and ignored by the
        run page and the dashboard); say it once when it raised the model."""
        r = self.record
        if r.tip_model is not None:
            return
        if record is None:  # the tip was off: pin that too, so turning it on mid-run changes no later Coder step
            r.tip_model = TipModelRecord(mode="off", hard=False, group="easy", from_=step.model, to=step.model, reason="off: unchanged")
            return
        r.tip_model = record
        if record.group == "opus" and not record.own_setting and record.reason.startswith("raised"):
            self._event(
                "tip.model", f"{step.node_name}: the Coder runs on Opus (raised from Sonnet by the tip)",
                step=step.id, mode=record.mode, **{"from": record.from_, "to": record.to},
            )

    def _planner_boost_mode(self, step: StepRecord) -> str:
        """Issue #1382: the stronger Planner's mode for this Planner step, kept for the whole ticket: the run's record, else
        `off` when an earlier Planner step of this run ran without one, else the record of the ticket's newest earlier run
        with one, else the live setting. So a retry, a re-plan and a restart keep their group when the setting changes."""
        r, env = self.record, self.env
        if not r.ticket.isdigit() or not model_override.has_coder_node(env.project, self.workflow):
            return "off"
        ran_without = r.planner_boost is None and any(
            s.role == "planner" and s.node_type == "agent" and s.model and s.index < step.index for s in r.steps
        )
        earlier: PlannerBoostRecord | None = None
        if r.planner_boost is None and not ran_without:
            for seq in sorted((q for q in self.paths.list_seqs(r.ticket) if q < r.seq), reverse=True):
                try:
                    earlier = env.index.load(r.ticket, seq).planner_boost
                except (OSError, ValueError):
                    continue
                if earlier is not None:
                    break
        return model_override.pin_planner_boost(env.settings.planner_boost, r.planner_boost, ran_without, earlier)

    def _record_planner_boost(self, step: StepRecord, record: PlannerBoostRecord | None) -> None:
        """Issue #1382: keep what the stronger Planner decided in `run.json` (the first record of the run stays; it is saved
        before the agent is called); say it once when the Planner was raised."""
        r = self.record
        if record is None or r.planner_boost is not None:
            return
        r.planner_boost = record
        raised = (record.from_.model, record.from_.effort) != (record.to.model, record.to.effort)
        if raised:
            self._event(
                "planner.boost", f"{step.node_name}: the Planner runs on {record.to.model} · {record.to.effort} ({record.reason})",
                step=step.id, mode=record.mode, group=record.group,
                **{"from": record.from_.model_dump(), "to": record.to.model_dump()},
            )

    def _apply_model_changes(self, step: StepRecord) -> None:
        """Issue #832: the owner's changes made since the last Coder step first apply to this step; record them."""
        r = self.record
        for change in model_override.take_pending(self.env.engine, int(r.ticket)):
            change.first_step = step.id
            change.followed_tip = model_override.followed_tip(change.to, r.coder_tip)
            r.model_changes.append(change)
            self._event(
                "model.applied", f"{step.node_name}: the Coder runs on {step.model} · {step.effort or 'default'}",
                step=step.id, first_step=step.id,
            )

    async def _run_agent_body(self, step: StepRecord, node: AgentNode) -> Outcome:
        r, env = self.record, self.env
        assert self.workflow is not None
        meta = load_agent_meta(env.project, node.agent) if node.agent else None
        if node.agent and meta is None:
            raise RunFailure("step_error", f"Agent file {node.agent} not found", step.id)
        role = resolve_role(node, self.workflow, meta)
        step.role = role
        runs_again = ""  # #1580: why a reviewer with an earlier approval runs again
        boost_mode = self._planner_boost_mode(step) if role == "planner" else "off"  # before the model is set
        step.model = node.model or (meta.model if meta else None) or env.settings.default_model
        step.effort = resolve_effort(node.effort, meta, env.settings.default_effort, step.model)  # type: ignore[assignment]
        if boost_mode != "off":  # issue #1382: the stronger Planner
            step.model, step.effort, boost_record = model_override.decide_planner_boost(  # type: ignore[assignment]
                boost_mode, int(r.ticket), step.model, step.effort,
            )
            self._record_planner_boost(step, boost_record)
        if role == "coder":  # issue #832: the ticket's own model and effort win, from this step on
            settings = model_override.pin_tip_model(env.settings, r.tip_model)  # #1350: decided once per run
            step.model, step.effort, tip_record, model_record = model_override.resolve_for_ticket_decision(  # type: ignore[assignment]
                env.engine, int(r.ticket), node.model, node.effort, meta, settings, r.coder_tip,
            )
            self._record_tip_effort(step, tip_record)
            self._record_tip_model(step, model_record)
            self._apply_model_changes(step)
            await self._unfinished_merge(step)
        stat = await self._diff_stat() if node.paths or role == "reviewer" else None
        if node.paths and stat is not None and not any(matches_paths(name, node.paths) for name, _, _ in stat):
            step.summary = f"No changes under {', '.join(node.paths)}"
            self._skipped.add(step.id)
            self._event("info", f"{step.node_name}: {step.summary}", step=step.id)
            return "done"
        if role == "reviewer":
            if self._work_ticket() is not None and autonomous_steps.place_of(node, role) == "gate":
                step.summary = autonomous_steps.AT_THE_GATE  # #1526: this reviewer waits for the umbrella's gate
                self._skipped.add(step.id)
                self._event("info", f"{step.node_name}: {step.summary}", step=step.id)
                return "done"
            panel = review_panel.panel_name(node.agent)
            if panel is not None and (node.run_on or ("panel" if panel in review_panel.PANEL_BY_DEFAULT else "every")) == "panel":
                verdict = review_panel.decide(
                    panel, stat=stat, diff=await self._review_diff(), risk=risk_effective(self.record.risk, self.record.risk_diff).level,
                    labels=self._issue_labels(), run_on=node.run_on,
                )
                if not verdict.run:  # #739: a small low-risk change outside the app does not need this reviewer
                    step.summary = verdict.reason
                    self._skipped.add(step.id)
                    self._event("info", f"{step.node_name}: {step.summary}", step=step.id)
                    return "done"
            kept, runs_again = await self._kept_approval(step, node)
            if kept is not None:
                rnd = kept.approved_round or kept.attempt
                step.summary = f"Approved in round {rnd}"
                step.approved_round = rnd
                step.reviewed_sha = kept.reviewed_sha
                step.reviewed_base = kept.reviewed_base
                step.reviewed_criteria = kept.reviewed_criteria
                self._skipped.add(step.id)
                self._event("info", f"{step.node_name}: {step.summary} (not re-run)", step=step.id)
                return "done"
            step.reviewed_sha = await self._step_head()
            step.reviewed_base = self.record.base_sha
            step.reviewed_criteria = kept_approval.criteria_key(self._issue.body or "") if self._issue is not None else None
            if runs_again:  # #1580: an earlier approval no longer covers the code; the step says why it runs
                runs_again = step.summary = f"Runs again: {runs_again}"
                self._event("info", f"{step.node_name}: {step.summary}", step=step.id)
        reason, findings = self._upstream(step)
        if role == "coder":
            reason, findings = self._with_open_findings(step, reason, findings)
            reason, findings = self._without_plan_findings(reason, findings)
        planner = role == "planner"
        lane = await umbrella_lanes.load(self, role) if role in ("planner", "coder", "reviewer") else None  # #1583
        options, research_left, max_research = self._planner_options(node) if planner else (None, 0, 10)
        plan_path = self.paths.step_dir(r.ticket, r.seq, step.id) / PLAN_MD if planner else None
        review_diff = await self._review_diff() if role == "reviewer" else ""
        if role == "reviewer" and review_diff and phone_audit_mod.is_ui_reviewer(node.agent):
            await self._ensure_phone_shots(review_diff, step)
        if stat is None and (role == "reviewer" or (role == "coder" and reason)):
            stat = await self._diff_stat()
        branch_stat = stat if stat is not None else (await self._diff_stat() if role in ("planner", "coder") else None)
        worktree_state = await self._worktree_state() if role in ("planner", "coder") else None
        stopped = (
            await asyncio.to_thread(stopped_step.facts, r, step, self.paths, self.redactor.text)
            if role in ("planner", "coder") else None
        )
        if stopped is not None and stopped.node_id == node.id:
            self._stopped_before[step.id] = stopped
        parent = next((s for s in self.record.steps if step.parents and s.id == step.parents[0]), None)
        after_failed_check = (
            role == "coder" and bool(reason) and parent is not None and parent.node_type == "check" and parent.outcome == "fail"
        )
        stat_names = [n for n, _, _ in (branch_stat if role == "planner" else stat) or []]
        pack_on = features.is_on(FEATURE_BRAIN_PACK, env.project.home)
        brain_ctx: dict[str, Any] = (
            self._brain_context(
                self._relevance_text(stat_names), role=role, files=self._pack_files(role, stat_names, bool(reason)),
                failure_text=self._failed_check_text(parent) if after_failed_check and parent is not None else "",
            ) if pack_on and role in ("planner", "coder", "reviewer")
            else self._brain_context(self._relevance_text(stat_names))
        )
        curl = role == "reviewer" and node.allow_curl  # read-only web access, honoured only for reviewers
        web = self._web_access(role)  # #709: read-only web access for the repo's allowed hosts (planner and coder)
        tools = tools_for(role, meta, allow_curl=curl, brain=bool(brain_ctx["brain_vault"]), web=web)
        brain_ctx["brain_search"] = bool(brain_ctx["brain_vault"]) and can_search(tools)
        failure_notes = self._failed_check_notes(parent) if after_failed_check and parent is not None and not pack_on else []
        plan_ctx = self._plan_context(role)
        if planner:
            plan_ctx["toggle_unavailable"] = self._planner_block = await self._toggle_block_reason()
            flying = await in_flight.collect(self.env, r)
            self._in_flight = {i.ticket for i in flying}
            issue_text = f"{self._issue.title}\n{self._issue.body}" if self._issue is not None else ""
            plan_ctx["in_flight"] = in_flight.overlapping(flying, issue_text)  # #739: only the tickets that may overlap
            if r.ticket.isdigit():  # #828: what the umbrella inspector told this sub-ticket
                plan_ctx["inspector_notes"] = await asyncio.to_thread(
                    inspector.notes_for_ticket, env.engine, env.index, self.paths, int(r.ticket))
            if wants_api_inventory(issue_text):  # #739: left out when the issue names neither
                plan_ctx["api_inventory"] = await asyncio.to_thread(self._api_inventory_text)
        tip_rules = tip_rules_mod.load(env.engine) if planner else []  # issue #1309: this repo's accepted tip rules only
        if planner:
            r.tip_rule_ids = [x.id for x in tip_rules]  # what this Planner had, for the next post-mortem
        brief_ctx = BriefContext(
            tip_rules=[x.text for x in tip_rules], project=env.project, run=r, run_dir=self.run_dir, workflow=self.workflow, node=node, step=step, role=role,
            agent_body=meta.body if meta else "", issue=self._issue, worktree=self.worktree, reason=reason,
            issue_change=self._step_change.pop(step.id, ""), unfinished_tests=self._earlier_unfinished(step, role),
            lane_section=self._lane_section(role, lane),
            findings=findings, feedback=self._feedback_brief(),
            umbrella_contract_section=(
                await asyncio.to_thread(umbrella_contract.brief_section, env.engine, int(r.ticket)) if role == "coder" and r.ticket.isdigit()
                else await asyncio.to_thread(umbrella_contract.reviewer_section, env.engine, int(r.ticket)) if role == "reviewer" and r.ticket.isdigit()
                else ""),
            planner_options=options, research_left=research_left, max_research=max_research, plan_path=plan_path,
            autonomy=self._autonomy() if planner else 3, plan_md=self._latest_plan_md() if role == "reviewer" else "",
            review_diff=review_diff, previous_findings=self._previous_findings(step) if role == "reviewer" else [],
            ci_failures=await self._ci_failures_text(role),
            flaky_section=(
                await asyncio.to_thread(flaky_section.for_repo, env.project, env.engine) if role in ("coder", "reviewer") else ""
            ),
            coder_answer=self._coder_answer(step) if role == "reviewer" else "",
            failure_notes=failure_notes, branch_stat=branch_stat, worktree_state=worktree_state, stopped=stopped,
            coder_timeout_s=self._coder_timeout_s() if planner else 0,
            test_after_coder=role == "coder" and self._test_check_after(node.id),
            where_to_look=render_markdown(r.where_to_look, markers=False) if role == "reviewer" and r.where_to_look else "",
            stubs=stubs_mod.brief_section(
                stubs_mod.open_for_run(self.env.engine, r.ticket, r.seq),
                stubs_mod.orphaned_for_run(self.env.engine, r.ticket, r.seq),
            ) if role == "reviewer" else "",
            accepted=finding_merge.accepted_lines(r.accepted_findings) if role == "reviewer" else "",
            phone_audit=await self._phone_audit_result(step) if spec_review.is_spec_agent(node.agent) else None,
            web_section=web_access_mod.brief_section(role, web, self.paths.step_dir(r.ticket, r.seq, step.id)),
            autonomous_notes=never_ask.brief_notes(env.engine, int(r.ticket), r.seq) if role in ("planner", "coder") and self._autonomous else "",
            carried_plan=self._carried_plan() if role in ("coder", "reviewer", "planner") else None,
            **plan_ctx, **brain_ctx,
        )
        brief = build_brief(brief_ctx)
        reviewer = role == "reviewer"
        schema = VERDICT_SCHEMA if reviewer else planner_schema(options, max_research) if planner and options else None
        extra: dict[str, Any] = {}
        if planner:
            assert plan_path is not None
            parse: Callable[[dict[str, Any] | None], Any | None] = lambda st: _parse_planner(st, plan_path)  # noqa: E731
            extra = {"retry_note": _plan_retry_note(plan_path)}  # _finish_planner fails the step on a stub
        elif reviewer:
            parse = _parse_verdict
            extra = {"invalid_message": REVIEWER_INVALID}
            if stat is not None:
                diff_files, changed = [n for n, _, _ in stat], sum(a + d for _, a, d in stat)
                trace_file = self.paths.step_dir(r.ticket, r.seq, step.id) / TRACE_JSONL
                extra["depth"] = lambda start: trace_depth(  # noqa: E731
                    trace_file, diff_files, changed, worktree=self.worktree, offset=start,
                )
                # the docs reviewer only comments: in a week 85 second asks brought no finding that had to be fixed
                extra["second_ask"] = review_panel.panel_name(node.agent) != "docs"
        else:
            parse = _parse_planner
        head_before = await self._head_before(role)
        lane_ran = lane is not None and lane.applies
        if lane_ran:  # #1583: a fresh session and a commit for each step of the lane
            assert lane is not None

            async def session(c: BriefContext, k: int) -> tuple[AgentResult, Any | None]:
                later = {"follow_up": True, "own_time": True, "prompt_file": f"prompt-{k + 1}.md", "brain_shown": None} if k else {
                    "brain_shown": self._brain_shown(brain_ctx, failure_notes)}
                return await self._call_agent(
                    step, brief=build_brief(c), role=role, meta=meta, cwd=self.worktree, schema=schema, parse=parse,
                    tools=tools, disallowed=denied_tools_for(role, allow_curl=curl, web=web), **later, **extra,
                )

            result, parsed = await umbrella_lanes.run_steps(self, step, lane, brief_ctx, session), None
        else:
            result, parsed = await self._call_agent(
                step, brief=brief, role=role, meta=meta, cwd=self.worktree, schema=schema, parse=parse,
                tools=tools, disallowed=denied_tools_for(role, allow_curl=curl, web=web),
                brain_shown=self._brain_shown(brain_ctx, failure_notes), **extra,
            )
        step_dir = self.paths.step_dir(r.ticket, r.seq, step.id)
        outcome: Outcome = "done"
        if reviewer and review_diff and phone_audit_mod.is_ui_reviewer(node.agent):
            await self._record_phone_opened(step, review_diff, step_dir)
        if reviewer:
            verdict: VerdictOutput = parsed
            if spec_review.is_spec_agent(node.agent):  # #606: the runtime keeps the table honest (missing rows and shots)
                body = self._issue.body if self._issue is not None else ""
                absent = spec_review.missing_ids(verdict, body)
                if absent:  # #1161: a table that leaves requirements out is the reviewer's to complete, once
                    self._event("info", f"{step.node_name}: asked again for {len(absent)} missing rows ({', '.join(absent[:5])})", step=step.id)
                    try:
                        _, again = await self._call_agent(
                            step, brief=build_brief(replace(brief_ctx, missing_rows=absent)), role=role, meta=meta,
                            cwd=self.worktree, schema=schema, parse=parse, tools=tools,
                            disallowed=denied_tools_for(role, allow_curl=curl, web=web),
                            brain_shown=None, follow_up=True, **extra,
                        )
                    except RunFailure as exc:  # the second ask failed: the rows stay missing and `enforce` reports them
                        if exc.reason not in ("step_error", "killed_outside") and not exc.reason.startswith("limit:"):
                            raise  # a pause, a parked or refused web access: the step stops as it would anyway
                        self._event("warning", f"{step.node_name}: the second ask failed: {exc}", step=step.id)
                        again = None
                    if again is not None:
                        verdict = spec_review.merge_rows(verdict, again, absent, body)
                verdict, missed = await self._pictures_seen(
                    verdict, step, brief_ctx, brief, role=role, meta=meta, schema=schema, parse=parse, tools=tools,
                    curl=curl, web=web, extra=extra,
                )
                verdict = spec_review.enforce(
                    verdict, self._issue.body if self._issue is not None else "",
                    spec_review.built_shots(self.run_dir), self._latest_plan_md(),
                    spec_shots.read_status(self.run_dir, spec_review.SHOTS_DIR), waived=r.shots_waived is not None,
                    layout_gap=layout_spec.has_layout_gap(self._latest_plan_md(), self._issue.body if self._issue is not None else ""),
                    declared=self._declared_stubs(),
                )
                verdict = spec_review.mark_unseen(verdict, self._issue.body if self._issue is not None else "", missed)  # the reason stays
            if (spec_review.is_spec_agent(node.agent) and verdict.verdict == "request_changes"
                    and any(row.stub is not None for row in verdict.spec)
                    and not any(f.severity in ("blocking", "should_fix") for f in verdict.findings)):
                verdict = verdict.model_copy(update={"verdict": "approve"})  # #1243: the stubs were all it asked for
            verdict = verdict.model_copy(update={"verdict": _effective_verdict(verdict)})
            step.verdict = verdict.verdict
            step.findings = _finding_counts(verdict)
            self._save_follow_ups(step, verdict)
            self.redactor.write_text(step_dir / VERDICT_JSON, verdict.model_dump_json(indent=1))
            step.files.verdict = VERDICT_JSON
            self.redactor.write_text(step_dir / OUTPUT_MD, render_verdict_md(verdict))
            step.summary = _verdict_summary(verdict)
            if runs_again:  # #1580: the reason this reviewer ran again stays in front
                step.summary = f"{runs_again} · {step.summary}"
        elif planner:
            outcome = await self._finish_planner(
                step, step_dir, result, parsed, options or ["code"], max_research, brief=brief, role=role, meta=meta,
            )
        else:
            self.redactor.write_text(step_dir / OUTPUT_MD, result.text)
            step.summary = f"{len(self.record.lane_steps)} steps built" if lane_ran else first_line_summary(result.text)
            if result.unfinished_tests:  # #1329
                step.summary = f"{step.summary} · {UNFINISHED_TESTS_SUMMARY}"
            if role == "coder":
                if not lane_ran:  # a lane's handover is the one the loop merged
                    step.handoff = parse_handoff(result.text)  # never raises: a broken block stays plain text
                if self._issue is not None and flaky.is_fix_ticket(self._issue.title, self._issue.body):  # #1518
                    step.flaky_cause = flaky.clean_cause(flaky.parse_cause(result.text), self.redactor.text)
                await asyncio.to_thread(  # every round: a stub the Coder dropped is removed
                    stubs_mod.record, self.env, r.ticket, r.seq, step.id,
                    step.handoff.stubs if step.handoff is not None else [],
                )
                await stubs_mod.validate_declared(self.env, env.ports.github, r.ticket, r.seq)  # issue #651
        step.files.output = OUTPUT_MD
        if is_write_role(role):
            if role == "coder" and not lane_ran:
                await self._require_conflicts_resolved(step)
            if not lane_ran:  # a lane's steps were committed one by one
                await self._commit_step(step, step_dir, head_before)
            if role == "coder":
                await self._refresh_where_to_look()
            git, base = env.ports.git, r.base_sha
            if (
                git is not None and base and self.graph is not None
                and any(e.outcome == "no_changes" for e in self.graph.out.get(node.id, []))
                and not await self._git(git.has_diff, self.worktree, base)
            ):
                step.summary = step.summary or "No changes"
                outcome = "no_changes"
        return outcome

    def _lane_section(self, role: str, lane: "umbrella_lanes.Lane | None") -> str:
        """#1583: the brief's section about the steps of a lane's ticket (a Coder session gets its own, built per session)."""
        if lane is None:
            return ""
        if role == "planner":
            return umbrella_lanes.section([LaneStep(n=p.n, title=p.title) for p in lane.parts], self.run_dir, "planner")
        if role == "coder" and lane.applies:
            return ""
        return umbrella_lanes.section(lane.steps, self.run_dir, role)

    async def _pictures_seen(
        self, verdict: VerdictOutput, step: StepRecord, brief_ctx: BriefContext, brief: Brief, *, role: str, meta: Any,
        schema: Any, parse: Any, tools: Any, curl: bool, web: Any, extra: dict[str, Any],
    ) -> tuple[VerdictOutput, list[str]]:
        """#1303: a Spec review of a design ticket must have seen a picture of every screen the ticket owns (attached to
        the request or opened with Read). One that missed a screen is asked again, once; if it still did not see it, the
        rows about that screen are `cant_verify`, never `met`, and the review does not approve."""
        pics, _, _ = spec_pictures(brief_ctx)
        if not pics:
            return verdict, []
        body = self._issue.body if self._issue is not None else ""
        step_dir = self.paths.step_dir(self.record.ticket, self.record.seq, step.id)
        wanted = {x for p in pics for x in p["paths"]}
        attached = {str(p) for p in brief.images} if getattr(self.env.ports.agents, "supports_images", False) else set()

        def unseen() -> list[str]:
            return spec_review.unseen_screens(pics, attached | spec_review.opened_paths(step_dir / TRACE_JSONL, wanted))

        missed = unseen()
        if missed:
            self._event("info", f"{step.node_name}: saw no picture of {', '.join(missed[:5])}; asked again", step=step.id)
            try:
                _, again = await self._call_agent(
                    step, brief=build_brief(replace(brief_ctx, missing_pictures=missed)), role=role, meta=meta,
                    cwd=self.worktree, schema=schema, parse=parse, tools=tools,
                    disallowed=denied_tools_for(role, allow_curl=curl, web=web), brain_shown=None, follow_up=True, **extra,
                )
            except RunFailure as exc:  # the second ask failed: the screens stay unseen and their rows `cant_verify`
                if exc.reason not in ("step_error", "killed_outside") and not exc.reason.startswith("limit:"):
                    raise
                self._event("warning", f"{step.node_name}: the second ask failed: {exc}", step=step.id)
                again = None
            if again is not None:
                verdict = again.model_copy(update={"spec": [
                    *again.spec, *(r for r in verdict.spec if not any(spec_review.same_row(r, a, body) for a in again.spec)),
                ]})
            missed = unseen()
        return spec_review.mark_unseen(verdict, body, missed), missed

    async def _finish_planner(
        self, step: StepRecord, step_dir: Path, result: AgentResult, parsed: PlannerOutput | None,
        options: list[str], max_research: int, *, brief: Brief | None = None, role: AgentRole = "planner",
        meta: AgentMeta | None = None,
    ) -> Outcome:
        """Planner output: plan_md to output.md, the object to planner.json, the risk everywhere, `next` as outcome."""
        if parsed is None:
            plan, source = fallback_plan(step_dir / PLAN_MD, result.text)
            self._event("info", f"{step.node_name} returned no valid structured result; using {source} as the plan")
            if plan is None:
                raise RunFailure("invalid_output", PLANNER_INVALID, step.id)
        else:
            plan, note = normalize_planner(
                parsed, options, max_research, autonomy=self._autonomy(), answered=self._answered_question_ids(),
                asked_before=self._asked_before(),
                ticket_open=[t for t in self._ticket_questions() if t.pending] if "ask" in options else (),
            )
            if note:
                self._event("warning" if note == ASK_WITHOUT_QUESTIONS else "info", f"{step.node_name}: {note}")
            if dropped := len(parsed.decisions) - len(normalize_decisions(parsed.decisions)):
                self._event("warning", f"{step.node_name}: {dropped} decision(s) of the plan were dropped")
            if plan.next == "ask" and brief is not None:
                plan = await self._repair_questions(step, plan, result, brief, role, meta)
            plan = apply_override(
                plan, toggle_mode(self._issue_labels()), explorer.repo_name(self.env.project), self.record.ticket,
                self._issue.title if self._issue is not None else "",
            )
        if self._planner_block is _UNSET:  # a planner step resumed without its brief: read it now
            self._planner_block = await self._toggle_block_reason()
        blocked, self._planner_block = self._planner_block, _UNSET  # the brief of this step read it: not again (#780)
        if blocked and plan.toggle is not None:  # no toggle until the service is connected (issue #180)
            plan = apply_override(plan, "no", explorer.repo_name(self.env.project), self.record.ticket, "")
            self._event("info", f"{step.node_name}: no feature toggle, {blocked}")
        overlaps = self._valid_overlaps(plan)
        plan = plan.model_copy(update={"overlaps": overlaps, "plan_md": _with_overlaps(plan.plan_md, overlaps)})
        self.record.overlaps = overlaps
        plan = self._flag_plan_gaps(step, plan)
        plan = self._keep_earlier_decisions(plan)
        plan = self._keep_earlier_contracts(plan)
        plan = await self._apply_contract_risk(step, plan)
        plan = self._settle(step, plan, options)
        self.redactor.write_text(step_dir / OUTPUT_MD, plan.plan_md)
        self.redactor.write_text(step_dir / PLANNER_JSON, plan.model_dump_json(indent=1))
        step.files.planner = PLANNER_JSON
        self.redactor.write_text(  # issue #621: the decisions, fixed for the Coder
            step_dir / DECISIONS_JSON, json.dumps([d.model_dump() for d in plan.decisions], indent=1),
        )
        for c in plan.contracts:  # issue #624: the contract fragments, for the Coder to commit
            self.redactor.write_text(step_dir / CONTRACT_DIR / f"{c.format}.yaml", c.content)
        step.summary = first_line_summary(plan.plan_md)
        step.risk = plan.risk
        self.record.risk = plan.risk
        self.record.coder_tip = plan.coder_tip  # issue #827: advice only, replaced by a re-plan
        self.record.migration = plan.migration
        await self._apply_labels(lambda held: on_risk(held, plan.risk.level))
        self._note_plan_hosts(step, plan.plan_md)
        return _PLANNER_OUTCOMES[plan.next]

    async def _repair_questions(
        self, step: StepRecord, plan: PlannerOutput, result: AgentResult, brief: Brief, role: AgentRole, meta: AgentMeta | None,
    ) -> PlannerOutput:
        """The one repair, then (#1473) a question whose facts are still not in it loses its try to convince (never its pick)."""
        fixed = await self._repair_questions_once(step, plan, result, brief, role, meta)
        return fixed.model_copy(update={"questions": question_shape.drop_unproven(fixed.questions)})

    async def _repair_questions_once(
        self, step: StepRecord, plan: PlannerOutput, result: AgentResult, brief: Brief, role: AgentRole, meta: AgentMeta | None,
    ) -> PlannerOutput:
        """The one repair of the questions' shape (issue #1474): when a question has a missing or too long part, the
        Planner's own session is asked once to rewrite them (questions only: it cannot change the plan, the decisions or the
        contracts). Whatever goes wrong, the first questions are shown: a waiting ticket is better than a failed one."""
        found = question_shape.bad(plan.questions)
        if not found:
            return plan
        if not result.session_id:
            self._event("info", f"{step.node_name}: {len(found)} question(s) are not in the right shape; no session to repair them", step=step.id)
            return plan
        self._event("info", f"{step.node_name}: {len(found)} question(s) are not in the right shape; asked once to repair them", step=step.id)
        ask = replace(brief, prompt=question_shape.repair_prompt(plan.questions, found), sections=[], shared_len=0, images=[])
        try:
            _, fixed = await self._call_agent(
                step, brief=ask, role=role, meta=meta, cwd=self.worktree, schema=QUESTIONS_REPAIR_SCHEMA,
                parse=parse_questions, tools=[], disallowed=denied_tools_for(role), brain_shown=None, follow_up=True,
                resume=result.session_id, prompt_file=QUESTIONS_PROMPT_MD, caps=(4, 300, float("inf")),
            )
        except RunFailure as exc:  # a failed repair keeps the first questions; a pause or a refused host still stops the step
            if exc.reason not in ("step_error", "invalid_output", "killed_outside") and not exc.reason.startswith("limit:"):
                raise
            self._event("warning", f"{step.node_name}: the repair of the questions failed: {exc}", step=step.id)
            return plan
        if not fixed:
            self._event("warning", f"{step.node_name}: the repair of the questions was not usable; they are shown as they are", step=step.id)
            return plan
        merged = question_shape.merge_repair(plan.questions, fixed)
        left = question_shape.bad(merged)
        if left:
            self._event("warning", f"{step.node_name}: {len(left)} question(s) still are not in the right shape; shown as they are", step=step.id)
        return plan.model_copy(update={"questions": merged})

    def _autonomy(self) -> int:
        """The autonomy level of this ticket for the Planner step now (issue #622): its own, else the board's, else 3.
        Read per step, so a change applies to the next Planner step and not to one that is running."""
        r = self.record
        if not r.ticket.isdigit():
            return autonomy_mod.get_default(self.env.engine, r.workflow_id)
        return autonomy_mod.effective(self.env.engine, int(r.ticket), r.workflow_id)

    def _answered_reviews(self) -> list[StepReview]:
        return [
            s.review for s in self.record.steps
            if s.review is not None and s.review.kind == "questions" and s.review.answered_at
        ]

    def _ticket_questions(self) -> list[ticket_questions.TicketQuestion]:
        """The ticket's open questions (issue #1128), with the owner's replies of this run laid over them."""
        body = self._issue.body if self._issue is not None else ""
        return ticket_questions.resolve(ticket_questions.parse(body or ""), self._answered_reviews())

    def _settle(self, step: StepRecord, plan: PlannerOutput, options: list[str]) -> PlannerOutput:
        """Record how every decision was made (issue #1128). A ticket question no step can ask is decided by the Planner."""
        tickets = self._ticket_questions()
        cannot_ask = "ask" not in options
        stuck = [t for t in tickets if t.pending] if cannot_ask else []
        if stuck:
            self._event(
                "warning",
                f"{step.node_name}: {len(stuck)} open question(s) of the ticket are decided by the Planner, "
                f"{ticket_questions.CANNOT_ASK_NOTE}",
                step=step.id,
            )
        decisions = ticket_questions.settle(
            plan.decisions, tickets, self._answered_reviews(), cannot_ask=cannot_ask, now=now_iso(),
        )
        return plan.model_copy(update={"decisions": decisions})

    def _answered_question_ids(self) -> frozenset[str]:
        """Ids and texts of the questions the owner already answered in this run (autonomy 1 and 2 do not ask them again)."""
        return frozenset(
            x for rv in self._answered_reviews() for q in rv.question_items for x in (q.id, q.question, q.about) if x
        )

    def _asked_before(self) -> bool:
        """The owner already answered a round of questions in this run."""
        return bool(self._answered_reviews())

    def _keep_earlier_decisions(self, plan: PlannerOutput) -> PlannerOutput:
        """A re-plan that returns no decisions keeps the earlier plan's (issue #621); otherwise the new list stands."""
        if plan.decisions:
            return plan
        planners = [s for s in self.record.steps if s.role == "planner" and s.node_type == "agent" and s.status == "succeeded"]
        earlier = self._planner_output(max(planners, key=lambda s: s.index)) if planners else None
        if earlier is None or not earlier.decisions:
            return plan
        return plan.model_copy(update={"decisions": earlier.decisions})

    def _keep_earlier_contracts(self, plan: PlannerOutput) -> PlannerOutput:
        """A re-plan that returns no contract fragments keeps the earlier plan's (issue #624)."""
        if plan.contracts:
            return plan
        earlier = self._latest_plan()
        return plan.model_copy(update={"contracts": earlier.contracts}) if earlier is not None and earlier.contracts else plan

    def _api_inventory_text(self) -> str:
        """The repo's current API and conventions at the base commit, as Markdown ("" when it has none). Cached per sha."""
        try:
            inv = api_inventory.build_inventory(self.worktree, self.record.base_sha or "", self.env.project.root)
        except OSError as exc:
            self._event("warning", f"API inventory unavailable: {exc}")
            return ""
        return api_inventory.render(inv)

    async def _apply_contract_risk(self, step: StepRecord, plan: PlannerOutput) -> PlannerOutput:
        """A fragment that removes or changes an existing route, field or message is a `high` risk decision listing the
        callers in the repo (issue #624), unless the Planner already made one that names it. The risk becomes `high`."""
        if not plan.contracts:
            return plan
        inv = await asyncio.to_thread(api_inventory.build_inventory, self.worktree, self.record.base_sha or "", self.env.project.root)
        items = await asyncio.to_thread(contract_diff.analyse, self.worktree, inv, plan.contracts)
        if not items:
            return plan
        named = " ".join(f"{d.title} {d.choice} {d.reason}" for d in plan.decisions if d.risk == "high")
        fresh = [b for b in items if b.target not in named]
        decisions = list(plan.decisions)
        if fresh:
            title, choice, reason = contract_diff.decision_for(fresh)
            decisions.append(Decision(
                id=f"d{len(decisions) + 1}", title=title, choice=choice, reason=reason, risk="high", reversible=False,
                kind="technical",
            ))
        risk = plan.risk if plan.risk.level == "high" else plan.risk.model_copy(update={
            "level": "high", "note": ("Breaking API change: " + "; ".join(b.what for b in items))[:300],
        })
        self._event("info", f"{step.node_name}: the contract breaks the existing API ({len(items)}); risk is high", step=step.id)
        return plan.model_copy(update={"decisions": decisions, "risk": risk})

    def planned_contracts(self) -> list[Any]:
        """The contract fragments of the latest successful plan (empty: the ticket has no API change)."""
        plan = self._latest_plan()
        return list(plan.contracts) if plan is not None else []

    def _latest_plan(self) -> PlannerOutput | None:
        """The latest successful plan: this run's own, else the one of the earlier run a send-back continues."""
        src = self._plan_source()
        return self._planner_output(src[1], src[0]) if src is not None else None

    _carried_src: Any = "unset"

    def _plan_source(self) -> tuple[int, StepRecord] | None:
        """(run seq, step) of the latest successful Planner step. A run with its own Planner step uses it; a run
        without one (a send-back run starts at the Coder) takes the newest earlier run of the ticket on the same
        branch that has one (#1161)."""
        own = [s for s in self.record.steps if s.role == "planner" and s.node_type == "agent" and s.status == "succeeded"]
        if own:
            return self.record.seq, max(own, key=lambda s: s.index)
        if self._carried_src != "unset":
            return self._carried_src
        found: tuple[int, StepRecord] | None = None
        for seq in sorted((q for q in self.paths.list_seqs(self.record.ticket) if q < self.record.seq), reverse=True):
            try:
                earlier = self.env.index.load(self.record.ticket, seq)
            except (OSError, ValueError):
                continue
            if earlier.branch != self.record.branch:
                continue
            planners = [s for s in earlier.steps if s.role == "planner" and s.node_type == "agent" and s.status == "succeeded"]
            if planners:
                found = (seq, max(planners, key=lambda s: s.index))
                break
        self._carried_src = found
        return found

    def _carried_plan(self) -> tuple[int, str] | None:
        """(source run seq, plan text) when the plan comes from an earlier run, else None."""
        src = self._plan_source()
        if src is None or src[0] == self.record.seq:
            return None
        plan = self._planner_output(src[1], src[0])
        return (src[0], plan.plan_md) if plan is not None and plan.plan_md.strip() else None

    def _flag_plan_gaps(self, step: StepRecord, plan: PlannerOutput) -> PlannerOutput:
        """A design ticket's plan must list an e2e test per owned transition (#531) and a screenshot test per owned
        `verify: screenshot` requirement (#606): name the ones it lacks in a `## Plan gaps` section the Coder and the
        reviewers read, and warn."""
        from . import design_wiring
        from .design_state import DESIGN_MARKER_RE

        body = self._issue.body if self._issue is not None else ""
        m = DESIGN_MARKER_RE.search(body or "")
        ids = design_wiring.owned_flow_ids(body)
        owned = [f for f in design_wiring.load_map(self.worktree, m.group(1)) if f.id in ids] if m is not None and ids else []
        gaps = design_wiring.plan_gaps(plan.plan_md, owned)
        for f in gaps:
            self._event("warning", f"{step.node_name}: no e2e test planned for the transition {f.id}")
        shot_gaps = spec_review.plan_gaps(plan.plan_md, spec_review.parse_requirements(body)) if m is not None else []
        for q in shot_gaps:
            self._event("warning", f"{step.node_name}: no screenshot test planned for the requirement {q.id}")
        if not gaps and not shot_gaps and (m is None or not ids):
            return plan
        return plan.model_copy(update={"plan_md": design_wiring.with_plan_gaps(
            plan.plan_md, gaps, [spec_review.gap_line(q) for q in shot_gaps],
        )})

    def _valid_overlaps(self, plan: PlannerOutput) -> list[Overlap]:
        """The planner's overlaps that name a ticket it was shown as in flight (never this ticket), one per ticket."""
        own = self.record.issue.number if self.record.issue is not None else None
        out: dict[int, Overlap] = {}
        for o in plan.overlaps:
            if o.ticket == own or o.ticket not in self._in_flight:
                continue
            if o.ticket not in out or o.kind == "same_change":
                out[o.ticket] = o
        return list(out.values())[: in_flight.IN_FLIGHT_CAP]

    # ---- step: research --------------------------------------------------------------------

    async def _toggle_block_reason(self) -> str | None:
        """Why this repo's tickets get no toggle yet (its toggle service is not connected), else None."""
        src = toggles_setup.Sources(self.env.project, self.env.engine, self.env.index, self.env.ports.github)
        return await asyncio.to_thread(toggles_setup.planner_block_reason, src)

    def _issue_labels(self) -> list[str]:
        if self._issue is not None:
            return list(self._issue.labels)
        return self._cached_labels() if self.record.issue is not None else []

    INSPECTOR_ANY = "*"  # `_node_change` key: the next agent step, whichever node it is

    def _sync_inspector_notes(self) -> None:
        text = "\n\n".join(f"### From the umbrella inspector\n\n{t}" for t in self._inspector_notes.values())
        if text:
            self._node_change[self.INSPECTOR_ANY] = text
        else:
            self._node_change.pop(self.INSPECTOR_ANY, None)

    def inject_note(self, note_id: str, text: str) -> None:
        """#828: a note of the umbrella inspector goes into the prompt of the next agent step (`_node_change`)."""
        self._inspector_notes[note_id] = text
        self._sync_inspector_notes()

    def drop_note(self, note_id: str) -> None:
        """Undo of a note: it is not read by the next step any more."""
        self._inspector_notes.pop(note_id, None)
        self._sync_inspector_notes()

    def _plan_context(self, role: str) -> dict[str, Any]:
        """BriefContext fields from the plan (issue #120): the form's toggle override for the planner, the latest
        plan's toggle and migration flag for the Coder and the reviewers."""
        plan = self._latest_plan()
        if role == "planner":
            return {
                "toggle_mode": toggle_mode(self._issue_labels()), "decisions": plan.decisions if plan else [],
                "ticket_questions": self._ticket_questions(),
            }
        if role not in ("coder", "reviewer"):
            return {}
        net = {"net_section": self._net_section(role)}
        if plan is None:
            return net
        return {
            **net, "decisions": plan.decisions, "contracts": plan.contracts,
            "toggle": (plan.toggle.name, plan.toggle.reason) if plan.toggle else None,
            "migration": plan.migration, "migration_reason": plan.migration_reason,
            "plan_files": list(plan.files or []),
        }

    def _web_access(self, role: str) -> web_access_mod.WebAccess | None:
        """#709: the repo's `web_access` policy when it covers `role` (planner, coder), else None. A bad block is none."""
        try:
            return web_access_mod.load_web_access(self.env.project.config).for_role(role)
        except web_access_mod.WebAccessError:
            return None

    def _net_section(self, role: str) -> str:
        """#693: the safety net rules for the Coder and the behavior-change notes for the reviewers ("" without a net)."""
        from ..net_config import NetConfigError, load_net_config

        try:
            folder = load_net_config(self.env.project.config).folder
        except NetConfigError:
            return ""
        number = self.record.issue.number if self.record.issue else int(self.record.ticket)
        return net_check.brief_section(role, self.worktree / folder, folder, number, self.record.net_frozen)

    def _latest_plan_md(self) -> str:
        """The latest successful plan's Markdown ("" when there is none)."""
        plan = self._latest_plan()
        return plan.plan_md if plan is not None else ""

    def _planner_output(self, step: StepRecord | None, seq: int | None = None) -> PlannerOutput | None:
        if step is None or not step.files.planner:
            return None
        try:
            raw = (self.paths.step_dir(self.record.ticket, self.record.seq if seq is None else seq, step.id) / step.files.planner).read_text(
                encoding="utf-8"
            )
            return PlannerOutput.model_validate_json(raw)
        except (OSError, ValueError):
            return None

    def _parent_step(self, step: StepRecord) -> StepRecord | None:
        by_id = {s.id: s for s in self.record.steps}
        return by_id.get(step.parents[0]) if step.parents else None

    async def _run_research(self, step: StepRecord, node: ResearchNode) -> Outcome:
        r, env = self.record, self.env
        meta = load_agent_meta(env.project, node.agent) if node.agent else None
        if node.agent and meta is None:
            raise RunFailure("step_error", f"Agent file {node.agent} not found", step.id)
        step.role = "researcher"
        # the node's own model/effort, else the persona file's, else the settings default (as for agent nodes)
        step.model = node.model or (meta.model if meta else None) or env.settings.default_model
        step.effort = resolve_effort(node.effort, meta, env.settings.default_effort, step.model)  # type: ignore[assignment]
        planner = self._planner_output(self._parent_step(step))
        questions = [q.strip() for q in (planner.research_questions if planner else []) if q.strip()][: node.max_agents]
        if not questions:
            step.summary = "No research questions"
            return "done"
        step.agents = [
            ResearchAgentRecord(
                index=i, question=q, status="pending", model=step.model, effort=step.effort, dir=research_agent_dir(i),
            )
            for i, q in enumerate(questions, 1)
        ]
        step_dir = self.paths.step_dir(r.ticket, r.seq, step.id)
        self._save(step)
        outcomes = await asyncio.gather(*(self._research_one(step, node, meta, a, questions) for a in step.agents))
        if self._usage_failure is not None:
            raise self._usage_failure
        items = [ResearchItem(index=a.index, question=a.question, finding=f) for a, f in zip(step.agents, outcomes)]
        self.redactor.write_text(step_dir / OUTPUT_MD, render_research_md(items))
        self.redactor.write_text(step_dir / RESEARCH_JSON, json.dumps([i.model_dump(mode="json") for i in items], indent=1))
        step.files.output, step.files.research = OUTPUT_MD, RESEARCH_JSON
        answered = [i for i in items if i.finding is not None]
        if not answered:
            step.summary = f"0 of {len(items)} answered"
            raise RunFailure("step_error", "All research agents failed", step.id)
        sources = sum(len(i.finding.sources) for i in answered if i.finding)
        step.summary = f"{len(answered)} of {len(items)} answered · {sources} sources"
        return "done"

    async def _research_one(
        self, step: StepRecord, node: ResearchNode, meta: AgentMeta | None, agent: ResearchAgentRecord,
        questions: list[str],
    ) -> ResearchFinding | None:
        """One research sub-agent; a failure marks only this agent (None), cancellation propagates."""
        r, env = self.record, self.env
        t0 = time.monotonic()
        agent.status, agent.started_at = "running", now_iso()
        self._save(step)
        finding: ResearchFinding | None = None
        try:
            brain_ctx: dict[str, Any] = self._brain_context(self._relevance_text([agent.question]))
            has_brain = bool(brain_ctx["brain_vault"])
            brain_ctx["brain_search"] = has_brain
            brief = build_research_brief(ResearchBriefContext(
                project=env.project, run=r, run_dir=self.run_dir, node_name=step.node_name, step=step,
                question=agent.question, index=agent.index, siblings=list(questions), issue=self._issue,
                agent_body=meta.body if meta else "", allow_curl=node.allow_curl, **brain_ctx,
            ))
            result, finding = await self._call_agent(
                step, brief=brief, role="researcher", meta=meta, cwd=self.worktree, schema=RESEARCH_SCHEMA,
                parse=_parse_research, agent=agent, tools=research_tools(node.allow_curl, brain=has_brain, web=self._web_access("researcher")),
                disallowed=denied_tools_for("researcher", allow_curl=node.allow_curl, web=self._web_access("researcher")),
                brain_shown=self._brain_shown(brain_ctx),
            )
            step_dir = self.paths.step_dir(r.ticket, r.seq, step.id) / agent.dir
            if finding is None:
                agent.error = "The agent did not return a valid structured result"
                agent.status = "failed"
                self.redactor.write_text(step_dir / OUTPUT_MD, result.text)
            else:
                self.redactor.write_text(step_dir / OUTPUT_MD, finding.answer_md)
                agent.summary = first_line_summary(finding.answer_md)
                agent.sources = len(finding.sources)
                agent.status = "succeeded"
        except asyncio.CancelledError:
            agent.status = "cancelled"
            raise
        except RunFailure as f:
            if f.reason == "usage_limit":  # the research step pauses with the run (`_run_research` raises it)
                agent.status, self._usage_failure = "cancelled", self._usage_failure or f
            else:
                agent.status, agent.error = "failed", f.message
        except Exception as exc:  # one broken agent must not take the swarm down
            log.exception("research agent %s of step %s crashed", agent.index, step.id)
            agent.status, agent.error = "failed", f"{type(exc).__name__}: {exc}"
        finally:
            agent.finished_at = now_iso()
            agent.duration_ms = int((time.monotonic() - t0) * 1000)
            self._save(step)
        return finding if agent.status == "succeeded" else None

    # ---- step: user review -----------------------------------------------------------------

    async def _run_review(self, step: StepRecord, node: ReviewNode) -> Outcome:
        """Reach a User review: write what is asked, post the issue comment, wait (no traversal)."""
        r = self.record
        parent = self._parent_step(step)
        planner = self._planner_output(parent) if parent is not None and parent.outcome == "ask" else None
        if planner is not None and parent is not None and parent.role == "planner":
            kind = "questions"
        elif parent is not None and parent.role == "coder" and parent.outcome == "no_changes":
            kind = "verify"
        else:
            kind = "approval"
        source_text: str | None = None
        if parent is not None:
            try:
                source_text = (self.paths.step_dir(r.ticket, r.seq, parent.id) / OUTPUT_MD).read_text(encoding="utf-8")
            except OSError:
                source_text = parent.summary or None
        review = StepReview(
            kind=kind, questions=[q.question for q in planner.questions] if planner and kind == "questions" else [],  # type: ignore[arg-type]
            question_items=list(planner.questions) if planner and kind == "questions" else [],
            source_step=parent.id if parent else None, instructions=node.instructions,
        )
        if kind == "questions" and self.env.settings.answer_first:  # #1473: answer first; the round is copied when the wait starts
            review.picks = blind_pick.start_round(review, now_iso())
        if kind == "approval":  # #713: the hosts the plan asked for, answered with the plan
            review.web_hosts = [q.model_copy() for q in web_req.open_requests(r) if q.source == "plan"]
        await self._wait_for_answer(step, review, render_review_md(review, source_text))
        return "answered"

    async def _run_studio(self, step: StepRecord, node: StudioNode) -> Outcome:
        """Design studio (docs/design-studio.md): lay out `design/` and park, like a User review. The studio page acts
        on the parked run (jobs, budget); "Close design" ends it through `close_review`."""
        r = self.record
        ensure_design_dirs(self.paths.design_dir(r.ticket, r.seq))
        review = StepReview(kind="studio", instructions=node.instructions)
        content = "# Design studio\n\nThis run is parked in the design studio.\n"
        if node.instructions:
            content += f"\n{node.instructions}\n"
        await self._wait_for_answer(step, review, content)
        return "answered"

    async def _run_net(self, step: StepRecord, node: NetNode) -> Outcome:
        """Safety net (docs/safety-net.md): the umbrella parks here while the net is surveyed and built; the net page
        (`/r/<repo>/net/<issue>`) acts on it."""
        review = StepReview(kind="net", instructions=node.instructions)
        content = "# Safety net\n\nThis umbrella is parked at the safety net.\n"
        if node.instructions:
            content += f"\n{node.instructions}\n"
        await self._wait_for_answer(step, review, content)
        return "answered"

    async def _wait_for_answer(self, step: StepRecord, review: StepReview, content: str) -> None:
        """Park `step` as a waiting User review: output.md, the GitHub comment, review.json, the needs-input label."""
        r, env = self.record, self.env
        step_dir = self.paths.step_dir(r.ticket, r.seq, step.id)
        self.redactor.write_text(step_dir / OUTPUT_MD, content)
        step.files.output = OUTPUT_MD
        step.files.review = REVIEW_JSON
        step.review = review
        step.summary = "Waiting for your answer"
        if self._autonomous:  # docs/autonomous-umbrella.md: nobody is asked, the answer is stored at once
            self._answer_at_once(step, review)
            return
        gh = env.ports.github
        if gh is not None and r.issue is not None and r.kind != "explore" and review.kind not in ("studio", "net", "web_access"):  # no reply thread
            posted_at = now_iso()
            try:
                posted = await asyncio.to_thread(
                    gh.create_comment, r.issue.number, render_review_comment(r, step, content)
                )
                if review.kind not in ("more_time", "text_changed"):  # #1405: a reply on GitHub never gives a step more time; text_changed is answered in mifal
                    review.comment_id = posted
                    review.comment_at = posted_at
            except GitHubError as exc:
                self._event("error", f"Could not post the review comment: {exc}")
        self.redactor.write_text(step_dir / REVIEW_JSON, review.model_dump_json(indent=1))
        step.status = "waiting"
        r.waiting_step = r.waiting_step or step.id
        self._event("info", f"{step.node_name} waits for an answer", step=step.id, kind=review.kind)
        await self._apply_labels(lambda held: on_wait(held))
        self._save(step)

    @property
    def _autonomous(self) -> bool:
        """The run belongs to an autonomous umbrella. Only a yes is kept (#1563): the ticket's `parent` can be empty for a
        while at the start of a run, and a no read then must not stay for the whole run."""
        if self._autonomous_cache is not True:
            self._autonomous_cache = True if never_ask.applies(self.env.engine, self.record) else None
        return self._autonomous_cache is True

    def _answer_at_once(self, step: StepRecord, review: StepReview) -> None:
        """Never ask (`runtime/never_ask.py`): the table answers like a person, the answer and its reason go to the log, the
        step waits `answered` and the walk finishes it (`_finish_answered`). No comment, no label, no parked run."""
        r = self.record
        answer = never_ask.decide(review, r)
        number = int(r.ticket)
        if answer.set_aside:
            self._event("info", f"{step.node_name}: {answer.text}", step=step.id, kind=review.kind)
            raise RunFailure("set_aside", f"{step.node_name} needs a person: {answer.text}", step.id)
        never_ask.store(review, answer)
        step.status = "waiting"
        self.redactor.write_text(self.paths.step_dir(r.ticket, r.seq, step.id) / REVIEW_JSON, review.model_dump_json(indent=1))
        self._event("info", f"{step.node_name} was answered by mifal (autonomous umbrella): {answer.text}", step=step.id, kind=review.kind)
        never_ask.log_row(self.env, number, "decided", f"#{number} {step.node_name} ({review.kind}): {answer.text}")
        self._save(step)

    async def _answer_autonomous_waits(self) -> None:
        """A review answered at once while the run walks: finish it now, so the walk goes on in the same slot."""
        if self._autonomous and any(s.status == "waiting" and s.review is not None and s.review.answered_at for s in self.record.steps):
            try:
                await self._finish_answered()
            except RunFailure as f:
                self._abort_run(f)

    async def _unfinished_merge(self, step: StepRecord) -> None:
        """After a restart the Coder's merge task is gone, but the merge in the worktree is not: say it again."""
        r, git = self.record, self.env.ports.git
        if (git is None or not r.main_merges or not r.base_branch or self._step_change.get(step.id)
                or (r.feedback is not None and r.feedback.kind == "conflict") or not self.worktree.exists()):
            return
        try:
            left = await self._git(git.unmerged_files, self.worktree) if await self._git(git.merging, self.worktree) else []
            behind = await self._git(git.behind_commits, r.main_merges[-1], "HEAD", self.worktree) if left else []
        except RunFailure as exc:
            log.info("could not look for an unfinished merge: %s", exc)
            return
        if left:
            self._step_change[step.id] = self._merge_main_task(r.base_branch, behind, left, [], [])

    async def _require_conflicts_resolved(self, step: StepRecord) -> None:
        """Never commit (and so push) a merge that still has conflict markers: in a conflict run, and in any run whose
        worktree has a merge that is not finished (`_main_conflict_first`, `_stale_branch`)."""
        fb, git = self.record.feedback, self.env.ports.git
        if git is None or ((fb is None or fb.kind != "conflict") and not await self._git(git.merging, self.worktree)):
            return
        left = await self._git(git.unresolved_conflicts, self.worktree)
        if left:
            raise RunFailure(
                "invalid_output", "Merge conflicts are not resolved in: " + ", ".join(left[:10]), step.id
            )

    async def _head_before(self, role: str) -> str | None:
        """HEAD before an agent step that may change code; None when unreadable (no git, unborn HEAD)."""
        git = self.env.ports.git
        if git is None or not is_write_role(role):
            return None
        try:
            return await asyncio.to_thread(git.rev_parse, "HEAD", self.worktree)
        except GitError:
            return None

    def _commit_message(self, step: StepRecord, lane_step: tuple[int, int, str] | None = None) -> str:
        """The ticket's title as the subject; the step, and for a Coder the round, in the body. A lane's step (#1583) names
        itself in the subject."""
        issue = self.record.issue
        assert issue is not None
        detail = f"{step.node_name}, step {step.index:02d}"
        if lane_step is not None:
            total, n, title = lane_step
            return branch_commit_message(issue.number, f"Step {n} of {total}: {title}", detail)
        if step.role == "coder":
            earlier = sum(1 for s in self.record.steps if s.role == "coder" and s.commit and s.index < step.index)
            detail += f" (round {earlier + 1}{': review fixes' if earlier else ''})"
        return branch_commit_message(issue.number, issue.title, detail)

    async def contract_before_commit(self) -> None:
        """#1527: a commit that no agent step made (a leftover change at the end of a run, a CI fix) puts the contract files
        back first, too. Never raises."""
        issue = self.record.issue
        if issue is None or self.env.ports.git is None:
            return
        await self._put_built_back()
        try:
            back = await asyncio.to_thread(
                umbrella_contract.put_back, self.env.engine, self.env.index, self.env.ports.git, issue.number, self.worktree,
                self.record.base_sha)
        except Exception as exc:  # noqa: BLE001
            log.warning("contract put-back failed for %s: %s", issue.number, exc, exc_info=True)
            return
        if back:
            self._event("info", "Contract files put back: " + ", ".join(back), files=back)

    async def _put_built_back(self) -> None:
        """#1585: files the contract lists in `built` go back to the shared branch's before a commit (the gate builds once).
        Never raises."""
        issue = self.record.issue
        if issue is None or self.env.ports.git is None:
            return
        try:
            back = await asyncio.to_thread(
                umbrella_contract.put_built_back, self.env.engine, self.env.index, self.env.ports.git, issue.number, self.worktree)
        except Exception as exc:  # noqa: BLE001 - a broken build list must not fail the commit
            log.warning("built files put-back failed for %s: %s", issue.number, exc, exc_info=True)
            return
        if back:
            self._event("info", "Built files put back: " + ", ".join(back), files=back)

    async def _put_contract_back(self, step: StepRecord, step_dir: Path) -> None:
        """#1527: in a ticket of an autonomous umbrella, the contract file and the tests it names go back to what the lock
        holds before every commit. The Coder's asks for a change are stored with its version of the test."""
        git, issue = self.env.ports.git, self.record.issue
        assert issue is not None
        engine = self.env.engine
        if await asyncio.to_thread(umbrella_contract.umbrella_for, engine, issue.number) is None:
            return
        await self._put_built_back()
        try:
            asks = step.handoff.contract_changes if step.handoff is not None else []
            kept = await asyncio.to_thread(
                umbrella_contract.proposals, engine, issue.number, asks, self.worktree, git, self.record.base_sha) if asks else []
            back = await asyncio.to_thread(
                umbrella_contract.put_back, engine, self.env.index, git, issue.number, self.worktree, self.record.base_sha)
            if kept:
                for note in await asyncio.to_thread(umbrella_contract.add_requests, engine, issue.number, kept):
                    self._event("warning", f"Contract change not taken: {note}", step=step.id)
        except Exception as exc:  # noqa: BLE001 - a broken contract must not fail the commit
            log.warning("contract put-back failed for %s: %s", issue.number, exc, exc_info=True)
            self._event("warning", f"The contract files could not be checked before the commit: {exc}", step=step.id)
            return
        if back:
            note = "Contract files put back: " + ", ".join(back)
            step.summary = f"{step.summary} · {note}" if step.summary else note
            self._event("info", note, step=step.id, files=back)

    async def _commit_step(
        self, step: StepRecord, step_dir: Path, before: str | None = None, *,
        lane_step: tuple[int, int, str] | None = None, diff_from: str | None = None,
    ) -> None:
        """Commit the worktree. A lane's step (#1583: `(steps, n, title)`) is named in the title, and its `diff.patch` is the
        whole round so far, from `diff_from` (HEAD before the first step)."""
        git = self.env.ports.git
        assert git is not None and self.record.issue is not None
        msg = self._commit_message(step, lane_step)
        await self._put_contract_back(step, step_dir)
        sha = await self._git(git.commit_all, self.worktree, msg)
        self._diff_snap = None  # HEAD moved (or the agent committed on its own): read it again
        after, own = sha, False
        if before is not None:
            head = sha or await self._git(git.rev_parse, "HEAD", self.worktree)  # a leftover commit is HEAD
            if head != before:
                if not await self._git(git.is_ancestor, before, head, self.worktree):
                    self._event(
                        "error",
                        f"{step.node_name} moved HEAD from {before[:7]} to {head[:7]}, which does not build on it "
                        "(reset or rewritten history); not counted as progress",
                        step=step.id,
                    )
                    return
                after = head
                # the leftover commit sits directly on `before` only when the agent did not commit itself
                own = sha is None or await self._git(git.rev_parse, f"{sha}^", self.worktree) != before
        if after is None:
            return
        if self.record.base_sha:
            self._diff_snap = _DiffSnap(self.record.base_sha, head=after)  # we know where HEAD is
        step.commit = after
        if diff_from is not None:
            patch = await self._git(git.diff_patch, self.worktree, diff_from, after)
        elif own and before is not None:
            patch = await self._git(git.diff_patch, self.worktree, before, after)
        else:
            patch = await self._git(git.show_patch, self.worktree, after)
        self.redactor.write_text(step_dir / DIFF_PATCH, patch)
        step.files.diff = DIFF_PATCH
        note = " (the agent's own commit)" if own else ""
        self._event("git.commit", f"Committed {after[:7]} for {step.node_name}{note}", sha=after, step=step.id)

    # ---- step: checks ----------------------------------------------------------------------

    def _work_ticket(self) -> int | None:
        """#1526: the autonomous umbrella this run's ticket is a work ticket of, else None (also for the umbrella's own
        runs: its review and fix runs are the gate's side and skip nothing)."""
        ticket = self.record.ticket
        return integration.autonomous_umbrella(self.env.engine, int(ticket)) if str(ticket).isdigit() else None

    async def _run_check(self, step: StepRecord) -> Outcome:
        node = self.graph.nodes[step.node_id] if self.graph is not None else None
        if isinstance(node, CheckNode) and self._work_ticket() is not None and autonomous_steps.place_of(node) == "gate":
            step.check_kind = node.check_kind  # #1526: the gate runs it; the ticket says so and goes on
            step.summary = autonomous_steps.AT_THE_GATE
            self._skipped.add(step.id)
            self._event("info", f"{step.node_name}: {step.summary}", step=step.id)
            return "pass"
        outcome = await self._run_check_core(step)
        if isinstance(node, CheckNode) and node.check_kind == "test":
            from . import fix_proof  # late: #1519, only a flaky-fix ticket uses it

            outcome = await fix_proof.run(self, step, outcome)  # never raises; "fail" is the one Coder round
            outcome = await self._contract_checks(step, outcome)  # #1527: the ticket's own promises; never raises
        if isinstance(node, CheckNode) and node.check_kind == "test" and self._design_ticket():
            await self._take_spec_shots(step, outcome)  # #953
        return outcome

    def _test_chain(self, request: CheckRequest) -> str | None:
        """#1527: the test command that ran, when it runs more than one command (`a && b`): when the first fails the rest
        never ran, so a failure of the first is never turned into a pass. The `MIFAL_TEST_CMD` mifal built (the umbrella's
        list, the picking; #1526) is the command that ran; without one it is the repo's profile command. None: not chained."""
        built = request.env.get("MIFAL_TEST_CMD")
        if built and "MIFAL_TEST_CMD" not in self._allowed:
            return built if umbrella_contract.chained(built) else None  # unreadable (`||`, `;`) counts as chained: stays red
        prof = self._profile()
        cmd = prof.commands.get("test") if prof is not None else None
        return cmd.command if cmd is not None and any(x in cmd.command for x in ("&&", "||", ";", "\n")) else None

    def _left_out_promises(self) -> list[Any]:
        """#1527: the promises whose tests this ticket's Run tests leaves out (other tickets' red ones); [] without a contract."""
        issue = self.record.issue
        try:
            got = umbrella_contract.split(self.env.engine, issue.number, lambda n: True, self.worktree) if issue is not None else None
        except Exception as exc:  # noqa: BLE001
            log.warning("contract split failed: %s", exc)
            return []
        return got[1] if got is not None else []

    async def _contract_checks(self, step: StepRecord, outcome: Outcome) -> Outcome:
        """#1527: after a pass, run the checks of the ticket's own promises (and, in the contract ticket, the rules of the file).
        A promise that is not met fails the step; one that can't be checked, or is for a person, is only named."""
        issue = self.record.issue
        if issue is None:
            return outcome
        if outcome != "pass":  # the contract ticket's own rules are named also when its tests are red
            try:
                parent = await asyncio.to_thread(integration.parent_of, self.env.engine, issue.number)
                if parent is not None and integration.state(self.env.engine, parent).get("contract_ticket") == issue.number \
                        and await asyncio.to_thread(umbrella_contract.umbrella_for, self.env.engine, issue.number) is not None:
                    if errors := await self._contract_file_errors(parent):
                        text = "Contract: " + "\n".join(errors)
                        step.summary = f"{step.summary} · {text}" if step.summary else text
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("contract rules failed for %s: %s", issue.number, exc, exc_info=True)
            return outcome
        try:
            return await self._contract_checks_core(step, outcome, issue.number)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - a broken contract setup must not hide the test result
            log.warning("contract checks failed for %s: %s", issue.number, exc, exc_info=True)
            self._event("warning", f"The contract checks could not run: {exc}", step=step.id)
            return outcome

    async def _contract_checks_core(self, step: StepRecord, outcome: Outcome, number: int) -> Outcome:
        env = self.env
        parent = await asyncio.to_thread(integration.parent_of, env.engine, number)
        if parent is not None and await asyncio.to_thread(umbrella_contract.umbrella_for, env.engine, number) is None:
            return outcome
        notes: list[str] = []
        failed: list[str] = []
        ust = integration.state(env.engine, parent) if parent is not None else {}
        if parent is not None and ust.get("contract_ticket") == number:  # the contract ticket: the file and the two rules
            failed += await self._contract_file_errors(parent)
            if not failed:
                failed += await self._contract_start_errors(parent, notes)
        if parent is not None:
            await self._put_contract_back(step, self.paths.step_dir(self.record.ticket, self.record.seq, step.id))
            got = umbrella_contract.split(env.engine, number, lambda n: True)
            contract = umbrella_contract.contract_of(umbrella_contract.read(env.engine, parent))
            if got is not None and contract is not None:
                own, _left = got
                branch = str(ust.get("branch") or integration.branch_name(parent))
                waiting = umbrella_contract.waiting_for(env.engine, number)
                prof = self._profile()
                cmd = prof.commands.get("test") if prof is not None else None
                base = cmd.command if cmd is not None and cmd.command.strip() else None
                from .check_slots import check_env as _check_env

                cenv = _check_env(dict(load_allowed_env(env.project)), check_slots=1)
                builds: dict[tuple[str, str], Any] = {}  # a build before a Go or Playwright test runs once, not once per promise
                async with port_blocks.held(env.project.home, f"contract promises of #{number}") as ports:
                    cenv = {**cenv, **ports.env}
                    for p in own:
                        others = [t for t in p.tickets if t != number and not integration.merged_into_branch(env.index, t, branch)]
                        if p.id in waiting:
                            notes.append(f"{p.id}: not run, a change of it is waiting for the decision")
                            continue
                        if others:
                            notes.append(f"{p.id} also needs " + ", ".join(f"#{t}" for t in others))
                            continue
                        res = await umbrella_contract.run_check(p, contract, self.worktree, cenv, base, self.record.limits.check_timeout_s, builds)
                        if res.state == "not_met":
                            failed.append(f"{p.id} is not met ({p.text}). Check: {p.check}\n{res.reason[-1500:]}")
                        elif res.state == "met":
                            notes.append(f"{p.id} met")
                        else:
                            notes.append(f"{p.id} {res.state.replace('_', ' ')}" + (f": {res.reason[:150]}" if res.reason else ""))
        if failed:
            text = "Contract: " + "\n".join(failed)
            step.summary = f"{step.summary} · {text}" if step.summary else text
            step.failure_category = "code"
            self._event("error", text[:2000], step=step.id)
            step_dir = self.paths.step_dir(self.record.ticket, self.record.seq, step.id)
            try:
                res_file = step_dir / RESULT_JSON
                res = CheckRunResult.model_validate_json(res_file.read_text(encoding="utf-8"))
                res = res.model_copy(update={"status": "fail", "summary": text[:4000], "category": "code"})
                self.redactor.write_text(res_file, res.model_dump_json(indent=1))
            except (OSError, ValueError) as exc:
                log.info("could not rewrite the result of %s: %s", step.id, exc)
            return "fail"
        if notes:
            step.summary = f"{step.summary} · Contract: " + "; ".join(notes) if step.summary else "Contract: " + "; ".join(notes)
        return outcome

    async def _contract_file_errors(self, umbrella: int) -> list[str]:
        """The contract ticket's tests step: the file must be there and read, and every promise has a ticket that exists."""
        path = umbrella_contract.contract_path(umbrella)
        try:
            text = (self.worktree / path).read_text(encoding="utf-8")
        except OSError:
            return [f"{path} is missing. Write the contract file there"]
        try:
            contract = umbrella_contract.parse(text)
        except umbrella_contract.ContractError as exc:
            return exc.errors
        prof = self._profile()
        cmd = prof.commands.get("test") if prof is not None else None
        base = cmd.command if cmd is not None and cmd.command.strip() else None
        found = await asyncio.to_thread(umbrella_contract.check_checks, contract, self.worktree, base)  # #1563: also without GitHub
        gh = self.env.ports.github
        if gh is None:
            return found
        try:
            subs = await asyncio.to_thread(gh.list_sub_issues, umbrella)
        except Exception as exc:  # noqa: BLE001
            self._event("warning", f"The tickets of the contract were not checked: GitHub could not be read ({exc})")
            return found
        return [*umbrella_contract.check_rules(contract, [x.number for x in subs]), *found]

    async def _contract_start_errors(self, umbrella: int, notes: list[str]) -> list[str]:
        """#1529: the comparison at the start, run before the contract ticket is done: a `new` promise that is already green, a
        `stays` promise that is red and a test file that is not there go back to the Coder like a failed check. A check that
        can't run, and a `person` promise, are only named in `notes`."""
        path = umbrella_contract.contract_path(umbrella)
        try:
            contract = umbrella_contract.parse((self.worktree / path).read_text(encoding="utf-8"))
        except (OSError, umbrella_contract.ContractError):
            return []  # `_contract_file_errors` said it already
        out: list[str] = []
        for p in contract.promises:
            f = umbrella_contract.split_check(p.check)[0]
            if not p.check.startswith("person:") and not (self.worktree / f).is_file():
                out.append(f"{p.id}: the test file {f} is not in the branch. Write it")
        if out:
            return out
        results = await umbrella_contract.run_contract(self.env, umbrella, contract, self.worktree, "", store=False)
        found = umbrella_contract.compare(contract, results)
        for pid in found["new_but_met"]:
            out.append(f"{pid} is new but its check is already green. A new promise must be red until its ticket is done: "
                       "write a check that fails today, or make it `kind: stays`")
        for pid in found["stays_but_red"]:
            out.append(f"{pid} should stay true but its check is red today. Fix the check, or make it `kind: new`\n{results[pid].reason[-800:]}")
        notes += [f"{pid} could not be checked: {results[pid].reason[:150]}" for pid in found["not_checked"]]
        notes += [f"{pid} is for a person" for pid in found["person"]]
        return out

    def _design_ticket(self) -> bool:
        return self._issue is not None and spec_shots.is_design_ticket(self._issue.body)

    async def _take_spec_shots(self, step: StepRecord, outcome: Outcome) -> None:
        """#953: a design ticket's Run tests also runs the planned Playwright screenshot specs (only those), with
        `MIFAL_SPEC_SHOTS_DIR` set, against the fake app of the e2e harness. A failing spec does not fail Run tests (the
        summary names it); the result goes to `<run>/spec-shots/status.json` and the step summary. Never raises."""
        r, env = self.record, self.env
        shots = spec_review.SHOTS_DIR
        specs: list[str] = []
        try:
            if outcome != "pass":
                return await self._shots_not_run(step, "failed", specs)
            # #1059: a design ticket always takes its shots, also when the tests were skipped (`tests_in: ci`, no test command)
            git, base = env.ports.git, r.base_sha
            changed: list[str] = []
            if git is not None and base:
                changed = list(await asyncio.to_thread(git.worktree_changes, self.worktree, base))
            specs = await asyncio.to_thread(spec_shots.screenshot_specs, self.worktree, self._latest_plan_md(), changed)
            if not specs:
                return await self._shots_not_run(step, "no_specs", specs)
            cwd, rel = await asyncio.to_thread(spec_shots.plan, self.worktree, specs)
            step_dir = self.paths.step_dir(r.ticket, r.seq, step.id) / shots
            step_dir.mkdir(parents=True, exist_ok=True)
            script = step_dir / spec_shots.SCRIPT_NAME
            script.write_text(spec_shots.SCRIPT, encoding="utf-8")
            script.chmod(0o755)
            check_env = await self._check_script_env(step_dir, step)
            check_env[spec_review.SHOTS_ENV] = str(self.run_dir / shots)
            check_env[spec_shots.SPECS_ENV] = " ".join(rel)
            request = CheckRequest(
                script=script, cwd=cwd, step_dir=step_dir, timeout_s=r.limits.check_timeout_s, env=check_env,
                slots_dir=slots_dir(env.project.home), max_parallel=env.settings.max_concurrent_checks, use_slot=True,
                on_wait=lambda: self._event("info", f"{step.node_name}: waiting for another check to finish", step=step.id),
            )
            result = await env.ports.checks.run(request)
            await asyncio.to_thread(spec_review.copy_fallback_shots, self.worktree, self.run_dir)
            reason = str(result.details.get("reason") or "") if isinstance(result.details, dict) else ""
            if reason or (result.error and result.exit_code is None):
                return await self._shots_not_run(step, reason or result.error or "error", specs)
            tail, failed = "", []
            if result.status == "fail":  # a failed spec: its output tail goes to the finding that blocks the merge
                try:
                    out = (step_dir / STDOUT_LOG).read_text(encoding="utf-8", errors="replace")
                    failed = spec_shots.failed_specs(out)
                    tail = self.redactor.text(out[-spec_shots.MAX_OUTPUT:])
                except OSError:
                    tail = ""
            await asyncio.to_thread(spec_shots.write_status, self.run_dir, shots, "ran", "", specs, tail)
            n = len(spec_review.built_shots(self.run_dir))
            note = f"Design screenshots: {n} shot{'s' if n != 1 else ''} from {len(specs)} spec{'s' if len(specs) != 1 else ''}"
            if result.status == "fail":
                note += f"; {spec_shots.summarize_failed(failed)}"  # #1348: named; CI may not run it, so it says nothing of CI
            step.summary = f"{step.summary} · {note}" if step.summary else note
            self._event("info", f"{step.node_name}: {note}", step=step.id)
        except Exception as exc:  # noqa: BLE001 - the screenshot run must never break Run tests
            log.warning("design screenshots of %s: %s", r.ticket, exc)
            await self._shots_not_run(step, f"{spec_shots.REASONS['error']}: {exc}", specs)

    async def _shots_not_run(self, step: StepRecord, reason: str, specs: list[str]) -> None:
        text = spec_shots.reason_text(reason)
        try:
            await asyncio.to_thread(spec_shots.write_status, self.run_dir, spec_review.SHOTS_DIR, "not_run", reason, specs)
        except OSError as exc:
            log.warning("spec shots status of %s: %s", self.record.ticket, exc)
        note = f"Design screenshots not taken: {text}"
        step.summary = f"{step.summary} · {note}" if step.summary else note
        self._event("info", f"{step.node_name}: {note}", step=step.id)

    async def _run_check_core(self, step: StepRecord) -> Outcome:
        r, env = self.record, self.env
        assert self.graph is not None
        node = self.graph.nodes[step.node_id]
        kind = node.check_kind if isinstance(node, CheckNode) else None
        if kind == "ci":  # #393: waits for GitHub's checks; no script, no CPU slot
            from . import ci_node  # late: it imports the merge manager, which imports the runtime

            return await ci_node.run(self, step)
        if kind == "contract":  # #624: starts the app and checks it against the plan's contract fragments
            from . import contract_node

            return await contract_node.run(self, step)
        if kind == "net":  # #693: the net's scenarios the change can reach, new surfaces, behavior-change notes
            from . import net_node

            return await net_node.run(self, step)
        if kind == "net_first":  # #693: a refactor ticket gets its area net before the Coder starts
            from . import net_first_node

            return await net_first_node.run(self, step)
        guard: tuple[str, list[str]] | None = None
        # #838: the tests run only in GitHub CI (the merge turn's). Not for a work ticket (#1526): it runs its picked tests
        if kind == "test" and env.settings.tests_in == "ci" and self._work_ticket() is None:
            step.check_kind = kind
            guard = await self._guard_plan()  # #849: but the fast repo-wide guard tests run here, before the PR
            if guard is None:
                step.summary = TESTS_IN_CI_SUMMARY
                if (unchecked := await part_step.ci_note(self, self.paths.step_dir(r.ticket, r.seq, step.id))):
                    step.summary = f"{step.summary} · {unchecked}"  # #1488: code that CI may not test either is still named
                self._skipped.add(step.id)
                self._event("info", f"{step.node_name}: {step.summary}", step=step.id)
                return "pass"
        step_dir = self.paths.step_dir(r.ticket, r.seq, step.id)
        script: Path | None = None
        check_id = step.check_id
        with Session(env.engine) as s:
            row: Check | None = None
            if kind is not None:  # phase 6: the repo's check of this kind (wins over a pinned script)
                step.check_kind = kind
                resolved = repo_profile.resolve_check(env.project, s, kind)
                row, step.check_source = resolved.check, resolved.source
            elif check_id is not None:
                row = s.get(Check, check_id)
                step.check_source = "pinned" if row is not None else None
            if row is not None:
                check_id = row.id
                step.check_path = row.path
                candidate = env.project.checks_dir / row.path
                script = candidate if candidate.is_file() else None
        if row is None and kind is not None:
            step.summary = f"No {kind} command for this repo"
            if (parts_outcome := await self._parts_without_script(step, kind, step_dir, step.summary)) is not None:
                return parts_outcome
            self._skipped.add(step.id)
            self._event("info", f"{step.node_name}: {step.summary}", step=step.id)
            return "pass"
        if script is None or row is None:
            step.summary = "check script missing"
            self._event("error", f"Check script for '{step.node_name}' is missing")
            return "fail"
        check_env = await self._check_script_env(step_dir, step)
        if guard is not None:  # only the guard tests: no mapped or narrowed plan, the command is theirs
            check_env["MIFAL_TEST_CMD"] = guard[0]
            self._local_plans.pop(step.id, None)
        await self._skip_other_go_tests(kind, check_env)
        plan = self._local_plans.get(step.id)
        # #1488: the parts of this ticket's own tree (not for the guard run: its tests are CI's, only the text is added)
        pctx = await part_step.context(self, kind, step_dir, check_env) if guard is None else None
        if plan is not None and plan.mode == "none":
            step.summary = plan.note
            if (parts_outcome := await self._parts_without_script(step, kind, step_dir, plan.note, check_env, pctx)) is not None:
                return parts_outcome
            self._skipped.add(step.id)
            self._event("info", f"{step.node_name}: {step.summary}", step=step.id)
            return "pass"
        request = CheckRequest(
            script=(part_step.render_script(pctx, script) if pctx is not None else script).resolve(), cwd=self.worktree,
            step_dir=step_dir, timeout_s=r.limits.check_timeout_s,
            env=check_env, slots_dir=slots_dir(env.project.home),
            max_parallel=env.settings.max_concurrent_checks, use_slot=kind not in UNSLOTTED_KINDS,
            on_wait=lambda: self._event("info", f"{step.node_name}: waiting for another check to finish", step=step.id),
            on_acquired=lambda waited_s: self._slot_acquired(step, waited_s),
        )
        await self._wait_for_disk(step)
        tracker: progress.Tracker | None = None
        if kind == "test":  # #303: live counts and the slot queue of a test step (in memory, sent as `progress` events)
            progress_file = step_dir / progress.PROGRESS_FILE
            tracker = progress.begin(env.project.root, r.ticket, r.seq, step.id, env.bus, self.redactor)
            check_env.update(progress.plugin_env(check_env, progress_file, self.worktree))
            if "MIFAL_TEST_CMD" not in check_env:  # #801: the seed run-tests.sh adds the reporter to `npm test`
                reporter = await asyncio.to_thread(targeted_tests.script_reporter_args, self.worktree)
                if reporter:
                    check_env["MIFAL_REPORTER_ARGS"] = reporter
            request.progress_file, request.on_progress, request.on_queue = (
                progress_file, tracker.on_progress, tracker.on_queue)
            self._save(step)  # #833: check_kind reaches run.json now, so the board and run API show the live progress
        if kind == "test":  # #606: where a design ticket's state tests save the screenshots the Spec review compares
            request.env = {**request.env, spec_review.SHOTS_ENV: str(self.run_dir / spec_review.SHOTS_DIR)}
        left = self._left_out_promises() if kind == "test" else []
        if left:  # #1527: other tickets' contract tests are red until those tickets are done
            ignore, deselect = umbrella_contract.runner_flags(env.engine, r.issue.number, self.worktree) if r.issue is not None else ([], [])
            skip = " ".join(
                [f"--ignore {shlex.quote(v)}" for c in ignore for v in _suffixes(c)]  # never imported: no collection error
                + [f"--deselect {shlex.quote(v)}" for c in deselect for v in _suffixes(c)])
            request.env = {**request.env, "PYTEST_ADDOPTS": f"{request.env.get('PYTEST_ADDOPTS', '')} {skip}".strip()}
        started = datetime.now(timezone.utc)
        nothing_ran = ""  # #1498: why no test ran (pytest's exit code 5), "" when one did
        lead = ""  # #1498: the note about the first run, put before the summary
        checked_again = False  # #1498: the check ran again after exit code 5
        try:
            with disk.bounded_pytest_temp(step_dir, request.env) as temp_env:  # #359: gone when the step ends, pass or fail
                request.env = {**request.env, **temp_env}
                result = await env.ports.checks.run(request)
                if kind == "test" and test_outcome.check_ran_nothing(result):
                    result, nothing_ran, plan, lead = await self._tests_ran_nothing(
                        step, request, result, plan, pctx, guard is not None)
                    checked_again = True
        finally:
            if tracker is not None:
                progress.finish(env.project.root, r.ticket, r.seq, step.id)
            if kind == "test":
                try:
                    await asyncio.to_thread(spec_review.copy_fallback_shots, self.worktree, self.run_dir)
                except OSError as e:
                    self._event("warning", f"{step.node_name}: could not collect the spec screenshots: {e}", step=step.id)
        extra = None
        if pctx is not None:  # #1488: the parts the check does not reach, and the code no check looked at
            extra = await part_step.run_extras(self, pctx, check_env, kind not in UNSLOTTED_KINDS) if result.status == "pass" else None
            result = part_step.finish(pctx, result, extra, ran_nothing=bool(nothing_ran) if checked_again else None) or result
        if lead:
            result = result.model_copy(update={"summary": f"{lead} · {result.summary}" if result.summary else lead})
        step.load_end, step.cpus = load_snapshot()
        result.workers = _worker_count(request.env)
        if kind == "test" and result.status == "fail" and result.failed_tests is None:
            result.failed_tests = failed_ids(result, step_dir)
            if left and result.failed_tests:
                tail = str(result.details.get("output_tail") or "")
                kept, broken = await umbrella_contract.kept_failures(
                    result.failed_tests, tail, self._test_chain(request), left, self.worktree, request.env,
                    r.limits.check_timeout_s)
                if not kept and not broken:  # only other tickets' contract tests failed: this ticket is not held by them
                    result = result.model_copy(update={
                        "status": "pass", "failed_tests": None, "category": None,
                        "summary": "Only contract tests of other tickets failed; they are left out"})
                else:
                    result.failed_tests = kept
        self.redactor.write_text(step_dir / RESULT_JSON, result.model_dump_json(indent=1))
        step.files.result = RESULT_JSON
        for name, attr in ((STDOUT_LOG, "stdout"), (STDERR_LOG, "stderr")):
            if (step_dir / name).is_file():
                setattr(step.files, attr, name)
        with Session(env.engine) as s:
            run_row = CheckRun(
                check_id=check_id or 0, status=result.status, result_json=result.model_dump_json(),
                started_at=started, finished_at=datetime.now(timezone.utc),
            )
            s.add(run_row)
            s.commit()
            step.check_run_id = run_row.id
        if kind == "test":
            await self._record_check_flakes(step, step_dir, result)
        step.summary = result.summary or result.error or result.status
        if nothing_ran and guard is None and result.status == "pass" and not (extra is not None and extra.ran):
            self._skipped.add(step.id)  # no test ran and nothing else did: the step says so, it is no pass
            self._event("info", f"{step.node_name}: {step.summary}", step=step.id)
        timed_out = bool(result.error and result.error.startswith("timeout"))
        if timed_out:  # guard runs too: the limit event and the step error are not lost to the early return below
            self._event("limit.hit", f"{step.node_name} timed out", limit="check_timeout")
            step.error = RunError(reason="limit:check_timeout", message=result.error, step=step.id)
        if guard is not None and nothing_ran:  # the guard tests ran no test: CI runs them; this is no pass either
            self._skipped.add(step.id)
            self._event("info", f"{step.node_name}: {step.summary}", step=step.id)
            return "pass"
        if guard is not None:
            took = (datetime.now(timezone.utc) - started).total_seconds()
            note = guard_tests.summary(guard[1], took)
            if (unchecked := await part_step.ci_note(self, step_dir)):
                note = f"{note} · {unchecked}"
            step.summary = note if result.status == "pass" else f"{step.summary} · {note}"
            if result.status == "fail":
                step.failure_category = "code"  # a rule the change breaks: no baseline, no flake rerun, the Coder fixes it
                return "fail"
        if plan is not None and plan.note:
            step.summary = f"{step.summary} · {plan.note}"
        if not timed_out and result.status == "fail":
            if await self._analyse_failure(step, result, row.path, script):
                return "pass"
        return result.status

    async def _skip_other_go_tests(self, kind: str | None, check_env: dict[str, str]) -> None:
        """#1563: other tickets' Go contract tests are red until those tickets are done: `GOFLAGS=-skip=...` leaves them out, as
        `PYTEST_ADDOPTS` does for pytest. The flags already there stay; a test command that sets `GOFLAGS=` itself overrides the
        environment, so the skip is added to its text too (in `MIFAL_TEST_CMD`)."""
        self._go_skip = ""
        issue = self.record.issue
        if kind != "test" or issue is None or not self._left_out_promises():
            return
        pattern = await asyncio.to_thread(umbrella_contract.go_skip, self.env.engine, issue.number, self.worktree)
        if not pattern:
            return
        self._go_skip = pattern
        check_env["GOFLAGS"] = contract_runners.add_go_skip(check_env.get("GOFLAGS", os.environ.get("GOFLAGS", "")), pattern)
        cmd = check_env.get("MIFAL_TEST_CMD")
        if cmd is None:
            prof = self._profile()
            test = prof.commands.get("test") if prof is not None else None
            cmd = test.command if test is not None and "GOFLAGS=" in test.command else None
        if cmd is not None:
            check_env["MIFAL_TEST_CMD"] = contract_runners.skip_in_command(cmd, pattern)

    async def _tests_ran_nothing(self, step: StepRecord, request: CheckRequest, result: CheckRunResult,
                                 plan: local_tests.LocalPlan | None, pctx: Any, guard_run: bool,
                                 ) -> tuple[CheckRunResult, str, local_tests.LocalPlan | None, str]:
        """#1498: the test check ended with pytest's exit code 5, so no test ran: no failure and no pass. When mifal itself
        narrowed the command, the same script runs once more with the repo's whole test command (quarantined and `perf`
        tests left out, as in the merge fallback). A joined command (`a && b`) stops at the first part that ends with 5, so
        it runs again with each pytest part's exit code 5 tolerated (the part is named in the note); one custom
        `MIFAL_TEST_CMD` of the allowed env is wrapped, never replaced. When nothing ran in the second run either (or for the
        guard run), the result becomes a pass that says "No test ran" and the step is skipped.
        Returns (the result, the reason or "", the plan, the note to put before the summary)."""
        details = result.details if isinstance(result.details, dict) else {}
        tail = str(details.get("output_tail") or "")
        files = list(plan.tests) if plan is not None else []
        reason = test_outcome.why_nothing_ran(files, tail)
        listed_plan = plan is not None and bool(plan.listed)  # #1526: the umbrella's commands are never swapped for the repo's
        narrowed = not listed_plan and any(
            k in request.env and k not in self._allowed for k in ("MIFAL_TEST_CMD", "MIFAL_SELECTED_TESTS"))
        # the command that ran: the env's own, or (the script chose it) the one its result reports
        custom = str(request.env.get("MIFAL_TEST_CMD") or details.get("command") or "") if not narrowed else ""
        joined = not narrowed and len(targeted_tests._segments(custom)) > 1
        if not guard_run and (narrowed or joined):
            note = ""
            env = {k: v for k, v in request.env.items() if k not in ("MIFAL_SELECTED_TESTS", targeted_tests.NO_TEST_FILE_ENV)}
            if narrowed:
                self._local_plans.pop(step.id, None)  # the baseline then compares with the whole command, not the narrowed one
                prof = self._profile()
                cmd = prof.commands.get("test") if prof is not None else None
                quarantined = self._local_inputs.get(step.id, ("", []))[1]
                whole = targeted_tests.whole_command(cmd.command, quarantined, root=self.worktree,
                                                     progress=True) if cmd is not None else ""
                if pctx is not None:
                    pctx.labels_cmd = cmd.command if cmd is not None else None
                env.pop("MIFAL_TEST_CMD", None)
                if whole:  # the profile's command, not what the script finds (it may find none in a monorepo)
                    env["MIFAL_TEST_CMD"] = whole
                note = f"No test ran near the change: {reason}; the repo's whole test command ran instead"
            else:
                whole = custom
            marks = request.step_dir / "no-test-ran.txt"
            marks.unlink(missing_ok=True)
            if whole and getattr(self, "_go_skip", ""):
                whole = contract_runners.skip_in_command(whole, self._go_skip)
                if "MIFAL_TEST_CMD" in env:
                    env["MIFAL_TEST_CMD"] = whole
            if whole and len(targeted_tests._segments(whole)) > 1:
                env["MIFAL_TEST_CMD"] = targeted_tests.tolerate_no_tests(whole)
                env[targeted_tests.NO_TEST_FILE_ENV] = str(marks)
            if (junit_file := env.get(JUNIT_ENV)):
                Path(junit_file).unlink(missing_ok=True)  # the report of the run that ran nothing
            request.env = env
            if note:
                self._event("info", f"{step.node_name}: {note}", step=step.id)
            result = await self.env.ports.checks.run(request)
            plan = None if narrowed else plan
            try:
                named = [n for n in marks.read_text(encoding="utf-8").split() if n] if marks.is_file() else []
            except OSError as exc:
                log.warning("could not read %s: %s", marks, exc)
                named = []
            segments = targeted_tests._segments(whole) if whole else []
            if named:
                if result.status != "pass":
                    return result, "", plan, note
                if len(named) < len(segments):  # the other parts ran: say which one ran no test
                    where = ", ".join(f"`{n}`" for n in named)
                    return result, "", plan, f"{note}; no test ran in {where}" if note else f"No test ran in {where}"
            elif not test_outcome.check_ran_nothing(result):
                return result, "", plan, note
            elif joined:  # the script ignored MIFAL_TEST_CMD: the parts after the one without tests never ran, it stays failed
                return result, "", plan, note
            details = result.details if isinstance(result.details, dict) else {}
            reason = test_outcome.why_nothing_ran([], str(details.get("output_tail") or ""))
        return result.model_copy(update={
            "status": "pass", "failed_tests": None, "category": None,
            "summary": test_outcome.no_test_ran(reason),
        }), reason, None, ""  # the plan's note ("Ran N test files near the change") would say the opposite

    async def _parts_without_script(
        self, step: StepRecord, kind: str, step_dir: Path, base: str, check_env: dict[str, str] | None = None,
        ctx: part_step.PartsCtx | None = None,
    ) -> Outcome | None:
        """#1488: a step with no check of its own still runs the checks of the parts of the tree and names the code no check
        looked at. None: nothing to add, the step ends as it did."""
        try:
            got = await part_step.without_script(self, step, kind, step_dir, base, kind not in UNSLOTTED_KINDS, check_env, ctx)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("parts of %s without a script: %s", self.record.ticket, exc)
            return None
        if got is None:
            return None
        result, ran = got
        step.summary = result.summary
        if ran:
            self.redactor.write_text(step_dir / RESULT_JSON, result.model_dump_json(indent=1))
            step.files.result = RESULT_JSON
        else:
            self._skipped.add(step.id)
        self._event("info", f"{step.node_name}: {step.summary}", step=step.id)
        return result.status

    async def _guard_plan(self) -> tuple[str, list[str]] | None:
        """#849, `tests_in: ci`: (the test command narrowed to the repo-wide guard tests, their files), or None (no guard
        test, or no test command that can be narrowed: the step is skipped). Never raises."""
        from .. import flaky

        try:
            profile = self._profile()
            command = profile.commands.get("test") if profile is not None else None
            if command is None:
                return None
            git, base = self.env.ports.git, self.record.base_sha
            changed: list[str] = []
            if git is not None and base:
                changed = list(await asyncio.to_thread(git.worktree_changes, self.worktree, base))
            files = await asyncio.to_thread(guard_tests.find, self.worktree, changed, key=base or None)
            if not files:
                return None
            quarantined = sorted(await asyncio.to_thread(flaky.quarantined_ids, self.env.engine))
            cmds = targeted_tests.build_commands(command.command, files, quarantined, progress=True, root=self.worktree)
            if not cmds:
                return None
            return targeted_tests.join_commands(cmds), files
        except Exception as exc:  # noqa: BLE001
            log.warning("guard tests of %s unavailable: %s", self.record.ticket, exc)
            return None

    @staticmethod
    def _slot_acquired(step: StepRecord, waited_s: float) -> None:
        """#351: the wait for a check slot and the machine's load when the check starts."""
        step.slot_wait_ms = int(waited_s * 1000)
        step.load_start, step.cpus = load_snapshot()

    async def _wait_for_disk(self, step: StepRecord) -> None:
        """#359: a check does not start on a nearly full disk. Polls every 30 s; a cancel ends the wait like any step."""
        need = self.env.settings.min_free_disk_gb
        reason = disk.low(self.env.project.root, need)
        if reason is None:
            return
        previous = step.summary
        try:
            while reason is not None:
                step.summary = reason
                self._event("info", f"{step.node_name}: {reason}", step=step.id)
                self._save()
                await asyncio.sleep(disk.WAIT_POLL_S)
                reason = disk.low(self.env.project.root, need)
        finally:
            step.summary = previous

    async def _analyse_failure(self, step: StepRecord, result: CheckRunResult, check_path: str, script: Path) -> bool:
        """Environment, already failing on the base commit, or code (docs/repo-knowledge.md §6). True when a test check
        fails only on tests that also fail on the base: the step passes."""
        if await self._stale_branch(step, result, check_path, script):
            return False  # the branch is behind main and its failures pass there: merged, or handed to the Coder
        category = classify_failure(result)
        if result.category == "code" and check_path.rsplit("/", 1)[-1].startswith("publish-"):
            step.failure_category = "code"  # the publish checks judge the change itself: the base commit has nothing to say
            return False
        ref, base = await self._baseline(step, result, check_path, script)
        base_env = base is not None and base.status == "fail" and classify_base(base) == "environment"
        if category == "environment" or base_env:
            step.failure_category = "environment"
            why = "" if category == "environment" else f" (it fails the same way on {self._base_label()})"
            reason = f"{step.node_name} failed because of the environment, not the code{why}: {step.summary}"
            self._env_flags[step.id] = (step.node_id, step, reason, self._check_tail(step))
            return False
        split = self._split_failures(step, result, base)
        if split is not None and not split:
            n = len(step.base_failed_tests)
            step.failure_category = "preexisting"
            step.summary = f"{n} test{'s' if n != 1 else ''} fail; all of them also fail on {self._base_label(plain=True)}"
            self._event("info", f"{step.node_name}: {step.summary}", step=step.id)
            await self._report_base_red()
            return True
        if await self._rerun_known_flaky(step, result, split):
            return False
        if base is not None and base.status == "fail":
            step.failure_category = "preexisting"
        elif category == "code" or (ref is not None and ref.status == "pass"):
            step.failure_category = "code"
        return False

    async def _report_base_red(self) -> None:
        """The base commit's failing tests failed twice on it (#383): one ticket and one attention item per commit, however
        many runs pass their Tests step as `preexisting`. Never raises."""
        sha, svc = self.record.base_sha, self.env.baseline
        if not sha or svc is None or self.env.base_red is None:
            return
        try:
            ids = svc.red_ids(sha)
            if ids:
                await self.env.base_red(sha, ids)
        except Exception:  # noqa: BLE001
            log.exception("could not report the red base commit")

    async def _rerun_known_flaky(self, step: StepRecord, result: CheckRunResult, split: list[str] | None) -> bool:
        """A test check that fails only on tests that are known flaky (seen in the last 7 days) is run once more, with no
        Repair step and no question (#243). One rerun per check per run. True when the rerun is queued."""
        from .. import flaky

        r = self.record
        if step.check_kind != "test" or step.node_id in r.flake_reruns:
            return False
        ids = split if split is not None else result.failed_tests
        if not ids:
            return False
        known = await asyncio.to_thread(flaky.known_flaky, self.env.engine, list(ids))
        if len(known) != len(set(ids)):
            return False
        step.flaky_known = sorted(known)
        r.flake_reruns[step.node_id] = step.id
        self._rerun_ids[step.node_id] = list(step.flaky_known)
        r.frontier.append(Activation(node_id=step.node_id, parents=[step.id], rerun="flake"))
        n = len(step.flaky_known)
        self._event("info", f"Rerunning {n} known flaky test{'s' if n != 1 else ''}", step=step.id)
        self._flaky_reruns.add(step.id)
        self._save()
        return True

    def _split_failures(self, step: StepRecord, result: CheckRunResult, base: CheckRunResult | None) -> list[str] | None:
        """Test check, toggle on, ids on both sides: record the failures the run adds and the ones the base has, return
        the new ones. None when the comparison does not apply (today's behaviour)."""
        if step.check_kind != "test":
            return None
        run_ids = result.failed_tests
        base_ids = usable_base_ids(base, classify_base(base) if base is not None else None)
        if not run_ids or not base_ids:
            return None
        new, old = compare(run_ids, base_ids)
        step.new_failed_tests, step.base_failed_tests = new, old
        if step.baseline is not None:
            step.baseline.failed_tests = base_ids
        return new

    def _base_label(self, plain: bool = False) -> str:
        """The base branch and sha; `plain` has no markdown backticks (the run page shows step.summary as text)."""
        r = self.record
        q = "" if plain else "`"
        return f"{q}{r.base_branch or 'the base branch'}{q} ({q}{(r.base_sha or '')[:7]}{q})"

    async def _failed_ids_command(self, ids: list[str]) -> tuple[bool, str | None]:
        """#472: the test command narrowed to the failed ids that exist on the base commit (a test file the branch adds
        cannot fail there). (False, None): the command cannot be narrowed, run the selection; (True, None): none of
        the ids exists on the base."""
        prof = repo_profile.load_profile(self.env.project)
        command = prof.commands.get("test") if prof is not None else None
        if command is None or self._narrow_ids_cmd(command.command, ids) is None:
            return False, None
        git = self.env.ports.git
        keep = ids
        if git is not None and self.record.base_sha:
            # an id is relative to the test command's directory (`tests/test_x.py`) or to the repo root
            cwds = [c for c, cmd in targeted_tests._segments(command.command) if c]
            files = sorted({p for i in ids for p in (junit.file_of(i), *(f"{c}/{junit.file_of(i)}" for c in cwds))})
            found = {name for name, _ in await asyncio.to_thread(git.ls_tree, self.record.base_sha, files)}
            keep = [i for i in ids if junit.file_of(i) in found
                    or any(f"{c}/{junit.file_of(i)}" in found for c in cwds)]
        if not keep:
            return True, None
        return True, self._narrow_ids_cmd(command.command, keep)

    @staticmethod
    def _narrow_ids_cmd(base_command: str, ids: list[str]) -> str | None:
        cmds = targeted_tests.build_node_commands(base_command, ids)
        return targeted_tests.join_commands(cmds) if cmds else None

    async def _check_inputs(
        self, step: StepRecord, script: Path, ids: list[str] | None = None,
    ) -> tuple[str, dict[str, str]] | None:
        """The digest and env the same check runs with on another commit; None when the narrowed command selects no
        test that exists there. With `ids` (the failed tests, #472) the command runs only those."""
        digest = await asyncio.to_thread(repo_profile.script_hash, script)
        if ids:
            narrowed, cmd = await self._failed_ids_command(ids)
            if narrowed:
                if cmd is None:
                    return None
                env = {**self._allowed, "MIFAL_TEST_CMD": cmd}
                return f"{digest}:{hashlib.sha1(cmd.encode()).hexdigest()[:8]}", dict(env)
        plan = self._local_plans.get(step.id)
        env: Mapping[str, str] = self._allowed
        if plan is not None and plan.env_cmd:  # the narrowed command, cached apart from the full suite
            cmd = await self._baseline_command(step, plan)
            if cmd is None:
                return None
            env = {**self._allowed, "MIFAL_TEST_CMD": cmd}
            digest = f"{digest}:{hashlib.sha1(cmd.encode()).hexdigest()[:8]}"
        return digest, dict(env)

    async def _check_on(
        self, sha: str, step: StepRecord, check_path: str, inputs: tuple[str, dict[str, str]],
    ) -> CheckRunResult | None:
        """The same check on commit `sha` (cached per commit by the baseline service)."""
        svc = self.env.baseline
        if svc is None:
            return None
        digest, env = inputs
        return await asyncio.wait_for(
            svc.get(
                sha, check_path, digest, env=env, timeout_s=self.record.limits.check_timeout_s,
                use_slot=step.check_kind not in UNSLOTTED_KINDS,
            ),
            timeout=self.record.limits.check_timeout_s,
        )

    def _reaches(self, src: str, dst: str) -> bool:
        """Whether the graph has a path from node `src` to node `dst`."""
        if self.graph is None:
            return False
        seen, todo = {src}, [src]
        while todo:
            for e in self.graph.out.get(todo.pop(), []):
                if e.target == dst:
                    return True
                if e.target not in seen:
                    seen.add(e.target)
                    todo.append(e.target)
        return False

    def _fail_coder(self, node_id: str) -> tuple[AgentNode, Any] | None:
        """The Coder that the fail edge of check `node_id` leads to, with that edge."""
        if self.graph is None:
            return None
        for e in self.graph.out.get(node_id, []):
            node = self.graph.nodes.get(e.target)
            if e.outcome == "fail" and isinstance(node, AgentNode) and self._role_of(node) == "coder":
                return node, e
        return None

    async def _stale_branch(self, step: StepRecord, result: CheckRunResult, check_path: str, script: Path) -> bool:
        """A test check fails on tests that pass on current main, and the branch is behind main (#370): the failures
        come from a stale branch. Merge main in and run the check again; a conflict goes to the Coder as a task.
        True when that is queued. Once per main sha per run; never raises."""
        r, git, svc = self.record, self.env.ports.git, self.env.baseline
        base = r.base_branch
        run_ids = result.failed_tests
        if (git is None or svc is None or not base or step.check_kind != "test" or not run_ids
                or r.stack_on is not None or r.kind not in ("issue", "feedback") or not self.worktree.exists()):
            return False
        try:
            async with self.env.git("fetching the base"):
                await asyncio.to_thread(git.fetch, base)
                main_sha = await asyncio.to_thread(git.rev_parse, f"origin/{base}")
                if main_sha in r.main_merges:
                    return False
                behind = await asyncio.to_thread(git.behind_commits, f"origin/{base}", "HEAD", self.worktree)
        except GitError as exc:
            log.info("stale-branch check of %s skipped: %s", step.node_name, exc)
            return False
        if not behind:
            return False
        try:
            inputs = await self._check_inputs(step, script)
            main = await self._check_on(main_sha, step, check_path, inputs) if inputs is not None else None
        except Exception as exc:  # noqa: BLE001 - no answer from main: the usual analysis decides
            log.info("main's result for %s unavailable: %s", step.node_name, exc)
            return False
        if main is None or main.status not in ("pass", "fail"):
            return False
        if main.status == "fail":
            main_ids = usable_base_ids(main, classify_base(main))
            if not main_ids or any(i in set(main_ids) for i in run_ids):
                return False  # some of the failures are main's too: the baseline path handles them
        r.main_merges.append(main_sha)  # one try per main sha, whatever happens next
        try:
            async with self.env.git("merging the base into a branch"):
                conflicted, kept = await self._merge_main(git, base)
        except RunFailure as exc:
            self._event("warning", f"Could not merge {base} into the branch: {exc}", step=step.id)
            self._save()
            return False
        step.summary = (f"{len(run_ids)} failing test{'s' if len(run_ids) != 1 else ''} pass on {base}; "
                        f"the branch is {len(behind)} commit{'s' if len(behind) != 1 else ''} behind it")
        if not conflicted:
            r.base_sha = main_sha  # the diff of the run starts at the new base: main's changes are not this branch's
            self._diff_snap = None
            self._event("info", f"{step.node_name}: the failing tests pass on {base}. Merged {base} "
                                f"({main_sha[:7]}) into the branch{_kept_text(kept)}; running the check again", step=step.id)
            r.frontier.append(Activation(node_id=step.node_id, parents=[step.id]))
            self._flaky_reruns.add(step.id)  # queued here: the fail edge is not followed
            self._save()
            return True
        found = self._fail_coder(step.node_id)
        if found is None:
            self._event("warning", f"Merging {base} conflicts in {len(conflicted)} file(s) and no Coder follows "
                                   f"{step.node_name}", step=step.id)
            try:
                await asyncio.to_thread(git.reset_hard, self.worktree, "HEAD")
            except GitError as exc:
                self._event("warning", f"Could not undo the conflicted merge of {base}: {exc}", step=step.id)
            return False
        coder, edge = found
        self._conflict_files = list(conflicted)
        # moves now, before the Coder commits the merge: if the Coder fails or is parked, the diff shows main's changes
        r.base_sha = main_sha
        self._diff_snap = None
        self._node_change[coder.id] = self._merge_main_task(base, behind, conflicted, run_ids, kept)
        self._event("info", f"{step.node_name}: the failing tests pass on {base}, but merging it conflicts in "
                            f"{len(conflicted)} file(s): the Coder resolves them", step=step.id)
        r.frontier.append(Activation(node_id=coder.id, via_edge=edge.id, parents=[step.id]))
        self._flaky_reruns.add(step.id)
        self._save()
        return True

    @staticmethod
    def _merge_main_task(
        base: str, behind: list[tuple[str, str]], conflicted: list[str], failing: list[str], kept: list[str],
    ) -> str:
        """The Coder's task for a branch whose merge of main conflicts: `failing` tests that main fixed, or none."""
        commits = "\n".join(f"- `{sha[:7]}` {subject}" for sha, subject in behind[:15]) +(f"\n- … and {len(behind) - 15} more" if len(behind) > 15 else "")
        names = "\n".join(f"- `{f}`" for f in conflicted)
        tests = "\n".join(f"- `{t}`" for t in failing[:20])
        return (
            "**Merge main and resolve the conflicts.** "
            + (f"The tests below fail on this branch but pass on current `{base}`: the branch is behind it."
               if failing else f"`{base}` got new commits while you worked, and they conflict with this branch.")
            + f" mifal started `git merge origin/{base}` in the worktree and it "
            f"conflicts. Resolve the conflict markers in these files, keep {'what main fixed' if failing else 'the intent of both sides'}, "
            f"run the tests and commit the merge (do not rebase or reset).\n\nConflicted files:\n{names}\n\n"
            + ("Resolved already by keeping the lines of both sides, look at them once:\n" + "\n".join(f"- `{f}`" for f in kept) + "\n\n" if kept else "")
            + f"Commits on `{base}` that the branch does not have:\n{commits}"
            + (f"\n\nFailing tests:\n{tests}" if failing else "")
        )

    async def _baseline(
        self, step: StepRecord, result: CheckRunResult, check_path: str, script: Path,
    ) -> tuple[BaselineRef | None, CheckRunResult | None]:
        """The same check on the base commit (cached per commit); the ref is recorded on the step, None = no service.
        #472: main's finished CI answers first; the rest runs on the base as the failed tests only, with a time limit."""
        r, svc = self.record, self.env.baseline
        if svc is None or not r.base_sha:
            return None, None
        base: CheckRunResult | None = None
        t0 = time.monotonic()
        ids = list(result.failed_tests or []) if step.check_kind == "test" else []
        mci = getattr(svc, "main_ci", None)
        ci = await mci.answer(self.env.ports.github, r.base_sha, ids) if ids and mci is not None else None
        if ci is not None and not ci.unknown:
            return self._ci_baseline(step, ci, t0)
        todo = ci.unknown if ci is not None else ids
        try:
            inputs = await self._check_inputs(step, script, todo or None)
            if inputs is None:  # no selected test exists on the base commit: nothing to compare with
                if ci is not None and ci.failed:
                    return self._ci_baseline(step, ci, t0)
                step.baseline = BaselineRef(base_sha=r.base_sha, status="unavailable")
                return step.baseline, None
            base = await self._watch_baseline(step, check_path, inputs, ids)
        except _BaselineTimeout:
            step.baseline = BaselineRef(
                base_sha=r.base_sha, status="unavailable", timed_out=True, duration_ms=int((time.monotonic() - t0) * 1000))
            return step.baseline, None
        except Exception as exc:  # noqa: BLE001 - unavailable: the heuristics decide alone
            log.info("baseline of %s unavailable: %s", step.node_name, exc)
        if ci is not None and ci.failed:
            return self._merge_ci(step, ci, base, t0)
        if base is None:
            step.baseline = BaselineRef(base_sha=r.base_sha, status="unavailable", duration_ms=int((time.monotonic() - t0) * 1000))
            return step.baseline, None
        step.baseline = BaselineRef(
            base_sha=r.base_sha, status=base.status, summary=base.summary,
            category=classify_base(base) if base.status == "fail" else None,
            duration_ms=int((time.monotonic() - t0) * 1000),
        )
        self.redactor.write_text(self.paths.step_dir(r.ticket, r.seq, step.id) / BASELINE_JSON, base.model_dump_json(indent=1))
        return step.baseline, base

    def _ci_baseline(
        self, step: StepRecord, ci: main_ci.MainCiAnswer, t0: float,
    ) -> tuple[BaselineRef, CheckRunResult]:
        """The base's result when main's CI answers every id: red for the ids it fails, green otherwise."""
        sha = (self.record.base_sha or "")[:7]
        failed = list(ci.failed)
        text = (f"main's CI ({sha}): {len(failed)} of these tests fail there" if failed
                else f"main's CI ({sha}): these tests pass there")
        res = CheckRunResult(
            status="fail" if failed else "pass", summary=text, failed_tests=failed,
            duration_ms=int((time.monotonic() - t0) * 1000))
        step.baseline = BaselineRef(
            base_sha=self.record.base_sha or "", status=res.status, summary=text,
            failed_tests=failed or None, source="ci", duration_ms=res.duration_ms)
        return step.baseline, res

    def _merge_ci(
        self, step: StepRecord, ci: main_ci.MainCiAnswer, local: CheckRunResult | None, t0: float,
    ) -> tuple[BaselineRef | None, CheckRunResult | None]:
        """Main's CI failed some ids, the local run answered the rest (or did not): one base result."""
        extra = usable_base_ids(local, classify_base(local)) if local is not None else None
        merged = CheckRunResult(
            status="fail", summary=f"{len(ci.failed) + len(extra or [])} of these tests fail on main",
            failed_tests=list(dict.fromkeys([*ci.failed, *(extra or [])])),
            duration_ms=int((time.monotonic() - t0) * 1000))
        step.baseline = BaselineRef(
            base_sha=self.record.base_sha or "", status="fail", summary=merged.summary,
            failed_tests=merged.failed_tests, source="ci" if not extra else "local", duration_ms=merged.duration_ms)
        return step.baseline, merged

    async def _watch_baseline(
        self, step: StepRecord, check_path: str, inputs: tuple[str, dict[str, str]], ids: list[str],
    ) -> CheckRunResult | None:
        """#472: wait for the baseline run, show what it does on the step (summary and `waiting_on`), and stop it after
        `baseline_timeout_min`: raises `_BaselineTimeout` and the step goes on as "no baseline" (a code failure)."""
        r, svc = self.record, self.env.baseline
        assert svc is not None and r.base_sha
        digest, env = inputs
        sha, sha12 = r.base_sha, r.base_sha[:12]
        limit_s = self.env.settings.baseline_timeout_min * 60.0
        started, since = _clock(), utc_now_iso()
        previous = step.summary
        head = f"Tests done: {len(ids)} failed" if ids else f"Tests done: {previous}"
        task = asyncio.ensure_future(svc.get(
            sha, check_path, digest, env=env, timeout_s=r.limits.check_timeout_s,
            use_slot=step.check_kind not in UNSLOTTED_KINDS))
        shown: tuple[Any, ...] | None = None
        timed_out = False
        try:
            while True:
                done, _ = await asyncio.wait({task}, timeout=_poll_s)
                if done:
                    return task.result()
                elapsed = _clock() - started
                if elapsed >= limit_s:
                    timed_out = True
                    break
                snap = progress.snapshot(self.env.project.root, BASELINE_TICKET, 0, sha12) or {}
                waiting = snap.get("state") == "waiting"
                counts = bool(snap.get("has_counts"))
                minutes = int(elapsed // 60)
                key = (waiting, snap.get("ahead"), snap.get("done"), snap.get("total"), snap.get("failed"), minutes)
                if key == shown:
                    continue
                shown = key
                step.waiting_on = WaitingOn(
                    kind="baseline", sha=sha12, since=since, ahead=snap.get("ahead") if waiting else None,
                    done=snap.get("done") if counts else None, total=snap.get("total") if counts else None,
                    failed=snap.get("failed") if counts else None)
                step.summary = f"{head}. Checking them on main ({sha[:7]}): {_baseline_state(snap, waiting, counts, minutes)}"
                self._save(step)
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            if step.waiting_on is not None:
                step.waiting_on = None
                step.summary = previous
        if timed_out:
            step.failure_category = "code"
            step.summary = (f"{previous} · no baseline: it took over {self.env.settings.baseline_timeout_min} min; "
                            f"the {len(ids) or 'failing'} test failures count as the branch's")
            self._event("info", f"{step.node_name}: {step.summary}", step=step.id)
            self._save(step)
            raise _BaselineTimeout()
        return None

    def _check_tail(self, step: StepRecord) -> str:
        """The failing output of a check step (result details, else its logs), for briefs and reviews."""
        d = self.paths.step_dir(self.record.ticket, self.record.seq, step.id)
        try:
            res = CheckRunResult.model_validate_json((d / RESULT_JSON).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            res = None
        parts: list[str] = []
        if res is not None:
            parts += [str(v) for v in res.details.values() if isinstance(v, str) and v.strip()]
            parts += [res.error or ""]
        if not any(p.strip() for p in parts):
            parts = [_read_text(d / STDERR_LOG), _read_text(d / STDOUT_LOG)]
        return _tail_text("\n".join(p for p in parts if p.strip()))

    def _no_progress(self, step: StepRecord) -> tuple[str, StepRecord, str, str] | None:
        """A Coder that ran because a check failed and changed nothing is an environment problem for that check."""
        if step.role != "coder" or step.commit is not None or step.status != "succeeded":
            return None
        parent = self._parent_step(step)
        if parent is None or parent.node_type != "check" or parent.outcome != "fail" or step.node_id == parent.node_id:
            return None
        proof = self.record.fix_proof
        if proof is not None and proof.round_step == parent.id:  # the proof round: no change is an answer, not a broken check
            return None
        if not isinstance(self.graph.nodes.get(parent.node_id) if self.graph else None, CheckNode):
            return None
        if parent.check_kind == "ci":  # no Repair step for CI (#393): the next round's CI step says why it is still red
            return None
        parent.failure_category = "environment"
        self._save(parent)
        return parent.node_id, parent, f"The Coder changed nothing after {parent.node_name} failed", self._check_tail(parent)

    # ---- environment problems: repair once, then ask (docs/repo-knowledge.md §6) ---------------------------------

    async def _environment_problem(
        self, target: str, reason: str, *, failed: StepRecord | None, tail: str = "",
    ) -> bool:
        """First time for `target`: a Repair step, whose fix re-activates the check (or re-runs setup). Otherwise, or
        when the repair finds no fix, an Environment review. True when the target is running again (no review)."""
        r = self.record
        diagnosis: str | None = None
        env_needed: list[str] = []
        seen = env_problems.Seen(0)
        if r.repairs.get(target, 0) == 0:
            error_text = tail if tail.strip() else reason
            seen = await self._env_seen(target, failed, error_text)
            repair, out, fixed = await self._run_repair(target, reason, failed, tail, seen=seen.text())
            if out is None or out.verdict != "flake":  # a flake belongs to the flaky registry (#243), not here
                seen = await self._note_env_problem(target, failed, error_text, repair, out) or seen
            if fixed:
                if target != SETUP_TARGET:
                    r.frontier.append(Activation(node_id=target, parents=[repair.id]))
                    self._save()
                return True
            if (out is not None and out.verdict == "flake" and target != SETUP_TARGET and failed is not None
                    and target not in r.flake_reruns):
                # a flake: nothing to fix, run the same check once more instead of asking a person
                r.flake_reruns[target] = failed.id
                await self._record_local_flakes(repair, self._failing_ids_of(failed), "repair", [failed])
                r.frontier.append(Activation(node_id=target, parents=[repair.id], rerun="flake"))
                self._event("info", f"Rerunning {failed.node_name} once: the repair classed the failure as a flake",
                            step=repair.id)
                self._save()
                return True
            if out is not None:
                diagnosis, env_needed = out.diagnosis_md, list(out.env_needed)
        parts = [reason.strip()] + ([f"```\n{_tail_text(tail)}\n```"] if tail.strip() else [])
        first = next((s for s in r.steps if s.id == r.flake_reruns.get(target)), None)
        if first is not None and failed is not None and first.id != failed.id:  # the flake rerun failed too: both
            diagnosis = (f"{diagnosis.strip()}\n\n" if diagnosis else "") + (
                f"### First failure ({first.id})\n\n```\n{_tail_text(self._check_tail(first))}\n```\n\n"
                f"### Failure of the rerun ({failed.id})\n\n```\n{_tail_text(tail)}\n```")
        if first is not None and first.flaky_known:
            names = "\n".join(f"- `{t}`" for t in first.flaky_known)
            diagnosis = (f"{diagnosis.strip()}\n\n" if diagnosis else "") + f"### Known flaky tests\n\n{names}"
        text = diagnosis or "\n\n".join(parts)
        if seen.text():
            text = f"**{seen.text()}**\n\n{text}"
        await self._environment_review(target, failed, text, env_needed)
        return False

    def _env_target(self, target: str, failed: StepRecord | None) -> str:
        return env_problems.target_of(
            failed.check_kind if failed else None, failed.node_name if failed else None, is_setup=target == SETUP_TARGET)

    async def _env_seen(self, target: str, failed: StepRecord | None, error_text: str) -> env_problems.Seen:
        """What was seen of this problem before the repair (its cause is not known yet). Never raises."""
        try:
            return await asyncio.to_thread(
                env_problems.lookup, self.env.engine, self._env_target(target, failed),
                env_problems.first_error_line(error_text))
        except Exception as exc:  # noqa: BLE001 - counting must never fail the run
            log.warning("could not look up the environment problem: %s", exc)
            return env_problems.Seen(0)

    async def _note_env_problem(
        self, target: str, failed: StepRecord | None, error_text: str, repair: StepRecord, out: RepairOutput | None,
    ) -> env_problems.Seen | None:
        """Count this occurrence; the third in 14 days opens one Backlog ticket for the cause, later ones comment on it
        (once a day). Never raises: the run must not fail because of the ticket."""
        r, engine = self.record, self.env.engine
        try:
            et = self._env_target(target, failed)
            cause = out.cause if out is not None else "unknown"
            # the DB and the GitHub issue are persistent and maybe public: never hold raw secrets
            error_text = self.redactor.text(error_text)
            sig = env_problems.signature(et, cause, env_problems.first_error_line(error_text))
            now = datetime.now(timezone.utc)
            hub = self.env.ports.github
            known = await asyncio.to_thread(env_problems.ticket_number, engine, sig)
            if known and hub is not None:
                try:
                    if (await asyncio.to_thread(hub.get_issue, known)).state == "closed":
                        await asyncio.to_thread(env_problems.ticket_closed, engine, sig, now - timedelta(microseconds=1))
                except GitHubError as exc:
                    log.warning("could not read the environment-problem ticket #%s: %s", known, exc)
            did = self.redactor.text((repair.repair.applied_summary if repair.repair is not None else "") or (
                "no fix applied" if out is not None else "the repair agent failed"))
            diagnosis = self.redactor.text(out.diagnosis_md) if out is not None else ""
            rec = await asyncio.to_thread(
                lambda: env_problems.record(
                    engine, target=et, cause=cause, error_text=error_text, ticket=r.ticket, run_seq=r.seq,
                    step_id=repair.id, repair=did, diagnosis=diagnosis, now=now))
            seen, number = rec.seen, rec.seen.ticket
            if hub is None:
                return seen
            if rec.open_ticket:
                occs = await asyncio.to_thread(env_problems.occurrences, engine, rec.signature, now)
                marker = env_problems.MARKER.format(rec.signature)
                existing = next((i for i in await asyncio.to_thread(hub.list_open_issues) if marker in i.body), None)
                if existing is not None:  # a crash lost the row of a ticket that exists
                    number = existing.number
                else:
                    await asyncio.to_thread(hub.ensure_labels, [("bug", "d73a4a", "Something is not working")])
                    issue = await asyncio.to_thread(
                        hub.create_issue, env_problems.ticket_title(et, occs[-1].line),
                        env_problems.ticket_body(rec.signature, occs), env_problems.LABELS)
                    number = issue.number
                    triage_mod.mark_mifal_created(engine, number)
                    self._event("info", f"Opened #{number}: {issue.title}", step=repair.id)
                await asyncio.to_thread(env_problems.set_ticket, engine, rec.signature, number, now)
                return env_problems.Seen(rec.seen.count, number)
            if rec.comment and number:
                occs = await asyncio.to_thread(env_problems.occurrences, engine, rec.signature, now)
                await asyncio.to_thread(hub.create_comment, number, env_problems.comment_body(occs[-1], rec.seen.count))
                await asyncio.to_thread(env_problems.mark_comment, engine, rec.signature, now)
            return seen
        except Exception as exc:  # noqa: BLE001 - the run must not fail because of the ticket
            log.warning("could not note the environment problem of %s: %s", target, exc)
            return None

    def _drop_stale_web_holds(self) -> None:
        """#713: a call held when the server stopped has no one waiting for it any more; its open request goes, unless the
        run is parked at a "Web access" step (that one is answered on the screen)."""
        r = self.record
        if any(s.status == "waiting" and s.review is not None and s.review.kind == "web_access" for s in r.steps):
            return
        stale = [q for q in r.web_requests if q.status == "open" and q.source == "hook"]
        if stale:
            r.web_requests = [q for q in r.web_requests if q not in stale]
            self._event("info", "Dropped web access requests left open by a stopped run: " + ", ".join(q.host for q in stale))

    async def _web_park(self, step: StepRecord) -> None:
        """#713: the agent step ended on a host nobody answered in time: a synthetic "Web access" step waits with the
        open requests. The answer re-queues the agent node, which resumes the agent's session."""
        r = self.record
        asked = web_req.open_requests(r)
        ws = self._new_step(Activation(node_id=step.node_id, parents=[step.id]), ("review", "Web access", None, None))
        review = StepReview(kind="web_access", source_step=step.id, target=step.node_id, web_hosts=[q.model_copy() for q in asked])
        await self._wait_for_answer(ws, review, web_req.render_park_md(asked))

    def _web_resume_prompt(self) -> str:
        """What a resumed session is told: the owner answered; carry on where it stopped."""
        return (
            "The owner answered your web access request." + self._web_resume_note()
            + "\n\nCarry on from where you stopped. A denied host stays denied: do not try to reach it another way, "
            "and list what you could not verify in your handoff."
        )

    def _web_resume_note(self) -> str:
        r = self.record
        parts = []
        if r.web_hosts:
            parts.append("Allowed for this run: " + ", ".join(r.web_hosts) + ".")
        if r.web_denied:
            parts.append("The owner denied: " + ", ".join(r.web_denied) + ".")
        return ("\n\n" + " ".join(parts)) if parts else ""

    def answer_web(self, choices: list[WebChoice]) -> list[web_req.WebHostRequest]:
        """#713: the owner answered open requests of the running step: apply them and wake the held calls."""
        done = web_req.apply_choices(self.record, choices, config_path=self.env.project.config_path, ticket=self.record.ticket)
        self._event("info", "Web access answered: " + ", ".join(f"{q.host} {q.status}" for q in done))
        self._save()
        for b in list(self._web_brokers):
            b.release(done)
        return done

    def _apply_web_choices(self, review: StepReview) -> None:
        """Apply the choices that came with a review answer (the plan screen, or the parked Web access step)."""
        if not review.web_choices:
            return
        try:
            done = web_req.apply_choices(
                self.record, review.web_choices, config_path=self.env.project.config_path, ticket=self.record.ticket,
            )
        except web_req.WebAnswerError as exc:
            self._event("warning", f"Web access answer not applied: {exc}", step=review.source_step)
            return
        self._event("info", "Web access answered: " + ", ".join(f"{q.host} {q.status}" for q in done))

    def _web_denied_at_once(self, host: str) -> None:
        """Never ask: the log row of a website that was denied without asking."""
        never_ask.log_row(self.env, int(self.record.ticket), "decided", f"#{self.record.ticket}: kept {host} blocked and went on without it")

    def _note_plan_hosts(self, step: StepRecord, plan_md: str) -> None:
        """#713: the hosts the plan lists under "Web access needed" that are not allowed yet become open requests: the
        plan-approval screen shows them, or (no review) the owner sees them in attention while the Coder starts."""
        web = self._web_access("coder")
        if web is None or not web.ask:
            return
        r = self.record
        known = web.with_hosts(list(r.web_hosts))
        for host, why in web_access_mod.parse_plan_hosts(plan_md):
            if known.host_allowed(host) or host in r.web_denied:
                continue
            before = len(r.web_requests)
            web_req.add_request(
                r, host, url=host, role="planner", step_id=step.id, node_id=step.node_id, node_name=step.node_name,
                reason=why, source="plan",
            )
            if len(r.web_requests) != before:
                self._event("info", f"The plan needs to read {host}", kind="web.request", host=host, step=step.id)
                if self._autonomous:  # nobody is asked: it stays blocked
                    web_req.apply_choices(r, [WebChoice(host=host, choice="deny")], config_path=None, ticket=r.ticket)
                    self._web_denied_at_once(host)
        self._save()

    async def _environment_review(self, target: str, failed: StepRecord | None, diagnosis: str, env_needed: list[str]) -> None:
        step = self._new_step(
            Activation(node_id=target, parents=[failed.id] if failed else []), ("review", "Environment problem", None, None)
        )
        review = StepReview(
            kind="environment", source_step=failed.id if failed else None, target=target, diagnosis_md=diagnosis.strip(),
            env_needed=[n for n in env_needed if n],
        )
        await self._wait_for_answer(step, review, render_review_md(review, None))

    def _repair_context(
        self, target: str, reason: str, failed: StepRecord | None, tail: str, seen: str = "",
    ) -> RepairBriefContext:
        r, env = self.record, self.env
        prof = self._profile()
        ctx = RepairBriefContext(
            project=env.project, run=r, target=target, name="Worktree setup" if target == SETUP_TARGET else (
                failed.node_name if failed else target), reason=reason, output_tail=tail, profile=prof,
            allowed_env=sorted(self._allowed), worktree=self.worktree, issue=self._issue, seen=seen,
            **self._brain_context(
                self._relevance_text(), role="repairer",
                files=list(dict.fromkeys([*brain_pack.paths_in_text(tail), *self._pack_files("planner", [], False)])),
                failure_text=tail,
            ),
        )
        if target == SETUP_TARGET:
            ctx.command = prof.install.command if prof is not None and prof.install is not None else ""
        elif failed is not None:
            ctx.kind, ctx.check_source, ctx.script_path = failed.check_kind, failed.check_source, failed.check_path
            if failed.check_path:
                ctx.script_text = _read_text(env.project.checks_dir / failed.check_path, 20_000)
            try:
                res = CheckRunResult.model_validate_json(
                    (self.paths.step_dir(r.ticket, r.seq, failed.id) / RESULT_JSON).read_text(encoding="utf-8")
                )
                ctx.command = str(res.details.get("command") or "")
            except (OSError, ValueError):
                pass
            ctx.baseline = failed.baseline
            if failed.baseline is not None:
                base = self.paths.step_dir(r.ticket, r.seq, failed.id) / BASELINE_JSON
                try:
                    ctx.baseline_tail = _tail_text("\n".join(
                        str(v) for v in CheckRunResult.model_validate_json(base.read_text(encoding="utf-8")).details.values()
                        if isinstance(v, str)
                    ), 1500)
                except (OSError, ValueError):
                    pass
        coder = next((s for s in sorted(r.steps, key=lambda s: s.index, reverse=True) if s.role == "coder"), None)
        if coder is not None:
            ctx.coder_summary = _read_text(self.paths.step_dir(r.ticket, r.seq, coder.id) / OUTPUT_MD, 6000)
        try:
            ctx.other_env = sorted(c.name for c in envvars.env_candidates(env.project) if c.in_dotenv and not c.allowed)
        except Exception:  # noqa: BLE001
            pass
        if ctx.brain_pack is None:  # with a pack the failure picks the notes (toggle `mifal-260-brain-pack`)
            ctx.failure_notes = self._failure_notes(ctx.command, tail)
        return ctx

    async def _run_repair(
        self, target: str, reason: str, failed: StepRecord | None, tail: str, seen: str = "",
    ) -> tuple[StepRecord, RepairOutput | None, bool]:
        """The synthetic Repair step. Returns (step, its output, whether a fix was applied and the target can run)."""
        r, env = self.record, self.env
        is_setup = target == SETUP_TARGET
        name = "Repair setup" if is_setup else f"Repair {failed.node_name if failed else target}"
        step = self._new_step(Activation(node_id=target, parents=[failed.id] if failed else []), ("repair", name, None, None))
        step.role = "repairer"
        step.model = env.settings.default_model
        step_dir = self.paths.step_dir(r.ticket, r.seq, step.id)
        out: RepairOutput | None = None
        error: RunFailure | None = None
        try:
            brief_ctx = self._repair_context(target, reason, failed, tail, seen)
            result, out = await self._call_agent(
                step, brief=build_repair_brief(brief_ctx), role="repairer",
                meta=None, cwd=self.worktree, schema=REPAIR_SCHEMA, parse=_parse_repair, tools=list(REPAIRER_TOOLS),
                invalid_message=REPAIR_INVALID, brain_shown=self._brain_shown(vars(brief_ctx), brief_ctx.failure_notes),
            )
        except RunFailure as f:
            if f.reason in ("limit:run_cost", "usage_limit"):
                raise
            error = f
            step.error = RunError(reason=f.reason, message=f.message, step=step.id)
        r.repairs[target] = r.repairs.get(target, 0) + 1
        await self._discard_repair_changes(step)
        record = RepairRecord(target=target, output=out)
        step.repair = record
        applied = False
        if out is not None:
            self.redactor.write_text(step_dir / REPAIR_JSON, out.model_dump_json(indent=1))
            self.redactor.write_text(step_dir / OUTPUT_MD, out.diagnosis_md)
            step.files.output = OUTPUT_MD
            applied = await self._apply_fix(step, step_dir, record, out, failed)
            self._offer_learnings(step, out, failed)
        step.outcome = "done"
        step.summary = (
            record.applied_summary or (first_line_summary(out.diagnosis_md) if out is not None else "")
            or (f"The repair agent failed: {error.message}" if error else "")
        )
        self._finish_step(step, "failed" if error is not None else "succeeded", step.error)
        self._check_cost(step)
        return step, out, applied

    async def _discard_repair_changes(self, step: StepRecord) -> None:
        """The repairer must not change the repo; whatever it left in the worktree is thrown away."""
        git = self.env.ports.git
        if git is None:
            return
        try:
            if await asyncio.to_thread(git.discard_changes, self.worktree):
                self._event("info", "Discarded changes the repairer left in the worktree", step=step.id)
        except Exception as exc:  # noqa: BLE001
            log.warning("could not discard repair changes: %s", exc)

    async def _apply_fix(
        self, step: StepRecord, step_dir: Path, record: RepairRecord, out: RepairOutput, failed: StepRecord | None,
    ) -> bool:
        env = self.env
        command = (out.command or "").strip()
        target = record.target
        try:
            if out.fix == "check_command" and command and target != SETUP_TARGET and failed is not None:
                path, diff = await asyncio.to_thread(self._rewrite_check, failed, command)
                self.redactor.write_text(step_dir / DIFF_PATCH, diff)
                step.files.diff = DIFF_PATCH
                record.check_path = path
                record.applied_summary = f"Rewrote {path}: {command}"
                record.applied = True
            elif out.fix == "install_command" and command:
                await asyncio.to_thread(repo_profile.set_install, env.project, command)
                record.applied_summary = f"Changed the install command: {command}"
                record.applied = True
                self._event("info", record.applied_summary, step=step.id)
                if (failure := await self._ensure_setup(force=True)) is not None:
                    self.record.repairs[SETUP_TARGET] = max(self.record.repairs.get(SETUP_TARGET, 0), 1)
                    record.applied = False
                    record.applied_summary = f"The new install command failed: {failure[0]}"
        except Exception as exc:  # noqa: BLE001 - a fix that cannot be applied goes to the person
            log.warning("could not apply the repair of %s: %s", target, exc)
            record.applied, record.applied_summary = False, f"Could not apply the fix: {exc}"
        if record.applied:
            self._event("info", record.applied_summary, step=step.id)
        return record.applied

    def _rewrite_check(self, failed: StepRecord, command: str) -> tuple[str, str]:
        with Session(self.env.engine) as s:
            return repo_profile.apply_check_fix(
                self.env.project, s, failed.check_kind, failed.check_path, command, failed.check_source,
                explorer.repo_name(self.env.project),
            )

    def _explorer_brain(self) -> tuple[brain.Vault, str, Redactor] | None:
        """(vault, repo, redactor) the explorer writes its raw entries to; None when the repo has no name."""
        try:
            repo = librarian.repo_name(self.env)
            return (librarian.vault_of(self.env), repo, self.redactor) if repo else None
        except Exception:  # noqa: BLE001 - the brain never fails the explorer
            log.warning("could not resolve the brain for the explorer", exc_info=True)
            return None

    def _offer_learnings(self, step: StepRecord, out: RepairOutput, failed: StepRecord | None = None) -> None:
        """Each learning of the repair agent becomes a raw brain entry (redacted, with its source) and wakes the
        librarian. No vault or repo: logged and dropped. Never fails the run."""
        if not out.learnings:
            return
        r = self.record
        try:
            repo = librarian.repo_name(self.env)
            if repo is None:
                log.info("dropping %d repair learnings: no repo name for the brain", len(out.learnings))
                return
            vault = librarian.vault_of(self.env)
            target = step.repair.target if step.repair is not None else ""
            check = (failed.check_kind if failed is not None and failed.check_kind else None) or target
            source = (
                f"Source: ticket #{r.ticket}" + (f" ({r.issue.title})" if r.issue else "")
                + f", run {r.seq}, step {step.id} {step.node_name}, check {check}"
            )
            written = 0
            for d in out.learnings[:_MAX_LEARNINGS]:
                if not d.title.strip() or not d.body_md.strip():
                    continue
                where = f"destination: {d.destination}" + (f", section: {d.section}" if d.section else "")
                vault.write_raw(
                    "inbox", d.title.strip()[:120], f"{d.body_md.strip()}\n\n({where})\n\n{source}", repo=repo,
                    redactor=self.redactor, extra={"origin_tickets": [int(r.ticket)], "origin_authors": retro.origin_authors(self)},
                )
                written += 1
            if written:
                self.env.bus.brain()
                librarian.schedule(self.env, repo)
        except Exception as exc:  # noqa: BLE001 - best effort
            log.warning("could not store repair learnings: %s", exc)

    # ---- worktree setup (docs/repo-knowledge.md §4) ------------------------------------------------------------

    async def _setup_phase(self) -> bool:
        """Install in the worktree when needed. True when the run must park (an Environment review is waiting)."""
        r = self.record
        if any(a.node_id == SETUP_TARGET for a in r.frontier):  # an interrupted setup repair
            r.frontier = [a for a in r.frontier if a.node_id != SETUP_TARGET]
            self._force_setup = True
        force, self._force_setup = self._force_setup, False
        failure = await self._ensure_setup(force=force)
        if failure is None:
            return False
        reason, tail = failure
        return not await self._environment_problem(SETUP_TARGET, reason, failed=None, tail=tail)

    async def _setup_fingerprint(self, prof: Any) -> str:
        git, r = self.env.ports.git, self.record
        if git is None:
            return ""
        ref = r.branch or f"origin/{r.base_branch or 'main'}"
        try:
            return await asyncio.to_thread(repo_profile.setup_fingerprint, git, ref, repo_profile.setup_globs(prof))
        except Exception as exc:  # noqa: BLE001
            log.info("could not fingerprint the setup files: %s", exc)
            return ""

    async def _ensure_setup(self, force: bool = False) -> tuple[str, str] | None:
        """Run `profile.install` in the worktree unless its marker matches. None = fine, else (reason, log tail)."""
        r = self.record
        prof = self._profile()
        if prof is None or prof.install is None or not prof.install.command.strip():
            return None
        command = prof.install.command.strip()
        fingerprint = await self._setup_fingerprint(prof)
        marker = self.paths.ticket_dir(r.ticket) / SETUP_MARKER
        try:
            known = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            known = {}
        if not force and known.get("fingerprint") == fingerprint and known.get("command") == command:
            return None
        rec = SetupRecord(status="running", command=command, started_at=now_iso(), log=SETUP_LOG)
        r.setup = rec
        self._event("info", f"Setting up the worktree: {command}")
        self._save()
        res = await run_shell(
            command, cwd=self.worktree, env=self._check_env(self.run_dir), timeout_s=r.limits.check_timeout_s,
            keep_running=True,  # #1482: a setup may start a database that later checks need
        )
        self.redactor.write_text(self.run_dir / SETUP_LOG, res.output)
        rec.exit_code, rec.duration_ms = res.exit_code, res.duration_ms
        rec.status = "pass" if res.exit_code == 0 and not res.timed_out else "fail"
        rec.summary = (
            "Setup finished" if rec.status == "pass" else f"Setup timed out after {r.limits.check_timeout_s}s"
            if res.timed_out else f"Setup failed (exit code {res.exit_code})" if res.exit_code is not None
            else f"Setup could not start: {res.error}"
        )
        self._event("setup.finished", rec.summary, status=rec.status, exit_code=rec.exit_code)
        self._save()
        if rec.status == "pass":
            self.redactor.write_text(marker, json.dumps({"fingerprint": fingerprint, "command": command}))
            return None
        return f"The worktree setup `{command}` failed: {rec.summary}", self.redactor.text(_tail_text(res.output))

    # ---- baselines, re-verify ------------------------------------------------------------------------------

    def _prefetch_baselines(self) -> None:
        """Start computing the base commit's results for the cheap checks (lint, typecheck) the workflow uses.

        Never blocks the run. `test` and `build` baselines are lazy (issue #218): `BaselineService.get` computes them
        the first time such a check fails on the base, and the per-repo lock and cache share that run.
        """
        r, svc = self.record, self.env.baseline
        if svc is None or not r.base_sha or self.graph is None:
            return
        try:
            paths: set[str] = set()
            with Session(self.env.engine) as s:
                for n in self.graph.nodes.values():
                    if not isinstance(n, CheckNode) or n.check_kind not in CHEAP_BASELINE_KINDS:
                        continue
                    row = repo_profile.resolve_check(self.env.project, s, n.check_kind).check
                    if row is not None:
                        paths.add(row.path)
            if paths:
                svc.prefetch(
                    r.base_sha, sorted(paths), env=self._allowed, timeout_s=r.limits.check_timeout_s, use_slot=False,
                )
        except Exception as exc:  # noqa: BLE001 - an optimisation
            log.warning("baseline prefetch skipped: %s", exc)

    def _test_check_after(self, node_id: str) -> bool:
        """True when a `test` check is reachable from the node (cycles are allowed, so keep a visited set)."""
        if self.graph is None:
            return False
        seen, todo = {node_id}, [node_id]
        while todo:
            for e in self.graph.out.get(todo.pop(), []):
                if e.target in seen:
                    continue
                seen.add(e.target)
                n = self.graph.nodes.get(e.target)
                if isinstance(n, CheckNode) and n.check_kind == "test":
                    return True
                todo.append(e.target)
        return False

    async def _reverify(self) -> None:
        if self.env.reverify is None:
            return
        try:
            await self.env.reverify(True)
        except Exception as exc:  # noqa: BLE001
            log.info("re-verify check failed: %s", exc)

    # ---- step: join ------------------------------------------------------------------------

    async def _run_join(self, step: StepRecord) -> Outcome:
        by_id = {s.id: s for s in self.record.steps}
        arrived = [by_id[p] for p in step.parents if p in by_id]
        approved = sum(1 for s in arrived if s.status != "failed" and s.verdict in (None, "approve"))
        step.summary = f"{approved} of {len(arrived)} approved"
        reviewers = [s for s in arrived if s.role == "reviewer"]
        read, written = sum(s.tokens.cache_read for s in reviewers), sum(s.tokens.cache_write for s in reviewers)
        if read + written > 0:
            step.summary += f" · Reviewers: {_fmt_tokens(read)} tokens read from cache, {_fmt_tokens(written)} written"
        if approved == len(arrived):
            return "pass"
        if self.record.kind == "review" or self.graph is None:
            return "fail"
        # a failed join: merge the duplicates (always), then maybe check the blocking findings against the code
        step_dir = self.paths.step_dir(self.record.ticket, self.record.seq, step.id)
        groups = self._merge_join(step)
        finding_merge.save(step_dir, groups)
        node = self.graph.nodes.get(step.node_id)
        blocking = [g for g in groups if g.finding.severity == "blocking"]
        if isinstance(node, JoinNode) and node.check_blocking_findings and blocking:
            await self._check_findings(step, step_dir, groups)
        if self._mark_accepted(groups):
            finding_merge.save(step_dir, groups)
        self._record_findings()
        dismissed = [g for g in groups if not finding_merge.is_active(g)]
        left = [g for g in groups if finding_merge.is_active(g) and g.finding.severity != "nice_to_have"]
        if dismissed:
            n = len(dismissed)
            step.summary += f" · {n} blocking finding{'s' if n != 1 else ''} not confirmed"
        if dismissed and not left and not any(s.status == "failed" for s in arrived):
            return "pass"
        return "fail"

    def _mark_accepted(self, groups: list[finding_merge.MergedFinding]) -> bool:
        """#1243, #1485: a blocking or should-fix finding a person accepted in a "Nothing changed?" review no longer
        counts: its check says so."""
        changed = False
        for g in groups:
            if g.finding.severity not in ("blocking", "should_fix"):
                continue
            for a in self.record.accepted_findings:
                if finding_merge.same_accepted(g.finding, a):
                    g.finding.check = FindingCheck(status="not_confirmed", reason=f"Accepted by {a.by}: {a.why}")
                    changed = True
                    break
        return changed

    async def _check_findings(
        self, join: StepRecord, join_dir: Path, groups: list[finding_merge.MergedFinding],
    ) -> None:
        """The synthetic "Check findings" step: one read-only agent call that checks each blocking finding against the
        code. `not_confirmed` findings leave the fix brief; when the step fails, every finding stays as it was."""
        r, env = self.record, self.env
        step = self._new_step(Activation(node_id=join.node_id, parents=[join.id]), ("findings_check", "Check findings", None, None))
        step.role = "checker"
        step.model = env.settings.default_model
        step_dir = self.paths.step_dir(r.ticket, r.seq, step.id)
        asked = {i: g for i, g in enumerate(groups, 1) if g.finding.severity == "blocking"}
        answers: dict[int, Any] = {}
        error: RunFailure | None = None
        try:
            brief = build_findings_check_brief(
                env.project, r, r.issue.title if r.issue else "", [(i, g.finding) for i, g in asked.items()],
                accepted=finding_merge.accepted_lines(r.accepted_findings),
            )
            _, out = await self._call_agent(
                step, brief=brief, role="checker", meta=None, cwd=self.worktree, schema=FINDINGS_CHECK_SCHEMA,
                parse=_parse_findings_check, tools=list(CHECKER_TOOLS),
                invalid_message="The checker returned no valid answers",
                caps=(CHECK_MAX_TURNS, CHECK_TIMEOUT_S, CHECK_BUDGET_USD),
            )
            answers = {a.id: a for a in out.answers} if out is not None else {}
        except RunFailure as f:
            if f.reason in ("limit:run_cost", "usage_limit"):
                raise
            error = f
            step.error = RunError(reason=f.reason, message=f.message, step=step.id)
        report = FindingsCheckReport(error=error.message if error else None)
        if error is None:
            for i, g in asked.items():
                a = answers.get(i)  # a missing answer counts as unclear
                g.finding.check = FindingCheck(
                    status=a.status if a else "unclear",
                    reason=a.reason.strip() if a else "The checker gave no answer for this finding.",
                    looked_at=list(a.looked_at) if a else [],
                )
                report.findings.append(FindingsCheckGroup(
                    id=i, severity=g.finding.severity, summary=g.finding.summary, file=g.finding.file,
                    line=g.finding.line, reviewers=g.finding.reviewers, check=g.finding.check,
                ))
            finding_merge.save(join_dir, groups)
        self.redactor.write_text(step_dir / FINDINGS_CHECK_JSON, report.model_dump_json(indent=1))
        counts = {s: sum(1 for x in report.findings if x.check.status == s) for s in ("confirmed", "not_confirmed", "unclear")}
        step.outcome = "done"
        step.summary = (
            f"The check failed: {error.message}" if error
            else f"{counts['confirmed']} confirmed, {counts['not_confirmed']} not confirmed, {counts['unclear']} unclear"
        )
        self._finish_step(step, "failed" if error is not None else "succeeded", step.error)
        self._check_cost(step)

    # ---- step: end -------------------------------------------------------------------------

    async def _run_end(self, step: StepRecord) -> None:
        r = self.record
        assert r.issue is not None
        node = self.graph.nodes.get(step.node_id) if self.graph is not None else None
        if isinstance(node, EndNode) and not node.deliver:
            self._finish_research(step)
            return
        from .. import merge_manager  # late: the merge manager imports the runtime

        denv = DeliverEnv(paths=self.paths, git=self.env.ports.git, github=self.env.ports.github, emit=self._event, before_commit=self.contract_before_commit,
                          risk_rules=await asyncio.to_thread(merge_manager.get_risk_rules, self.env.engine),
                          autonomy=await asyncio.to_thread(self._autonomy))
        async with self.env.git("pushing a run"):
            if await self._move_before_delivery(step):
                return
            if r.kind != "feedback":
                await self._refresh_where_to_look()
            result = await deliver(denv, r, r.issue.title, self._ci_pushed_head())
        if r.risk_diff is not None and denv.risk_rules is not None and denv.risk_rules.mode != "off":
            from ..risk_diff import effective
            await self._apply_labels(lambda held: on_risk(held, effective(r.risk, r.risk_diff).level))
        r.pr = result.pr or r.pr
        r.verified_sha = result.sha or r.verified_sha
        await self._sync_parts(result.sha)
        step.summary = result.summary
        if (open_items := open_items_count(denv, r)) and r.kind != "review":
            step.summary += f" · {open_items} should-fix item{'s' if open_items != 1 else ''} open"
        self._finished = True

    async def _sync_parts(self, sha: str | None) -> None:
        """#1488: the delivered tree may bring a part the profile does not know: its rows are added at once (files only), its
        tests are tried in the background. Never fails the run."""
        r = self.record
        try:
            if r.branch and sha:
                await asyncio.to_thread(repo_profile.sync_parts, self.env.project, self.worktree, branch=r.branch)
                if self.env.parts_sync is not None:
                    self.env.parts_sync(r.branch, sha)
        except Exception as exc:  # noqa: BLE001
            log.warning("parts of %s after the delivery: %s", r.ticket, exc)

    def _coder_before_end(self, step: StepRecord) -> AgentNode | None:
        """The node of the latest Coder step that finished `done`: who gets a conflict found at the End step (it has no
        `fail` edge) and whose `done` edges run again after the branch was moved."""
        if self.graph is None:
            return None
        coder = max((s for s in self.record.steps if s.role == "coder" and s.node_type == "agent" and s.status == "succeeded"
                     and s.outcome == "done"), key=lambda s: s.index, default=None)
        node = self.graph.nodes.get(coder.node_id) if coder is not None else None
        return node if isinstance(node, AgentNode) else None

    async def _move_before_delivery(self, step: StepRecord) -> bool:
        """#1489: a run whose blocker merged while it worked moves onto the base branch before its PR opens, in a workflow
        without a `ci` step too (the CI step does the same move, `ci_node.move_before_push`). Call under the git lock.
        True when the End step delivers nothing now: the branch was rewritten, so the Coder's `done` edges run again (the
        checks, then the reviews), or the move conflicts and the Coder gets the files, with nothing pushed."""
        from . import ci_node  # late: the check node imports this module

        r, git = self.record, self.env.ports.git
        coder = self._coder_before_end(step)
        if git is None or coder is None or self.graph is None or r.kind not in ("issue", "feedback") or not self.worktree.exists():
            return False
        if r.base_sha is None or r.issue is None:
            return False
        if await self._git(git.rev_parse, "HEAD", self.worktree) == self._ci_pushed_head():
            return False  # a `ci` step moved the branch and passed on this very head
        await self.contract_before_commit()
        sha = await self._git(git.commit_all, self.worktree, branch_commit_message(r.issue.number, r.issue.title, FINAL_DETAIL))
        if sha:
            self._event("git.commit", f"Committed leftover changes {sha[:7]}", sha=sha)
        outcome, changed = await ci_node.move_before_push(self, step, self.worktree)
        if outcome == "fail":  # a conflict: `_conflict_to_coder` wrote the Coder's task
            self._node_why[coder.id] = f"moving the branch onto {r.base_branch} conflicts"
            r.frontier.append(Activation(node_id=coder.id, parents=[step.id]))
        elif changed:
            edges = [e for e in self.graph.out[coder.id] if e.outcome == "done"]
            if not edges:
                return False
            group = f"{coder.id}:done" if len(edges) > 1 else None
            r.frontier.extend(Activation(node_id=e.target, via_edge=e.id, parents=[step.id], group=group) for e in edges)
            step.summary = f"Moved onto {r.base_branch}: the checks run again before the PR opens"
            self._event("info", step.summary, step=step.id)
        else:
            return False
        self._flaky_reruns.add(step.id)  # queued here: no edge is followed and the run is not finished
        self._save()
        return True

    def _ci_pushed_head(self) -> str | None:
        """The commit the latest `ci` step of the run pushed and saw pass (#393); Done does not push it again."""
        ci = [s for s in self.record.steps if s.check_kind == "ci" and s.node_type == "check"]
        last = max(ci, key=lambda s: s.index, default=None)
        return last.ci_heads[0] if last is not None and last.ci_heads and last.status == "succeeded" and last.outcome == "pass" else None

    def _finish_research(self, step: StepRecord) -> None:
        """A research end: no push, no PR. The last agent's output becomes `research.md` of the run."""
        r = self.record
        source = next(
            (
                p for s in reversed(r.steps)
                if s.node_type == "agent" and s.status == "succeeded" and s.role != "planner"
                and (p := self.run_dir / "steps" / s.id / OUTPUT_MD).is_file() and p.read_text(encoding="utf-8").strip()
            ),
            None,
        )
        if source is None:
            raise RunFailure("invalid_output", "The research run produced no document", step.id)
        text = source.read_text(encoding="utf-8")
        if is_stub(text, RESEARCH_MIN):
            raise RunFailure("invalid_output", "The research document is empty or a placeholder", step.id)
        self.redactor.write_text(self.run_dir / RESEARCH_MD, text)
        step.summary = "research document ready"
        self._event("info", "Research document ready", step=step.id)
        self._finished = True

    # ---- explore pipeline ------------------------------------------------------------------

    @property
    def explore_worktree(self) -> Path:
        return self.paths.worktree(EXPLORE_TICKET)

    async def _prepare_explore_worktree(self) -> Path:
        """Fetch, then a throwaway worktree detached at `origin/<base>` (the main checkout is never touched)."""
        r, env = self.record, self.env
        git, gh = env.ports.git, env.ports.github
        if git is None:
            return env.project.root  # not a git repository: read-only exploring, nothing to verify against
        base = env.settings.base_branch or (await self._gh(gh.repo)).default_branch if gh is not None else (
            env.settings.base_branch or "main"
        )
        async with env.git("fetching the base for a run"):
            await self._git(git.fetch, base)
            r.base_branch = base
            r.base_sha = await self._git(git.rev_parse, f"origin/{base}")
            await self._git(git.ensure_detached_worktree, self.explore_worktree, r.base_sha)
        self._save()
        return self.explore_worktree

    async def _remove_explore_worktree(self) -> None:
        git = self.env.ports.git
        if git is None or not self.explore_worktree.exists():
            return
        try:
            await asyncio.to_thread(git.remove_worktree, self.explore_worktree)
        except Exception as exc:  # noqa: BLE001 - best effort
            log.info("could not remove the explore worktree: %s", exc)

    def _write_explore_ci(self, step_dir: Path, mode: str, cwd: Path) -> tuple[bool, list[str]]:
        """A re-verify of a repo whose CI runs the full suite on pull requests verifies `test` on a sample (#404).
        The decision is saved in the explore step, so the verify step follows the same one."""
        ci_full, sample = False, []
        if mode == "verify":
            ci_full, _why = self._ci_covers_tests(cwd)
            prof = self._profile()
            test = prof.commands.get("test") if prof is not None else None
            if ci_full and test is not None:
                sample = explorer.sample_tests(cwd, test.command)
        atomic_write(step_dir / EXPLORE_CI_JSON, json.dumps({"ci_full": ci_full, "sample": sample}))
        return ci_full, sample

    def _explore_ci_full(self) -> bool:
        r = self.record
        prev = next((s for s in r.steps if s.node_id == EXPLORE_NODE and s.status == "succeeded"), None)
        if prev is None:
            return False
        try:
            raw = json.loads((self.paths.step_dir(r.ticket, r.seq, prev.id) / EXPLORE_CI_JSON).read_text(encoding="utf-8"))
            return bool(raw.get("ci_full"))
        except (OSError, ValueError, AttributeError):
            return False

    def _interrupted_step_file(self, step: StepRecord, name: str) -> Path | None:
        """`name` in the latest earlier interrupted step of the same node: what a restart left behind."""
        r = self.record
        earlier = [s for s in r.steps if s.node_id == step.node_id and s.id != step.id and s.index < step.index
                   and s.status == "interrupted"]
        for s in sorted(earlier, key=lambda s: s.index, reverse=True):
            f = self.paths.step_dir(r.ticket, r.seq, s.id) / name
            if f.is_file():
                return f
        return None

    def _interrupted_explorer_output(self, step: StepRecord) -> ExplorerOutput | None:
        f = self._interrupted_step_file(step, "explorer.json")
        if f is None:
            return None
        try:
            return ExplorerOutput.model_validate_json(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def _interrupted_verify_progress(self, step: StepRecord) -> dict[str, VerifiedCommand]:
        f = self._interrupted_step_file(step, VERIFY_PROGRESS_JSON)
        if f is None:
            return {}
        try:
            return {v["kind"]: VerifiedCommand.model_validate(v) for v in json.loads(f.read_text(encoding="utf-8"))}
        except (OSError, ValueError, KeyError, TypeError):
            return {}

    def _explore_output(self) -> ExplorerOutput:
        previous = next(s for s in self.record.steps if s.node_id == EXPLORE_NODE and s.status == "succeeded")
        raw = (self.paths.step_dir(self.record.ticket, self.record.seq, previous.id) / "explorer.json").read_text(encoding="utf-8")
        return ExplorerOutput.model_validate_json(raw)

    async def _run_explore_step(self, step: StepRecord) -> Outcome:
        r = self.record
        mode = r.explore_mode or "full"
        step_dir = self.paths.step_dir(r.ticket, r.seq, step.id)
        if step.node_id == EXPLORE_NODE:
            meta = load_agent_meta(self.env.project, explorer.EXPLORER_AGENT)
            step.role = "explorer"
            step.model = (meta.model if meta else None) or self.env.settings.default_model
            cwd = await self._prepare_explore_worktree()
            if (kept := self._interrupted_explorer_output(step)) is not None:  # the agent finished before the restart
                self.redactor.write_text(step_dir / OUTPUT_MD, kept.summary_md)
                self.redactor.write_text(step_dir / "explorer.json", kept.model_dump_json(indent=1))
                step.files.output = OUTPUT_MD
                step.summary = first_line_summary(kept.summary_md)
                self._write_explore_ci(step_dir, mode, cwd)
                return "done"
            ci_full, sample = self._write_explore_ci(step_dir, mode, cwd)
            brief = explorer.explorer_brief(self.env.project, mode, self._profile(), ci_full=ci_full, sample=sample)
            brief = Brief(system_prompt=f"{brief.system_prompt}\n\n{runtime_rules_text(self.env.project)}\n- {STRUCTURED_RULE}\n", prompt=brief.prompt)
            result, out = await self._call_agent(
                step, brief=brief, role="explorer", meta=meta, cwd=cwd, schema=EXPLORER_SCHEMA, parse=_parse_explorer,
                tools=list(EXPLORER_TOOLS),
            )
            if out is None:
                raise RunFailure("step_error", "The explorer did not return a valid result", step.id)
            self.redactor.write_text(step_dir / OUTPUT_MD, out.summary_md)
            self.redactor.write_text(step_dir / "explorer.json", out.model_dump_json(indent=1))
            step.files.output = OUTPUT_MD
            step.summary = first_line_summary(out.summary_md)
            return "done"
        if step.node_id == VERIFY_NODE:
            return await self._run_verify(step, step_dir)
        out = self._explore_output()
        verified = self._load_verified()
        try:
            r.explore = await asyncio.to_thread(
                explorer.materialize, self.env.project, out, self.env.engine, step_dir,
                mode=mode, verified=verified, base_branch=r.base_branch, base_sha=r.base_sha, git=self.env.ports.git,
                brain=self._explorer_brain(),
            )
        except Exception as exc:
            raise RunFailure("step_error", f"Could not write the explorer results: {exc}", step.id) from exc
        if r.explore.workflow_id:
            step.summary = f"Created inactive workflow {r.explore.workflow_id} · {len(r.explore.files)} files"
        else:
            status = r.explore.profile_status or "unverified"
            step.summary = f"Updated how this repo runs ({status}) · {len(r.explore.files)} files"
        self.env.bus.workflows()  # the Workflows page lists it right away
        self.env.bus.profile()
        if r.explore.knowledge_items:
            self.env.bus.brain()
            librarian.schedule(self.env, librarian.repo_name(self.env))
        await asyncio.to_thread(self._seed_baselines, verified)
        return "done"

    async def _run_verify(self, step: StepRecord, step_dir: Path) -> Outcome:
        """Run install and every detected command through the exact scripts materialize will write (§2)."""
        r = self.record
        out = self._explore_output()
        step.role = None
        worktree = self.explore_worktree if self.env.ports.git is not None else self.env.project.root
        from .. import flaky

        sample: list[str] = []
        test = out.commands.get("test")
        if test is not None and test.command.strip() and self._explore_ci_full():
            sample = explorer.sample_tests(worktree, test.command.strip())
        quarantined = sorted(await asyncio.to_thread(flaky.quarantined_ids, self.env.engine)) if sample else []

        def on_acquired(waited_s: float) -> None:
            self._slot_acquired(step, waited_s)

        def save_progress(results: list[VerifiedCommand]) -> None:
            self.redactor.write_text(
                step_dir / VERIFY_PROGRESS_JSON, json.dumps([v.model_dump(mode="json") for v in results], indent=1))

        # the live slot queue of the Run tests step: a long wait on a slot shows on the run page, not only in the log.
        # The tracker starts with the first wait, so a step that never waits shows nothing new.
        trackers: list[progress.Tracker] = []

        def on_queue(ahead: int | None) -> None:
            if not trackers:
                trackers.append(progress.begin(
                    self.env.project.root, r.ticket, r.seq, step.id, self.env.bus, self.redactor, waiting=True))
            trackers[0].on_queue(ahead)

        slots = explorer.SlotConfig(
            slots_dir(self.env.project.home), self.env.settings.max_concurrent_checks,
            on_wait=lambda kind: self._event("info", f"{step.node_name}: {kind} is waiting for another check to finish",
                                             step=step.id),
            on_acquired=on_acquired, on_queue=on_queue,
        )
        call = explorer.verify(
            self.env.project, out, worktree, self.env.ports,
            {**self._allowed, **check_env(self._allowed, check_slots=self.env.settings.max_concurrent_checks),
             **leftovers.marker_env(r.ticket, r.seq, step.id, self.env.project.root, self.env.project.home)},  # #1482
            step_dir, r.limits.check_timeout_s, mode=r.explore_mode or "full", test_sample=sample,
            quarantined=quarantined, slots=slots, done=self._interrupted_verify_progress(step),
            on_result=save_progress,
        )
        try:
            verified: list[VerifiedCommand] = await call if inspect.isawaitable(call) else call
        finally:
            if trackers:
                progress.finish(self.env.project.root, r.ticket, r.seq, step.id)
        self.redactor.write_text(
            step_dir / VERIFY_JSON, json.dumps([v.model_dump(mode="json") for v in verified], indent=1)
        )
        counts = {k: sum(1 for v in verified if v.status == k) for k in ("pass", "fail", "error", "skipped")}
        step.summary = f"{counts['pass']} of {len(verified)} commands pass" + (
            f" · {counts['fail'] + counts['error']} broken" if counts["fail"] + counts["error"] else ""
        )
        if sample and any(v.kind == "test" and "CI runs the full suite" in v.note for v in verified):
            step.summary += f" · verified on {len(sample)} test files; CI runs the full suite"
        return "done"

    def _load_verified(self) -> list[VerifiedCommand]:
        r = self.record
        prev = next((s for s in r.steps if s.node_id == VERIFY_NODE and s.status == "succeeded"), None)
        if prev is None:
            return []
        try:
            raw = json.loads((self.paths.step_dir(r.ticket, r.seq, prev.id) / VERIFY_JSON).read_text(encoding="utf-8"))
            return [VerifiedCommand.model_validate(v) for v in raw]
        except (OSError, ValueError):
            return []

    def _seed_baselines(self, verified: list[VerifiedCommand]) -> None:
        """Verify ran every check on the base commit: those results are the baselines (§7)."""
        r, svc = self.record, self.env.baseline
        if svc is None or not r.base_sha:
            return
        for v in verified:
            if not v.check_path or v.status not in ("pass", "fail"):
                continue
            try:
                digest = repo_profile.script_hash(self.env.project.checks_dir / v.check_path)
                if not digest:
                    continue
                svc.seed(r.base_sha, v.check_path, digest, CheckRunResult(
                    status="pass" if v.status == "pass" else "fail",
                    summary=f"{v.kind} {v.status}ed" if v.status == "pass" else f"{v.kind} failed",
                    details={"command": v.command, "output_tail": v.output_tail},
                    exit_code=v.exit_code, duration_ms=v.duration_ms or 0,
                ))
            except Exception as exc:  # noqa: BLE001 - an optimisation
                log.info("could not seed the baseline of %s: %s", v.check_path, exc)

    # ---- watchdog --------------------------------------------------------------------------

    async def _watch(self) -> None:
        """Cancel flag file and the wall-clock limit."""
        r = self.record
        t0 = self._run_t0 = time.monotonic()
        flag = self.paths.cancel_flag(r.ticket, r.seq)
        while True:
            await asyncio.sleep(self.env.watch_interval_s)
            if flag.exists():
                self.cancel()
                return
            if time.monotonic() - t0 > r.limits.run_max_duration_s + self._granted_s:  # #1405: what a person gave counts
                msg = f"Run took longer than the limit of {r.limits.run_max_duration_s}s"
                self._event("limit.hit", msg, limit="run_duration")
                self._abort_run(RunFailure("limit:run_duration", msg))
                return

    # ---- finish ----------------------------------------------------------------------------

    async def _finish(self, status: str, failure: RunFailure | None = None) -> None:
        r = self.record
        await self._reap()  # #487: anything a step's own cleanup missed
        for s in r.steps:  # first: the cancelled run's error names the step that was cancelled
            if is_in_flight(s.status):
                self._finish_step(s, "cancelled")
        if failure is not None and failure.reason in HOLD_REASONS.values() and self._stack_pause is not None:
            await self._finish_paused(failure)
            return
        if failure is not None and failure.reason == "usage_limit":
            await self._finish_usage_paused(failure)
            return
        if failure is not None and failure.reason != "cancelled" and disk.is_enospc(failure.message):
            # #359: a full disk is the machine's fault, not the code's: the engine resumes the run once when space is back
            failure = RunFailure("disk_full", failure.message, failure.step)
            for s_ in r.steps:
                if s_.error is not None and s_.status == "failed":
                    s_.failure_category = "environment"
        if failure is not None and status == "failed" and self._autonomous:  # never ask: a second try, then set aside
            status, failure = never_ask.on_failure(self.env, r, failure)
        if failure is not None:
            r.error = RunError(reason=failure.reason, message=failure.message, step=failure.step)
            if failure.reason in ("cancelled", "replan"):
                r.cancelled_by = self._cancelled_by
                r.error.step = min((s.id for s in r.steps if s.status == "cancelled"), default=None)
            elif r.error.step is None:
                r.error.step = next((s.id for s in sorted(r.steps, key=lambda s: s.index) if s.error), None)
        r.waiting_step = None
        r.status = status  # type: ignore[assignment]
        self._record_findings()  # settles open_at_delivery / not_reached; before the label calls, which can raise
        end_wait(r)
        r.finished_at = now_iso()
        r.duration_ms = run_duration_ms(r)
        r.frontier = []
        count = getattr(self.env.ports.git, "count", None)
        if self._git_count0 is not None and isinstance(count, int):
            r.git_calls = count - self._git_count0
            log.info("run %s/%s: %d git processes in %d steps", r.ticket, r.seq, r.git_calls, len(r.steps))
        if status == "succeeded":
            if self._autonomous:
                never_ask.log_risky_decisions(self.env, r)  # into the shared branch with no wait: each risky decision is logged
            await self._apply_labels(lambda held: on_success(_without_risk(held), final_label(self.workflow)))
        elif self._blocked_wait is not None:  # waiting for a blocker: keep the trigger so the ticket is queued again
            trigger = trigger_label(self.workflow)
            def _requeue(held: list[str]) -> LabelChange:
                change = on_failure(_without_risk(held), trigger)
                return LabelChange(add=(trigger,), remove=tuple(x for x in change.remove if x != trigger))
            await self._apply_labels(_requeue)
        elif failure is not None and failure.reason == "set_aside":  # out of the way, but not "failed"
            def _aside(held: list[str]) -> LabelChange:
                change = on_failure(_without_risk(held), trigger_label(self.workflow))
                return LabelChange(add=(), remove=change.remove)
            await self._apply_labels(_aside)
        else:
            await self._apply_labels(lambda held: on_failure(_without_risk(held), trigger_label(self.workflow)))
        self._event("run.finished", f"Run {r.seq} {status}" + (f": {failure.message}" if failure else ""), status=status)
        self._save()
        if self.comment is not None:
            await self.comment.flush()
        if r.kind == "explore":
            await self._remove_explore_worktree()
        elif is_succeeded_or_failed(status):
            try:
                retro.schedule(self)
            except Exception:  # noqa: BLE001 - a stub or failing retro never breaks a run
                log.exception("could not schedule the retro of run %s/%s", r.ticket, r.seq)

    async def _finish_paused(self, failure: RunFailure) -> None:
        """The blocker failed: park the run as `waiting` with its hold. Steps already stopped; labels stay as they are
        (the run is not failed) and no retro is scheduled."""
        r = self.record
        r.error = RunError(reason=failure.reason, message=failure.message,
                           step=min((s.id for s in r.steps if s.status == "cancelled"), default=None))
        r.stack_hold = self._stack_pause
        r.waiting_step = None
        r.status = "waiting"
        r.frontier = []
        r.waiting_since = r.waiting_since or now_iso()
        if self._stack_pause is not None and self._stack_pause.kind == "inspector":
            self._event("run.held", failure.message, umbrella=self._stack_pause.umbrella)
        else:
            self._event("stack.paused", failure.message, blocker=self._stack_pause.blocker if self._stack_pause else None)
        self._save()
        if self.comment is not None:
            await self.comment.flush()


    async def _finish_usage_paused(self, failure: RunFailure) -> None:
        """The Claude usage limit (#398): park the run as `waiting` (reason `usage_limit`). The step is not failed, no
        retry or repair is counted, labels stay as they are and no retro is scheduled; the engine resumes the run
        one minute after the limit resets."""
        r = self.record
        r.error = RunError(reason=failure.reason, message=failure.message, step=failure.step)
        r.waiting_step = None
        r.status = "waiting"
        r.wait_reason = "usage_limit"
        r.wait_until = self._usage_until.isoformat() if self._usage_until else None
        r.frontier = []
        r.waiting_since = r.waiting_since or now_iso()
        self._event("usage_limit.paused", failure.message, until=r.wait_until)
        self._save()
        if self.comment is not None:
            await self.comment.flush()


def _with_overlaps(plan_md: str, overlaps: list[Overlap]) -> str:
    """The plan with an `## Overlaps` section (one line per overlap), unless it already names each of them."""
    missing = [o for o in overlaps if f"#{o.ticket}" not in plan_md]
    if not missing:
        return plan_md
    return plan_md.rstrip() + "\n\n## Overlaps\n\n" + "\n".join(overlap_line(o) for o in missing) + "\n"


def fallback_plan(plan_path: Path, text: str) -> tuple[PlannerOutput | None, str]:
    """The plan when the structured fields failed twice: plan.md when it holds a real plan (the JSON can fail while
    the file is fine, the failure #21 is about), else the agent's final text; None when neither is a plan."""
    written = read_plan_file(plan_path)
    if not is_stub(written, PLAN_MIN):
        return fallback_planner(written), "plan.md"
    return fallback_planner(text), "its text"


def read_plan_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def _without_risk(held: list[str]) -> list[str]:
    """Risk labels describe the issue and outlive the run: end-of-run label changes never remove them."""
    return [h for h in held if not h.startswith(RISK_PREFIX)]


def _parse_verdict(structured: dict[str, Any] | None) -> VerdictOutput | None:
    """The verdict, or None when it is invalid or its summary is a stub."""
    try:
        out = VerdictOutput.model_validate(structured) if structured is not None else None
    except ValueError:
        return None
    return None if out is None or is_stub(out.summary, SUMMARY_MIN) else out


def _parse_findings_check(structured: dict[str, Any] | None) -> FindingsCheckOutput | None:
    """The checker's answers, or None when the result is not valid."""
    try:
        return FindingsCheckOutput.model_validate(structured) if structured is not None else None
    except ValueError:
        return None


def _parse_repair(structured: dict[str, Any] | None) -> RepairOutput | None:
    """The repair result, or None when it is invalid or its diagnosis is a stub."""
    try:
        out = RepairOutput.model_validate(structured) if structured is not None else None
    except ValueError:
        return None
    return None if out is None or is_stub(out.diagnosis_md, DIAGNOSIS_MIN) else out


def _parse_explorer(structured: dict[str, Any] | None) -> ExplorerOutput | None:
    try:
        return ExplorerOutput.model_validate(structured) if structured is not None else None
    except ValueError:
        return None


def _plan_retry_note(plan_path: Path) -> str:
    return (
        "\n\n## Repair\n\nYour previous structured output was invalid or a placeholder. Write the complete plan to "
        f"`{plan_path}`, then submit the small structured fields. Never submit placeholder text."
    )


def _parse_planner(structured: dict[str, Any] | None, plan_path: Path | None = None) -> PlannerOutput | None:
    """The planner's output with `plan_md` filled from `plan.md` (else the structured `plan_md`); None when the
    structured part is invalid or no real plan (a stub, or under PLAN_MIN characters) came from either source."""
    try:
        out = PlannerOutput.model_validate(structured) if structured is not None else None
    except ValueError:
        return None
    if out is None:
        return None
    plan = read_plan_file(plan_path) if plan_path is not None else ""
    if is_stub(plan, PLAN_MIN):
        plan = out.plan_md.strip()
    if is_stub(plan, PLAN_MIN):
        return None
    return out.model_copy(update={"plan_md": plan})


def _parse_research(structured: dict[str, Any] | None) -> ResearchFinding | None:
    try:
        return ResearchFinding.model_validate(structured) if structured is not None else None
    except ValueError:
        return None
