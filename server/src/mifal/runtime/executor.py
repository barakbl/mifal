"""`RunExecutor`: walks one run's workflow graph (docs/phase2.md §5).

Concurrency model: every run is one asyncio task running `RunExecutor.run`; parallel branches are child tasks.
Record mutations are plain synchronous code between awaits, so they are atomic with respect to each other; the
only awaited read-modify-write (labels) is serialised by a per-run lock. After every transition the run is
persisted (`run.json`, `step.json`, index row, SSE events).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session

from .. import explorer
from ..agents import AgentMeta, load_agent_meta
from ..config import Project
from ..db import Check, CheckRun, IssueRow
from ..schemas import (
    Activation,
    AgentNode,
    AgentRole,
    CheckNode,
    ExplorerOutput,
    Finding,
    FindingCounts,
    JoinNode,
    JoinState,
    Outcome,
    PlannerOutput,
    ResearchAgentRecord,
    ResearchFinding,
    ResearchItem,
    ResearchNode,
    ReviewNode,
    RunError,
    RunRecord,
    RuntimeSettings,
    StartNode,
    StepRecord,
    StepReview,
    StepStatus,
    TokenUsage,
    VerdictOutput,
    WorkflowEdge,
    WorkflowGraph,
)
from .brief import (
    Brief,
    BriefContext,
    FeedbackBrief,
    ResearchBriefContext,
    build_brief,
    build_research_brief,
)
from .bus import Bus
from .deliver import DeliverEnv, RunFailure, deliver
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
from .paths import (
    DIFF_PATCH,
    OUTPUT_MD,
    PLANNER_JSON,
    PROMPT_MD,
    RESEARCH_JSON,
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
    AgentRequest,
    AgentResult,
    CheckRequest,
    GhIssueDetail,
    GitError,
    GitHubError,
    Ports,
)
from .redact import Redactor
from .roles import (
    EXPLORER_SCHEMA,
    RESEARCH_SCHEMA,
    VERDICT_SCHEMA,
    denied_tools_for,
    fallback_planner,
    first_line_summary,
    is_write_role,
    merge_findings,
    normalize_planner,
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
from .trace import TraceWriter

log = logging.getLogger("mifal.runtime")

EXPLORE_NODE = "explore"
MATERIALIZE_NODE = "materialize"
PROMPT_SEPARATOR = "\n\n---\n\n"
_PLANNER_OUTCOMES: dict[str, Outcome] = {"code": "done", "research": "research", "ask": "ask"}
REPAIR_NOTE = (
    "\n\n## Repair\n\nYour previous reply did not contain a valid structured result. Reply again, this time "
    "returning only the required structured output that matches the schema."
)


# --------------------------------------------------------------------------------------------
# Graph helpers
# --------------------------------------------------------------------------------------------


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


def initial_frontier(workflow: WorkflowGraph | None, kind: str) -> list[Activation]:
    if kind == "explore":
        return [Activation(node_id=EXPLORE_NODE)]
    assert workflow is not None
    graph = RunGraph(workflow)
    if kind == "feedback":
        return [Activation(node_id=graph.feedback_target())]
    return [Activation(node_id=graph.start().id)]


# --------------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------------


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
    #: serialises operations that mutate the shared repository (worktree add, fetch, push): git locks `.git/config`
    git_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def paths(self) -> RuntimePaths:
        return RuntimePaths(self.project)


def _parse_iso(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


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
    )


def _finding_counts(v: VerdictOutput) -> FindingCounts:
    return FindingCounts(**{sev: sum(1 for f in v.findings if f.severity == sev) for sev in ("blocking", "should_fix", "nice_to_have")})


def _verdict_summary(v: VerdictOutput) -> str:
    counts = _finding_counts(v).model_dump()
    parts = [v.verdict.replace("_", " ")]
    parts += [f"{n} {sev.replace('_', '-')}" for sev, n in counts.items() if n]
    return " · ".join(parts)


# --------------------------------------------------------------------------------------------
# Executor
# --------------------------------------------------------------------------------------------


class RunExecutor:
    def __init__(self, env: ExecEnv, record: RunRecord, workflow: WorkflowGraph | None) -> None:
        self.env = env
        self.record = record
        self.workflow = workflow
        self.graph = RunGraph(workflow) if workflow else None
        self.paths = env.paths
        self.redactor = Redactor()
        self.comment: StatusComment | None = None
        self._tasks: set[asyncio.Task[None]] = set()
        self._bg: set[asyncio.Task[None]] = set()
        self._abort: RunFailure | None = None
        self._finished = False
        self._t0: dict[str, float] = {}
        self._label_lock = asyncio.Lock()
        self._feedback: FeedbackBrief | None = None
        self._issue: GhIssueDetail | None = None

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
        self._abort_run(RunFailure("cancelled", "Cancelled"))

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
            await self._finish_answered()
            if await self._walk():
                await self._park()
                return
            await self._finish("succeeded")
        except RunFailure as f:
            await self._finish("cancelled" if f.reason == "cancelled" else "failed", f)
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

    # ---- run start -------------------------------------------------------------------------

    def _wants_reset(self) -> bool:
        try:
            for line in self.paths.events(self.record.ticket, self.record.seq).read_text(encoding="utf-8").splitlines():
                ev = json.loads(line)
                if ev.get("type") == "run.created":
                    return bool(ev.get("data", {}).get("reset"))
        except (OSError, ValueError):
            pass
        return False

    async def _start(self) -> None:
        r, ports = self.record, self.env.ports
        if r.kind != "explore":
            if ports.git is None:
                raise RunFailure("git_error", "This project is not a git repository")
            if ports.github is None:
                raise RunFailure("github_error", "No GitHub repository is configured")
            git, gh = ports.git, ports.github
            assert r.issue is not None
            base = self.env.settings.base_branch or (await self._gh(gh.repo)).default_branch
            branch = issue_branch(r.issue.number)
            async with self.env.git_lock:
                await self._git(git.fetch, base)
                if r.kind == "feedback":
                    try:  # the PR branch may have moved on GitHub; best effort
                        await asyncio.to_thread(git.fetch, branch)
                    except GitError as exc:
                        log.info("could not fetch %s: %s", branch, exc)
                r.base_branch = base
                r.base_sha = await self._git(git.rev_parse, f"origin/{base}")
                r.branch = branch
                await self._git(git.ensure_worktree, self.worktree, branch, f"origin/{base}", self._wants_reset())
            r.worktree = self.worktree.relative_to(self.env.project.root).as_posix()
            self._load_issue()
            await self._apply_labels(on_start(trigger_label(self.workflow), final_label(self.workflow)))
            self.comment = StatusComment(
                gh, r.issue.number, lambda: self.record, self._event, self.env.comment_debounce_s
            )
            r.status_comment_id = await self.comment.create()
        r.status = "running"
        r.started_at = now_iso()
        self._event("run.started", f"Run {r.seq} started")
        self._save()

    def _begin_resumed(self) -> None:
        r = self.record
        if r.kind != "explore" and self.env.ports.github is not None and r.issue is not None:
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
            branch = r.branch or issue_branch(r.issue.number)
            async with self.env.git_lock:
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
            step.summary = f"Answered by @{review.answered_by}" if review.answered_by else "Answered in mifal"
            started = _parse_iso(step.started_at)
            if started is not None:  # the wait counts: the step ran from its start until the answer
                self._t0[step.id] = time.monotonic() - (datetime.now(timezone.utc) - started).total_seconds()
            if r.waiting_step == step.id:
                r.waiting_step = None
            self._finish_step(step, "succeeded")
            await self._traverse(step, "answered")

    def _waiting_steps(self) -> list[StepRecord]:
        return sorted((s for s in self.record.steps if s.status == "waiting"), key=lambda s: s.index)

    async def _park(self) -> None:
        """Nothing runs and a User review waits: end the executor without finishing the run (frees the slot)."""
        r = self.record
        waiting = self._waiting_steps()
        r.status = "waiting"
        r.waiting_step = waiting[0].id
        r.waiting_since = r.waiting_since or now_iso()
        r.frontier = []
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

    # ---- labels ----------------------------------------------------------------------------

    async def _apply_labels(self, make_change: LabelChange | Callable[[list[str]], LabelChange]) -> None:
        gh, r = self.env.ports.github, self.record
        if gh is None or r.issue is None or r.kind == "explore":
            return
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
            if r.frontier and not env.is_paused():
                self._admit_all()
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
        if not self._finished:
            raise RunFailure("step_error", "The run ended without reaching the End node")
        return False

    async def _drain(self) -> None:
        for t in list(self._tasks):
            t.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    def _admit_all(self) -> None:
        r = self.record
        acts, r.frontier = list(r.frontier), []
        for act in acts:
            step = self._admit_join(act) if self._is_join(act) else self._begin_step(act)
            if step is not None:
                task = asyncio.create_task(self._run_step(step))
                self._tasks.add(task)
        self._save()

    def _is_join(self, act: Activation) -> bool:
        return self.graph is not None and isinstance(self.graph.nodes.get(act.node_id), JoinNode)

    def _admit_join(self, act: Activation) -> StepRecord | None:
        """Record an arrival; returns the join step once one branch per incoming edge has arrived."""
        assert self.graph is not None
        state = self.record.joins.setdefault(act.node_id, JoinState())
        state.arrived += [p for p in act.parents if p not in state.arrived]
        by_id = {s.id: s for s in self.record.steps}
        incoming = self.graph.into[act.node_id]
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
        r = self.record
        node_type, name, agent, check_id = self._describe(act.node_id)
        index = max((s.index for s in r.steps), default=0) + 1
        via = self.graph.edges.get(act.via_edge or "") if self.graph else None
        step = StepRecord(
            id=step_id(index, name), index=index, node_id=act.node_id, node_type=node_type, node_name=name,
            agent=agent, check_id=check_id, status="running", via_edge=act.via_edge, parents=list(act.parents),
            group=act.group, started_at=now_iso(),
            attempt=1 + sum(1 for s in r.steps if s.node_id == act.node_id and s.status != "interrupted"),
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
            return ("agent", "Explore", explorer.EXPLORER_AGENT, None) if node_id == EXPLORE_NODE else ("check", "Materialize", None, None)
        assert self.graph is not None
        node = self.graph.nodes[node_id]
        return (
            node.type, node.name, node.agent if isinstance(node, (AgentNode, ResearchNode)) else None,
            node.check_id if isinstance(node, CheckNode) else None,
        )

    def _finish_step(self, step: StepRecord, status: StepStatus, error: RunError | None = None) -> None:
        step.status = status
        step.error = error or step.error
        step.finished_at = now_iso()
        step.duration_ms = int((time.monotonic() - self._t0.get(step.id, time.monotonic())) * 1000)
        self._event("step.finished", f"Finished {step.id}: {step.summary or status}", step=step.id, status=status)
        self._save(step)

    async def _run_step(self, step: StepRecord) -> None:
        try:
            outcome = await self._execute(step)
            if step.status == "waiting":  # a User review: the run parks (or other branches go on), no traversal
                return
            step.outcome = outcome
            self._finish_step(step, "failed" if outcome == "fail" else "succeeded")
            self._check_cost(step)
            await self._traverse(step, outcome)
        except asyncio.CancelledError:
            if self._abort is not None and step.status == "running":
                self._finish_step(step, "cancelled")
            raise
        except RunFailure as f:
            f.step = f.step or step.id
            if step.status == "running":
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
        if isinstance(node, CheckNode):
            return await self._run_check(step)
        if isinstance(node, JoinNode):
            return self._run_join(step)
        if node.type == "end":
            await self._run_end(step)
            return "done"
        return "done"  # start

    # ---- edge traversal --------------------------------------------------------------------

    async def _traverse(self, step: StepRecord, outcome: Outcome) -> None:
        r = self.record
        if r.kind == "explore":
            if step.node_id == EXPLORE_NODE:
                r.frontier.append(Activation(node_id=MATERIALIZE_NODE, parents=[step.id]))
                self._save()
            else:
                self._finished = True
            return
        assert self.graph is not None
        if self._finished:
            return
        edges = [e for e in self.graph.out[step.node_id] if e.outcome == outcome]
        if not edges:
            raise RunFailure("step_error", f"No edge leaves '{step.node_name}' for outcome '{outcome}'", step.id)
        for e in edges:
            if e.max_retries is None:
                continue
            taken = r.retries.get(e.id, 0) + 1
            r.retries[e.id] = taken
            if taken > e.max_retries:
                what = "failed" if outcome == "fail" else outcome
                raise RunFailure(
                    "retries_exhausted",
                    f"{step.node_name} {what} {taken} times; limit is {e.max_retries} retries", step.id,
                )
        group = f"{step.id}:{outcome}" if len(edges) > 1 else None
        for e in edges:
            r.frontier.append(Activation(node_id=e.target, via_edge=e.id, parents=[step.id], group=group))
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
            return None, []
        if parent.node_type == "join":
            items = []
            for sid in parent.parents:
                src = by_id.get(sid)
                v = self._load_verdict(src) if src else None
                if src and v:
                    items.append((src.node_name, v))
            findings = merge_findings(items)
            blocking = sum(1 for f in findings if f.severity == "blocking")
            return f"Reviewers requested changes ({blocking} blocking)", findings
        return f"{parent.node_name} failed: {parent.summary}", []

    # ---- step: agents ----------------------------------------------------------------------

    def _feedback_brief(self) -> FeedbackBrief | None:
        fb = self.record.feedback
        gh = self.env.ports.github
        if fb is None or gh is None:
            return None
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

    async def _call_agent(
        self, step: StepRecord, *, brief: Brief, role: AgentRole, meta: AgentMeta | None, cwd: Path,
        schema: dict[str, Any] | None, parse: Callable[[dict[str, Any] | None], Any | None],
        agent: ResearchAgentRecord | None = None, tools: list[str] | None = None,
        disallowed: list[str] | None = None,
    ) -> tuple[AgentResult, Any | None]:
        """Run the agent (with one repair retry when a structured result is required but invalid).

        `agent` targets a research sub-agent of `step`: its own folder, trace and accounting (also summed into the
        step and the run)."""
        r = self.record
        step_dir = self.paths.step_dir(r.ticket, r.seq, step.id)
        max_turns, timeout_s = step_limits(meta, r.limits)
        if agent is not None:
            step_dir = step_dir / agent.dir
            step_dir.mkdir(parents=True, exist_ok=True)
            model, effort, node_name = agent.model, agent.effort, f"{step.node_name} #{agent.index}"
            on_line = lambda n: self.env.bus.trace(r.ticket, r.seq, step.id, n, agent.index)  # noqa: E731
        else:
            step.model = step.model or self.env.settings.default_model
            model, effort, node_name = step.model, step.effort, step.node_name
            on_line = lambda n: self.env.bus.trace(r.ticket, r.seq, step.id, n)  # noqa: E731
        writer = TraceWriter(step_dir, self.redactor, on_line)

        async def once(note: str) -> AgentResult:
            prompt = brief.prompt + note
            self.redactor.write_text(step_dir / PROMPT_MD, brief.system_prompt + PROMPT_SEPARATOR + prompt)
            # announce the prompt and the live trace before the agent starts, so the run view can follow it
            if agent is None:
                step.files.prompt = PROMPT_MD
                step.files.trace = TRACE_JSONL
            self._save(step)
            req = AgentRequest(
                step_dir=step_dir, cwd=cwd, role=role, agent_file=step.agent, node_name=node_name,
                system_prompt=brief.system_prompt, prompt=prompt, model=model or "",
                tools=tools if tools is not None else tools_for(role, meta),
                max_turns=max_turns, timeout_s=timeout_s, max_budget_usd=self._remaining_budget(step),
                output_schema=schema, ticket=r.ticket, attempt=step.attempt, effort=effort,
                disallowed_tools=disallowed if disallowed is not None else denied_tools_for(role),
            )
            return await self.env.ports.agents.run(req, writer.sink)

        try:
            result = await once("")
            parsed = parse(result.structured) if schema and result.status == "ok" else None
            if schema and result.status == "ok" and parsed is None:
                self._event("info", f"{node_name} returned no valid structured result; retrying once")
                result = _merge_results(result, await once(REPAIR_NOTE))
                parsed = parse(result.structured) if result.status == "ok" else None
        finally:
            writer.close()
            if not writer.lines and agent is None:
                step.files.trace = None
        self._account(step, result, agent)
        if result.status == "cancelled":
            if self._abort is not None:
                raise asyncio.CancelledError
            raise RunFailure("step_error", result.error or "The agent was cancelled", step.id)
        if result.status == "limit":
            reason = result.limit or "agent_timeout"
            self._event("limit.hit", result.error or f"Hit limit {reason}", limit=reason)
            raise RunFailure(f"limit:{reason}", result.error or f"The agent hit the {reason} limit", step.id)
        if result.status == "error":
            raise RunFailure("step_error", result.error or "The agent failed", step.id)
        return result, parsed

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
        if agent is None:
            step.model = result.model or step.model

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
        return options, research_left, max_research

    async def _run_agent(self, step: StepRecord, node: AgentNode) -> Outcome:
        r, env = self.record, self.env
        assert self.workflow is not None
        meta = load_agent_meta(env.project, node.agent) if node.agent else None
        if node.agent and meta is None:
            raise RunFailure("step_error", f"Agent file {node.agent} not found", step.id)
        role = resolve_role(node, self.workflow, meta)
        step.role = role
        step.model = node.model or (meta.model if meta else None) or env.settings.default_model
        step.effort = resolve_effort(node.effort, meta, env.settings.default_effort)  # type: ignore[assignment]
        reason, findings = self._upstream(step)
        planner = role == "planner"
        options, research_left, max_research = self._planner_options(node) if planner else (None, 0, 10)
        brief = build_brief(BriefContext(
            project=env.project, run=r, run_dir=self.run_dir, workflow=self.workflow, node=node, step=step, role=role,
            agent_body=meta.body if meta else "", issue=self._issue, worktree=self.worktree, reason=reason,
            findings=findings, feedback=self._feedback_brief(),
            planner_options=options, research_left=research_left, max_research=max_research,
        ))
        reviewer = role == "reviewer"
        schema = VERDICT_SCHEMA if reviewer else planner_schema(options, max_research) if planner and options else None
        result, parsed = await self._call_agent(
            step, brief=brief, role=role, meta=meta, cwd=self.worktree,
            schema=schema, parse=_parse_verdict if reviewer else _parse_planner,
        )
        step_dir = self.paths.step_dir(r.ticket, r.seq, step.id)
        outcome: Outcome = "done"
        if reviewer:
            verdict: VerdictOutput | None = parsed
            if verdict is None:
                verdict = VerdictOutput(
                    verdict="request_changes", summary="The reviewer did not return a verdict.",
                    findings=[Finding(severity="blocking", summary="Reviewer did not return a verdict")],
                )
            step.verdict = verdict.verdict
            step.findings = _finding_counts(verdict)
            self.redactor.write_text(step_dir / VERDICT_JSON, verdict.model_dump_json(indent=1))
            step.files.verdict = VERDICT_JSON
            self.redactor.write_text(step_dir / OUTPUT_MD, render_verdict_md(verdict))
            step.summary = _verdict_summary(verdict)
        elif planner:
            outcome = await self._finish_planner(step, step_dir, result, parsed, options or ["code"], max_research)
        else:
            self.redactor.write_text(step_dir / OUTPUT_MD, result.text)
            step.summary = first_line_summary(result.text)
        step.files.output = OUTPUT_MD
        if is_write_role(role):
            await self._commit_step(step, step_dir)
            git, base = env.ports.git, r.base_sha
            if (
                git is not None and base and self.graph is not None
                and any(e.outcome == "no_changes" for e in self.graph.out.get(node.id, []))
                and not await self._git(git.has_diff, self.worktree, base)
            ):
                step.summary = step.summary or "No changes"
                outcome = "no_changes"
        return outcome

    async def _finish_planner(
        self, step: StepRecord, step_dir: Path, result: AgentResult, parsed: PlannerOutput | None,
        options: list[str], max_research: int,
    ) -> Outcome:
        """Planner output: plan_md to output.md, the object to planner.json, the risk everywhere, `next` as outcome."""
        if parsed is None:
            self._event("info", f"{step.node_name} returned no valid structured result; using its text as the plan")
            plan = fallback_planner(result.text)
        else:
            plan, note = normalize_planner(parsed, options, max_research)
            if note:
                self._event("info", f"{step.node_name}: {note}")
        self.redactor.write_text(step_dir / OUTPUT_MD, plan.plan_md)
        self.redactor.write_text(step_dir / PLANNER_JSON, plan.model_dump_json(indent=1))
        step.files.planner = PLANNER_JSON
        step.summary = first_line_summary(plan.plan_md)
        step.risk = plan.risk
        self.record.risk = plan.risk
        await self._apply_labels(lambda held: on_risk(held, plan.risk.level))
        return _PLANNER_OUTCOMES[plan.next]

    # ---- step: research --------------------------------------------------------------------

    def _planner_output(self, step: StepRecord | None) -> PlannerOutput | None:
        if step is None or not step.files.planner:
            return None
        try:
            raw = (self.paths.step_dir(self.record.ticket, self.record.seq, step.id) / step.files.planner).read_text(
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
        step.effort = resolve_effort(node.effort, meta, env.settings.default_effort)  # type: ignore[assignment]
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
            brief = build_research_brief(ResearchBriefContext(
                project=env.project, run=r, run_dir=self.run_dir, node_name=step.node_name, step=step,
                question=agent.question, index=agent.index, siblings=list(questions), issue=self._issue,
                agent_body=meta.body if meta else "", allow_curl=node.allow_curl,
            ))
            result, finding = await self._call_agent(
                step, brief=brief, role="researcher", meta=meta, cwd=self.worktree, schema=RESEARCH_SCHEMA,
                parse=_parse_research, agent=agent, tools=research_tools(node.allow_curl),
                disallowed=denied_tools_for("researcher", allow_curl=node.allow_curl),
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
        r, env = self.record, self.env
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
            kind=kind, questions=list(planner.questions) if planner and kind == "questions" else [],  # type: ignore[arg-type]
            source_step=parent.id if parent else None, instructions=node.instructions,
        )
        content = render_review_md(review, source_text)
        step_dir = self.paths.step_dir(r.ticket, r.seq, step.id)
        self.redactor.write_text(step_dir / OUTPUT_MD, content)
        step.files.output = OUTPUT_MD
        step.files.review = REVIEW_JSON
        step.review = review
        step.summary = "Waiting for your answer"
        gh = env.ports.github
        if gh is not None and r.issue is not None and r.kind != "explore":
            posted_at = now_iso()
            try:
                review.comment_id = await asyncio.to_thread(
                    gh.create_comment, r.issue.number, render_review_comment(r, step, content)
                )
                review.comment_at = posted_at
            except GitHubError as exc:
                self._event("error", f"Could not post the review comment: {exc}")
        self.redactor.write_text(step_dir / REVIEW_JSON, review.model_dump_json(indent=1))
        step.status = "waiting"
        r.waiting_step = r.waiting_step or step.id
        self._event("info", f"{step.node_name} waits for an answer", step=step.id, kind=kind)
        await self._apply_labels(lambda held: on_wait(held))
        self._save(step)
        return "answered"

    async def _commit_step(self, step: StepRecord, step_dir: Path) -> None:
        git = self.env.ports.git
        assert git is not None and self.record.issue is not None
        before = await self._git(git.rev_parse, "HEAD", self.worktree)
        msg = f"mifal(#{self.record.issue.number}): {step.node_name} (step {step.index:02d})"
        sha = await self._git(git.commit_all, self.worktree, msg)
        if sha is None:  # the agent may have committed on its own
            head = await self._git(git.rev_parse, "HEAD", self.worktree)
            sha = head if head != before else None
        if sha is None:
            return
        step.commit = sha
        self.redactor.write_text(step_dir / DIFF_PATCH, await self._git(git.show_patch, self.worktree, sha))
        step.files.diff = DIFF_PATCH
        self._event("git.commit", f"Committed {sha[:7]} for {step.node_name}", sha=sha, step=step.id)

    # ---- step: checks ----------------------------------------------------------------------

    async def _run_check(self, step: StepRecord) -> Outcome:
        r, env = self.record, self.env
        step_dir = self.paths.step_dir(r.ticket, r.seq, step.id)
        script: Path | None = None
        check_id = step.check_id
        with Session(env.engine) as s:
            row = s.get(Check, check_id) if check_id is not None else None
            if row is not None:
                step.check_path = row.path
                candidate = env.project.checks_dir / row.path
                script = candidate if candidate.is_file() else None
        if script is None:
            step.summary = "check script missing"
            self._event("error", f"Check script for '{step.node_name}' is missing")
            return "fail"
        request = CheckRequest(
            script=script.resolve(), cwd=self.worktree, step_dir=step_dir, timeout_s=r.limits.check_timeout_s,
            env={
                "MIFAL_PROJECT": str(env.project.root), "MIFAL_TICKET": r.ticket, "MIFAL_RUN_DIR": str(self.run_dir),
                "MIFAL_STEP_DIR": str(step_dir), "MIFAL_WORKTREE": str(self.worktree),
            },
        )
        started = datetime.now(timezone.utc)
        result = await env.ports.checks.run(request)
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
        step.summary = result.summary or result.error or result.status
        if result.error and result.error.startswith("timeout"):
            self._event("limit.hit", f"{step.node_name} timed out", limit="check_timeout")
            step.error = RunError(reason="limit:check_timeout", message=result.error, step=step.id)
        return result.status

    # ---- step: join ------------------------------------------------------------------------

    def _run_join(self, step: StepRecord) -> Outcome:
        by_id = {s.id: s for s in self.record.steps}
        arrived = [by_id[p] for p in step.parents if p in by_id]
        approved = sum(1 for s in arrived if s.status != "failed" and s.verdict in (None, "approve"))
        step.summary = f"{approved} of {len(arrived)} approved"
        return "pass" if approved == len(arrived) else "fail"

    # ---- step: end -------------------------------------------------------------------------

    async def _run_end(self, step: StepRecord) -> None:
        r = self.record
        assert r.issue is not None
        denv = DeliverEnv(paths=self.paths, git=self.env.ports.git, github=self.env.ports.github, emit=self._event)
        async with self.env.git_lock:
            result = await deliver(denv, r, r.issue.title)
        r.pr = result.pr or r.pr
        step.summary = result.summary
        self._finished = True

    # ---- explore pipeline ------------------------------------------------------------------

    async def _run_explore_step(self, step: StepRecord) -> Outcome:
        r = self.record
        step_dir = self.paths.step_dir(r.ticket, r.seq, step.id)
        if step.node_id == EXPLORE_NODE:
            meta = load_agent_meta(self.env.project, explorer.EXPLORER_AGENT)
            step.role = "explorer"
            step.model = (meta.model if meta else None) or self.env.settings.default_model
            result, out = await self._call_agent(
                step, brief=explorer.explorer_brief(self.env.project), role="explorer", meta=meta,
                cwd=self.env.project.root, schema=EXPLORER_SCHEMA, parse=_parse_explorer,
            )
            if out is None:
                raise RunFailure("step_error", "The explorer did not return a valid result", step.id)
            self.redactor.write_text(step_dir / OUTPUT_MD, out.summary_md)
            self.redactor.write_text(step_dir / "explorer.json", out.model_dump_json(indent=1))
            step.files.output = OUTPUT_MD
            step.summary = first_line_summary(out.summary_md)
            return "done"
        previous = next(s for s in r.steps if s.node_id == EXPLORE_NODE and s.status == "succeeded")
        raw = (self.paths.step_dir(r.ticket, r.seq, previous.id) / "explorer.json").read_text(encoding="utf-8")
        out = ExplorerOutput.model_validate_json(raw)
        try:
            r.explore = await asyncio.to_thread(explorer.materialize, self.env.project, out, self.env.engine, step_dir)
        except Exception as exc:
            raise RunFailure("step_error", f"Could not write the explorer results: {exc}", step.id) from exc
        step.summary = f"Created inactive workflow {r.explore.workflow_id} · {len(r.explore.files)} files"
        self.env.bus.workflows()  # the Workflows page lists it right away
        return "done"

    # ---- watchdog --------------------------------------------------------------------------

    async def _watch(self) -> None:
        """Cancel flag file and the wall-clock limit."""
        r = self.record
        t0 = time.monotonic()
        flag = self.paths.cancel_flag(r.ticket, r.seq)
        while True:
            await asyncio.sleep(self.env.watch_interval_s)
            if flag.exists():
                self.cancel()
                return
            if time.monotonic() - t0 > r.limits.run_max_duration_s:
                msg = f"Run took longer than the limit of {r.limits.run_max_duration_s}s"
                self._event("limit.hit", msg, limit="run_duration")
                self._abort_run(RunFailure("limit:run_duration", msg))
                return

    # ---- finish ----------------------------------------------------------------------------

    async def _finish(self, status: str, failure: RunFailure | None = None) -> None:
        r = self.record
        if failure is not None:
            r.error = RunError(reason=failure.reason, message=failure.message, step=failure.step)
            if failure.reason == "cancelled":
                r.error.step = min((s.id for s in r.steps if s.status == "cancelled"), default=None)
            elif r.error.step is None:
                r.error.step = next((s.id for s in sorted(r.steps, key=lambda s: s.index) if s.error), None)
        for s in r.steps:
            if s.status in ("running", "waiting"):
                self._finish_step(s, "cancelled")
        r.waiting_step = None
        r.status = status  # type: ignore[assignment]
        end_wait(r)
        r.finished_at = now_iso()
        r.duration_ms = run_duration_ms(r)
        r.frontier = []
        if status == "succeeded":
            await self._apply_labels(lambda held: on_success(_without_risk(held), final_label(self.workflow)))
        else:
            await self._apply_labels(lambda held: on_failure(_without_risk(held), trigger_label(self.workflow)))
        self._event("run.finished", f"Run {r.seq} {status}" + (f": {failure.message}" if failure else ""), status=status)
        self._save()
        if self.comment is not None:
            await self.comment.flush()


def _without_risk(held: list[str]) -> list[str]:
    """Risk labels describe the issue and outlive the run: end-of-run label changes never remove them."""
    return [h for h in held if not h.startswith(RISK_PREFIX)]


def _parse_verdict(structured: dict[str, Any] | None) -> VerdictOutput | None:
    try:
        return VerdictOutput.model_validate(structured) if structured is not None else None
    except ValueError:
        return None


def _parse_explorer(structured: dict[str, Any] | None) -> ExplorerOutput | None:
    try:
        return ExplorerOutput.model_validate(structured) if structured is not None else None
    except ValueError:
        return None


def _parse_planner(structured: dict[str, Any] | None) -> PlannerOutput | None:
    try:
        return PlannerOutput.model_validate(structured) if structured is not None else None
    except ValueError:
        return None


def _parse_research(structured: dict[str, Any] | None) -> ResearchFinding | None:
    try:
        return ResearchFinding.model_validate(structured) if structured is not None else None
    except ValueError:
        return None
