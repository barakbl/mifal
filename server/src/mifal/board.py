"""Kanban board computation (docs/phase2.md §11).

One query for issues, one for run rows, and `run.json` only for runs whose card needs live detail.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Protocol

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from .runtime.states import is_active, is_executing, is_failed_or_cancelled, is_live, needs_run_record, is_failed_ticket, ticket_state
from . import flaky, merge_summary, ticket_ok
from . import sandbox as sandbox_mod
from .config import Project
from .db import IssueRow, RunRow
from .graph import flow_order, parallel_groups
from .runtime.engine import (  # noqa: F401 - re-exported for the HTTP layer
    IssueClaimedElsewhere,
    WorkflowInactive,
)
from .risk_diff import effective_risk, row_diff_risk
from .runtime import progress as progress_mod, step_time
from .runtime.labels import trigger_label
from .runtime.runindex import is_cancelled_unstarted, is_review_run, is_withdrawn_feedback, run_duration_ms
from .runtime.status_comment import review_comment_url
from .settings import load_settings
from .schemas import (
    BlockerRef,
    Board,
    DiskBanner,
    FinalPr,
    BoardCard,
    BoardColumn,
    BranchStatus,
    CardReview,
    CardSuggestion,
    CardAutonomous,
    CardLane,
    CardRun,
    CardSandbox,
    CardVerify,
    PrRef,
    Risk,
    RunError,
    RunRecord,
    RunStack,
    RuntimeStatus,
    StackHold,
    StackRef,
    StepProgressData,
    StepRecord,
    SubTicket,
    WorkflowGraph,
)
from .workflows import WorkflowInvalid, WorkflowStore



def open_blockers(blocked_by_json: str) -> list[BlockerRef]:
    """The still-open issues among an issue row's cached GitHub blockers."""
    try:
        raw = json.loads(blocked_by_json or "[]")
        found = [BlockerRef.model_validate(b) for b in raw]
    except (ValueError, TypeError):
        return []
    return [b for b in found if b.state == "open"]


def _unstarted_issue_run(row: RunRow | None) -> bool:
    """The card's latest run is a fresh issue run the scheduler may be holding back."""
    return row is not None and row.kind == "issue" and row.status == "queued" and not row.started_at


def _blocker_numbers(blocked_by_json: str) -> list[int]:
    """The issue numbers among an issue row's cached blockers, open or not."""
    try:
        return [int(b["number"]) for b in json.loads(blocked_by_json or "[]")]
    except (ValueError, TypeError, KeyError):
        return []


def _stack_state(issue: IssueRow, run: RunRow | None, open_blocked: bool) -> str:
    """The state chip of one sub-ticket from its issue row and latest run row (no run.json read).

    `restacking` = a conflict run resolving a restack; the plain restack is instant and shows as its timeline event."""
    state = ticket_state(
        issue_state=issue.state, run_status=run.status if run else None, started=bool(run and run.started_at),
        kind=run.kind if run else "issue", pr_number=run.pr_number if run else None,
        pr_state=run.pr_state if run else None, open_blocked=open_blocked, wait_reason=run.wait_reason if run else None,
    )
    if state == "closed":
        return "closed_not_planned"
    if state == "merged" and issue.state == "closed":
        return "merged"
    if run is None:
        return "waiting_blocker" if open_blocked else "queued"
    if run.stack_held or is_failed_ticket(state):
        return "paused"
    queued_restack = run.status == "queued" and run.feedback_kind == "conflict"
    if state in ("waiting_blocker", "waiting_slot") and not queued_restack:
        return state
    if state in ("needs_review", "merging", "merge_failed", "merged"):  # "merged" here: succeeded without a PR
        return "ready_to_merge"
    if state == "waiting_owner":
        return "in_review"
    if run.feedback_kind == "conflict":
        return "restacking"
    try:
        current = json.loads(run.current_json or "[]")
    except ValueError:
        current = []
    return "in_review" if any("review" in str(n) for n in current) else "coding"


def build_sub_tickets(
    issues: list[IssueRow], latest: dict[int, RunRow], umbrella: int, runtime: BoardRuntime | None = None,
    branch: str | None = None, lanes: dict[int, Any] | None = None,
) -> list[SubTicket]:
    """The umbrella's sub-tickets in issue-number order, with their stack state (docs/workflows.md, "Stack UI").

    `latest` maps an issue number to its latest run row. The stack hold's reason is read from run.json, for held runs only.
    `branch`: the umbrella's integration branch (run as one); an open sub-ticket whose PR merged into it is `in_branch`.
    `lanes` (#1582): the tickets that are steps of a lane; an open one is `in_lane`."""
    out: list[SubTicket] = []
    siblings = {i.number for i in issues if i.parent == umbrella}
    for issue in sorted((i for i in issues if i.parent == umbrella), key=lambda i: i.number):
        run = latest.get(issue.number)
        blockers = [n for n in _blocker_numbers(issue.blocked_by_json) if n in siblings and n != issue.number]
        hold: StackHold | None = None
        if run is not None and run.stack_held and runtime is not None:
            try:
                hold = runtime.index.load(run.ticket, run.seq).stack_hold
            except (FileNotFoundError, ValueError):
                hold = None
        stack_state = _stack_state(issue, run, issue.blocked_open > 0)
        if (branch and stack_state == "ready_to_merge" and issue.state == "open" and run is not None
                and run.pr_state == "merged" and runtime is not None and _base_branch(runtime, run) == branch):
            stack_state = "in_branch"  # merged into the umbrella's branch: nothing is left for it to do
        if lanes and issue.number in lanes and issue.state == "open":
            stack_state = "in_lane"
        out.append(SubTicket(
            number=issue.number, title=issue.title, url=issue.url, state=issue.state,  # type: ignore[arg-type]
            stack_state=stack_state,  # type: ignore[arg-type]
            blocked_by=blockers, stack_on=run.stack_on if run is not None else None,
            run_seq=run.seq if run is not None else None, pr=run.pr_number if run is not None else None,
            stack_hold=hold,
        ))
    return out


def _lane_steps(engine: Engine, integrated: dict[int, dict[str, Any]]) -> dict[int, Any]:
    """The given tickets that are steps of a lane in an autonomous umbrella that is not done (#1582)."""
    from .runtime import lane_units, umbrella_contract

    out: dict[int, Any] = {}
    for n, st in integrated.items():
        if st.get("autonomous") is True and st.get("phase") != "done":
            out.update(lane_units.steps_of(umbrella_contract.read(engine, n)))
    return out


def _base_branch(runtime: BoardRuntime, run: RunRow) -> str | None:
    try:
        return runtime.index.load(run.ticket, run.seq).base_branch
    except (FileNotFoundError, ValueError):
        return None


def _flag_dependency_loops(cards: list[BoardCard], issues: list[IssueRow], repo: str | None) -> None:
    """A blocked by B and B by A, both open (same repo): neither can start. Flags both cards."""
    here = (repo or "").lower()
    graph: dict[int, set[int]] = {}
    for issue in issues:
        if issue.state != "open":
            continue
        graph[issue.number] = {b.number for b in open_blockers(issue.blocked_by_json) if b.repo.lower() == here}
    for card in cards:
        card.dependency_loop = any(card.number in graph.get(other, ()) for other in graph.get(card.number, ()))


class _RunIndex(Protocol):
    def load(self, ticket: str, seq: int) -> RunRecord: ...


class BoardRuntime(Protocol):
    """The part of the engine the board reads."""

    index: _RunIndex

    def status(self) -> RuntimeStatus: ...


def flow_columns(graph: WorkflowGraph) -> list[BoardColumn]:
    """Agent/check node columns in flow order; parallel groups merged into one `group:<join id>` column."""
    nodes = {n.id: n for n in graph.nodes}
    groups = parallel_groups(graph)
    group_of = {nid: (join_id, members) for join_id, members in groups for nid in members}
    columns: list[BoardColumn] = []
    emitted: set[str] = set()
    review_ids = [n.id for n in graph.nodes if n.type in ("review", "studio", "net")]
    for nid in flow_order(graph):
        node = nodes[nid]
        if node.type in ("review", "studio", "net"):  # phase 5: every User review node shares one column at the first one's position
            if "review" not in emitted:
                emitted.add("review")
                columns.append(_review_column(review_ids))
            continue
        if node.type not in ("agent", "check", "research"):
            continue
        if nid in group_of:
            join_id, members = group_of[nid]
            if join_id in emitted:
                continue
            emitted.add(join_id)
            title = f"{nodes[join_id].name.strip() or 'Join'} · {len(members)}"
            columns.append(BoardColumn(id=f"group:{join_id}", kind="group", title=title, node_ids=list(members)))
        else:
            columns.append(
                BoardColumn(id=f"node:{nid}", kind="node", title=node.name.strip() or "Unnamed", node_ids=[nid], node_type=node.type)
            )
    return columns


def hidden_check_columns(graph: WorkflowGraph) -> set[str]:
    """Column ids of the Tests check nodes, which only run the guard tests when `tests_in: ci`: the board hides them
    while no card sits there (docs/merge-stage.md, "State for the board"). The GitHub CI column stays (#854)."""
    return {f"node:{n.id}" for n in graph.nodes if n.type == "check" and getattr(n, "check_kind", None) == "test"}


def board_columns(flow: list[BoardColumn], prod_verify: bool = False, sandbox: bool = False) -> list[BoardColumn]:
    """The column before Failed is always Merge (docs/merge-stage.md). `prod_verify`: the workflow has a Prod verify
    node, so a verified task is Done after Deploying and Verifying (docs/prod.md). `sandbox`: the repo has a sandbox,
    so the merged commit waits in Sandbox first (docs/sandbox.md)."""
    after_merge = [
        *([BoardColumn(id="sandbox", kind="sandbox", title="Sandbox")] if sandbox else []),
        BoardColumn(id="deploying", kind="deploying", title="Deploying"),
        BoardColumn(id="verifying", kind="verifying", title="Verifying"),
        BoardColumn(id="verified", kind="verified", title="Done"),
    ] if prod_verify else []
    return [
        BoardColumn(id="backlog", kind="backlog", title="Backlog"),
        BoardColumn(id="ready", kind="ready", title="Ready"),
        *flow,
        BoardColumn(id="done", kind="done", title="Merge"),
        *after_merge,
        BoardColumn(id="failed", kind="failed", title="Failed"),
    ]


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _live_duration_ms(record_started: str | None, fallback: int | None) -> int | None:
    started = _parse_iso(record_started)
    if started is None:
        return fallback
    return max(0, int((datetime.now(timezone.utc) - started).total_seconds() * 1000))


def _latest_step(record: RunRecord, node_id: str) -> StepRecord | None:
    return max((s for s in record.steps if s.node_id == node_id), key=lambda s: s.index, default=None)


@dataclass
class _Placement:
    column: str
    branches_group: tuple[str, list[str]] | None = None  # (group column id, node ids)


def _active_column(record: RunRecord, columns: list[BoardColumn]) -> str | None:
    """Column of the run's active node(s), first in flow order; falls back to the latest step in a column."""
    column_of = {nid: (i, c.id) for i, c in enumerate(columns) for nid in c.node_ids}
    hits = [column_of[nid] for nid in record.active if nid in column_of]
    if not hits:
        name_cols = {c.title: (i, c.id) for i, c in enumerate(columns) if c.kind == "node"}
        hits = [name_cols[s.node_name] for s in record.steps if s.node_id in record.active and s.node_name in name_cols]
    if not hits:
        for s in sorted(record.steps, key=lambda s: s.index, reverse=True):
            if s.node_id in column_of:
                hits = [column_of[s.node_id]]
                break
    return min(hits)[1] if hits else None


def _waiting_step(record: RunRecord) -> StepRecord | None:
    """The User review step a waiting (or just answered, queued) run is parked at."""
    if record.waiting_step:
        step = next((s for s in record.steps if s.id == record.waiting_step), None)
        if step is not None:
            return step
    return max((s for s in record.steps if s.status == "waiting" and s.review is not None), key=lambda s: s.index, default=None)


def is_review_card(record: RunRecord | None, status: str) -> bool:
    """Waiting run, or a queued continuation (started, waiting step answered)."""
    return is_review_run(
        status, record.started_at if record is not None else None, record.wait_reason if record is not None else None,
    )


def _review_column(node_ids: list[str]) -> BoardColumn:
    return BoardColumn(id="review", kind="review", title="Review", node_ids=node_ids)


def _net_first_reason(record: RunRecord) -> str | None:
    """The summary of the latest Net first step, when it failed (the run then waits in the Planner's questions)."""
    steps = [s for s in record.steps if s.check_kind == "net_first"]
    last = max(steps, key=lambda s: s.index, default=None)
    return (last.summary or None) if last is not None and last.status == "failed" else None


def _card_review(record: RunRecord, project: Project | None = None) -> CardReview | None:
    step = _waiting_step(record)
    if step is None or step.review is None:
        return None
    rev = step.review
    url = review_comment_url(record.issue.url if record.issue else None, rev.comment_id)
    return CardReview(
        step_id=step.id, node_name=step.node_name, kind=rev.kind, since=step.started_at or record.started_at,
        questions=len(rev.questions), answered=rev.answered_at is not None, comment_url=url,
        reasons=list(rev.reasons), coder_says=rev.coder_says,
        nothing_fixed=rev.nothing_fixed,
        net_first=_net_first_reason(record) if rev.kind == "questions" else None,
    )


def _research_progress(record: RunRecord) -> tuple[int, int] | None:
    for s in sorted(record.steps, key=lambda s: s.index, reverse=True):
        if s.status == "running" and s.agents:
            done = sum(1 for a in s.agents if a.status not in ("pending", "running"))
            return done, len(s.agents)
    return None


def _branches(record: RunRecord, column: BoardColumn, graph: WorkflowGraph | None) -> list[BranchStatus]:
    """Latest wave of a group column: every member node with its step status (pending when not started)."""
    steps = [s for nid in column.node_ids if (s := _latest_step(record, nid)) is not None]
    wave = max(steps, key=lambda s: s.index).group if steps else None
    names = {n.id: n.name for n in graph.nodes} if graph else {}
    out: list[BranchStatus] = []
    for nid in column.node_ids:
        step = _latest_step(record, nid)
        if step is not None and (wave is None or step.group == wave):
            out.append(BranchStatus(node_id=nid, name=step.node_name, status=step.status, verdict=step.verdict))
        else:
            out.append(BranchStatus(node_id=nid, name=names.get(nid, nid), status="pending"))
    return out


def _row_risk(row: RunRow) -> Risk | None:
    try:
        return Risk.model_validate_json(row.risk_json) if row.risk_json else None
    except ValueError:
        return None


def _ci_line(step: StepRecord) -> str:
    if step.waiting_on is not None and step.waiting_on.kind == "main":
        return "Waiting for main: it has the same failure"
    done, total = (step.ci_checks + [0, 0])[:2]
    text = f"Waiting for CI, {done} of {total}" if total else "Waiting for CI to start"
    return text + (" · re-ran the failed jobs" if step.ci_reran else "")


def _card_run(
    row: RunRow, record: RunRecord | None, column: BoardColumn | None, graph: WorkflowGraph | None
) -> CardRun:
    live = is_executing(row.status)
    if record is None:
        pr = PrRef(number=row.pr_number, url=row.pr_url or "") if row.pr_number is not None else None
        error = RunError(reason=row.error_reason, message="") if row.error_reason else None
        return CardRun(
            ticket=row.ticket, seq=row.seq, kind=row.kind, status=row.status,  # type: ignore[arg-type]
            started_at=row.started_at, duration_ms=row.duration_ms, cost_usd=row.cost_usd, error=error, pr=pr,
            risk=_row_risk(row), risk_effective=effective_risk(_row_risk(row), row_diff_risk(row)), stack_on=row.stack_on,
        )
    current_steps = [s for nid in record.active if (s := _latest_step(record, nid)) is not None]
    attempt = next((f"try {s.attempt}/{s.max_attempts}" for s in current_steps if s.max_attempts), None)
    return CardRun(
        ticket=record.ticket,
        seq=record.seq,
        kind=record.kind,
        status=record.status,
        current=[s.node_name for s in current_steps],
        started_at=record.started_at,
        duration_ms=run_duration_ms(record) if live else record.duration_ms,
        waited_ms=record.waited_ms,
        cost_usd=record.cost_usd,
        attempt_label=attempt,
        ci=next((_ci_line(s) for s in current_steps if s.check_kind == "ci" and s.status == "running"), None),
        branches=_branches(record, column, graph) if column is not None and column.kind == "group" else [],
        error=record.error,
        pr=record.pr,
        risk=record.risk,
        risk_effective=effective_risk(record.risk, record.risk_diff),
        review=_card_review(record) if is_review_card(record, record.status) else None,
        research=_research_progress(record),
        stack_on=record.stack_on,
        stack_hold=record.stack_hold,
        step_time=step_time.view_for(record),
    )


def _add_verify_columns(columns: list[BoardColumn], column_by_id: dict[str, BoardColumn], sandbox: bool = False) -> None:
    """A board whose mode is Off still shows the tasks that have a verify run: add the columns after Merge."""
    full = board_columns([], prod_verify=True, sandbox=sandbox)
    at = next(i for i, c in enumerate(columns) if c.id == "done") + 1
    for offset, column in enumerate(c for c in full if c.kind in ("sandbox", "deploying", "verifying", "verified")
                                    if c.id not in column_by_id):
        columns.insert(at + offset, column)
        column_by_id[column.id] = column


def _verify_column(record: RunRecord) -> str:
    """The board column of a task's Prod verify run (the run must exist in `columns`, see `build_board`)."""
    if is_failed_or_cancelled(record.status):
        return "failed"
    if record.status == "succeeded":
        return "verified"
    info = record.verify
    if info is not None and info.phase == "sandbox" and not info.awaiting_approval:
        return "sandbox"
    deployed = info is not None and (info.phase in ("smoke", "outcome") or any(s.node_id == "deploy" and s.status == "succeeded" for s in record.steps))
    return "verifying" if deployed and record.status != "waiting" else "deploying"


def _card_verify(record: RunRecord) -> CardVerify | None:
    info = record.verify
    if info is None:
        return None
    sb = info.sandbox
    return CardVerify(
        seq=record.seq, status=record.status, phase=info.phase,
        sandbox=None if sb is None else CardSandbox(
            name=sb.name, phase=sb.phase, hold=sb.hold, result=sb.result, reason=sb.reason[:300],
            without_sandbox=sb.without_sandbox), awaiting_approval=info.awaiting_approval,
        release=info.release, url=info.url, sha=info.sha, error=record.error, toggle=info.toggle,
        recovery=info.recovery, rolled_back_to=info.rolled_back_to, revert_pr=info.revert_pr, fix_seq=info.fix_seq,
        wait_for=info.wait_for, deploy_tickets=list(info.deploy_tickets), live_note=info.live_note,
    )


def _ready_key(card: BoardCard, ready_since: dict[int, datetime | None]) -> tuple[bool, bool, float, float, int]:
    since = ready_since.get(card.number)
    return (
        card.low_priority,
        card.queue_pos is None,
        card.queue_pos or 0.0,
        since.timestamp() if since else float("inf"),
        card.number,
    )


def _merge_line_fields(
    stage: dict[str, Any] | None, entry: dict[str, Any] | None, paused: bool, active: bool, verify_phase: str | None,
) -> dict[str, Any]:
    """`merge_step`, `merge_step_started_at`, `merge_line_pos` and `merge_line_after` of a card (docs/merge-stage.md):
    the step of its turn, its place in the line (1 = in turn) and the issue just ahead. A merged PR whose turn still
    runs (Prod verify) is in turn at `deploy` or `verify`."""
    if entry is None:
        return {}
    if verify_phase is not None:
        return {"merge_step": verify_phase, "merge_step_started_at": (stage or {}).get("phase_started_at"),
                "merge_line_pos": 1}
    step: str = "paused" if paused else "queued"
    since: str | None = None
    if stage is not None and stage.get("status") == "running" and active:
        step, since = str(stage.get("phase") or "rebase"), stage.get("phase_started_at") or stage.get("started_at")
    elif stage is not None and stage.get("stepped_aside"):
        step, since = "stepped_aside", stage.get("finished_at")
    return {"merge_step": step, "merge_step_started_at": since, "merge_line_pos": entry["pos"],
            "merge_line_after": entry["after"], "merge_steps": _merge_steps(stage)}


#: the steps row of the card (Rebase, Tests, CI, Merge) a stage record step belongs to, by name prefix
_ROW_OF_STEP: tuple[tuple[str, str], ...] = (
    ("Rebase", "rebase"), ("Resolve", "rebase"), ("Tests", "tests"), ("Fix", "tests"), ("Push", "ci"), ("Checks", "ci"),
    ("Rerunning", "ci"), ("Merge", "merge"), ("Verify", "verify"),
)
_STEP_STATUS = {"succeeded": "done", "failed": "failed", "skipped": "skipped"}


def _merge_steps(stage: dict[str, Any] | None) -> dict[str, str] | None:
    """How each finished step of the stage's record ended (`done`, `skipped`, `failed`), by steps-row id; the latest
    step of a row wins. None when there is no stage record."""
    if not stage or not isinstance(stage.get("steps"), list):
        return None
    out: dict[str, str] = {}
    for s in stage["steps"]:
        name, status = str(s.get("name", "")), _STEP_STATUS.get(str(s.get("status")))
        row = next((r for prefix, r in _ROW_OF_STEP if name.startswith(prefix)), None)
        if row is not None and status is not None:
            out[row] = status
    return out or None


#: the short reason a PR is in "Can't merge yet" (the gate that stopped it); falls back to the stage summary
MERGE_GATE_REASON: dict[str, str] = {
    "needs_review": "Needs your review",
    "draft": "Draft",
    "checks": "Checks failing on the PR",
    "pending": "Waiting for CI",
    "conflict": "Conflict with main",
    "resolving": "Resolving a conflict",
    "behind": "Behind main",
    "blocked": "Blocked on GitHub",
    "sha_mismatch": "The PR changed since it was reviewed",
    "merge_failed": "The merge failed",
    "error": "Could not check the PR",
    "unknown": "Not checked yet",
}
_MERGE_GROUP_RANK = {"line": 0, "blocked": 1, "merged": 2}


def _merge_group(column_id: str, state: str | None, in_line: bool) -> str | None:
    """The Merge column's group of a card (docs/merge-stage.md): `line` (waiting for or holding the turn), `blocked`
    ("Can't merge yet": a gate stopped it) or `merged`. None outside the column or before the PR was checked."""
    if column_id != "done":
        return None
    if in_line or state in ("merging", "train", "base_red"):
        return "line"
    if state == "merged":
        return "merged"
    return "blocked" if state is not None else None


def _merge_order(card: BoardCard) -> tuple[int, float, float, int]:
    """The Merge column's order: the line by place (in turn first), then Can't merge yet, then Merged by date."""
    rank = _MERGE_GROUP_RANK.get(card.merge_group or "blocked", 1)
    return (rank, float(card.merge_line_pos or 10**6), -_ts(card.updated_at), card.number)


def _ts(value: str) -> float:
    parsed = _parse_iso(value)
    return parsed.timestamp() if parsed else 0.0


def _verify_phase(vrecord: Any, verify_turns: dict[int, Any], number: int) -> str | None:
    """A merged PR keeps the turn of the line until its Prod verify run is over: `deploy` or `verify`."""
    if number not in verify_turns or vrecord is None:
        return None
    return "deploy" if getattr(vrecord, "verify", None) is None or vrecord.verify.phase == "deploy" else "verify"


def _line_text(entry: dict[str, Any] | None, run: Any, base_merged: bool = False) -> str | None:
    """What a card that waits in the merge line shows: its place, or the stack it waits for."""
    if run is not None and getattr(run, "stack_hold", None) is None and getattr(run, "stack_on", None) is not None:
        if base_merged:  # the base is merged: not "stacked" any more, only its move onto main is left
            return f"#{run.stack_on} merged: moving onto main"
        return f"after #{run.stack_on}, stacked"
    if run is not None and getattr(run, "stack_hold", None) is not None:
        return run.stack_hold.card_text()
    if entry is None:
        return None
    return f"In line, #{entry['pos']}" + (f", after #{entry['after']}" if entry["after"] else "")


def _stack_base_merged(run: Any, latest: dict[int, RunRow]) -> bool:
    base = latest.get(run.stack_on) if run is not None and getattr(run, "stack_on", None) is not None else None
    return base is not None and base.pr_state == "merged"


def _retarget_note(note: dict[str, Any] | None, run: Any) -> str | None:
    """The stacker's "moving onto main conflicts" text, while it belongs to the card's current run."""
    if note is None or run is None or note.get("run") != run.seq:
        return None
    return str(note["detail"]) if note.get("detail") else None


def _review_reason(detail: dict[str, Any] | None, run: Any, pr: int | None) -> str | None:
    """Why the PR waits for a review: the stored text of the latest merge outcome, while it is the card's own run and PR."""
    if not detail or detail.get("outcome") != "needs_review" or run is None:
        return None
    if detail.get("run_seq") != run.seq or detail.get("pr") != (pr or 0):
        return None
    return str(detail["detail"]) if detail.get("detail") else None


def _merge_detail(
    stage: dict[str, Any] | None, state: str | None, line_text: str | None = None, retarget_note: str | None = None,
    review_reason: str | None = None,
) -> str | None:
    """The merge stage's latest line, while it runs or after it failed: what the card shows next to its badge. A PR
    waiting in the merge line shows its place."""
    if state == "needs_review":
        return review_reason
    if state == "train":
        return line_text or "waiting in the merge line"
    if state == "conflict" and retarget_note:
        return retarget_note  # "Can't merge: moving onto main conflicts in ..."
    waiting = state == "pending" and stage is not None and stage.get("waiting") is True
    if stage is None or (state not in ("merging", "merge_failed") and not waiting):
        return None
    detail = stage.get("detail")
    if not detail:
        return None
    if state in ("merging", "pending"):
        aside = "Stepped aside: "
        if str(detail).startswith(aside):  # the turn was given up: the wait text follows the reason
            return f"{aside}{wait_text(str(detail)[len(aside):]).rstrip('. ')}. Retries at its next turn."
        return wait_text(str(detail))
    return str(detail)


def _test_time_note(stage: dict[str, Any] | None) -> str | None:
    """"Adds 34 s of tests" when the merge stage compared the PR's test times and found it over the budget."""
    tt = stage.get("test_time") if stage else None
    if not isinstance(tt, dict) or not isinstance(tt.get("added_s"), (int, float)):
        return None
    return f"Adds {max(0, round(tt['added_s']))} s of tests"


_WAIT_CI = re.compile(r"^Waiting for (.+?) \(running (\d+)m\)")


def wait_text(detail: str) -> str:
    """What a merging card waits for, in plain words: "Waiting for `test` (running 6m)" -> "Waiting for CI: test · 6m"."""
    detail = detail.removeprefix("Checks:").strip()
    if m := _WAIT_CI.match(detail):
        return f"Waiting for CI: {m.group(1).replace('`', '')} · {m.group(2)}m"
    if detail.startswith("Waiting for the required GitHub checks"):
        return "Waiting for CI"
    return detail


_STALE_STATES = ("merging", "merge_failed", "sha_mismatch", "pending")


def _stage_run_seq(stage: dict[str, Any] | None) -> int | None:
    seq = stage.get("run_seq") if stage else None
    return seq if isinstance(seq, int) else None


def _stale_merge(stage: dict[str, Any] | None, state: str | None, row: Any) -> bool:
    """The card's latest run is newer than the run whose PR the stage merged: that state belongs to an earlier run."""
    seq = _stage_run_seq(stage)
    return row is not None and state in _STALE_STATES and seq is not None and row.seq > seq


def _merge_summary(stage: dict[str, Any] | None, state: str | None) -> str | None:
    """The one-line summary of a failed stage. A stage saved before summaries existed falls back to the first
    meaningful line of its detail."""
    if stage is None or state not in ("merge_failed", "sha_mismatch"):
        return None
    summary = stage.get("summary")
    if isinstance(summary, str) and summary:
        return summary
    return merge_summary.fallback_summary(str(stage.get("detail") or "")) or None


def _merge_run_seq(stage: dict[str, Any] | None, state: str | None) -> int | None:
    return _stage_run_seq(stage) if state in ("merge_failed", "sha_mismatch") else None


def build_board(project: Project, engine: Engine, runtime: BoardRuntime, workflow_id: str) -> Board:
    """The board of one workflow (docs/workflows.md §4, §6).

    Columns come from the workflow's active version. Cards: issues it claims (with their latest run of this workflow),
    plus, when the board sets `backlog: all`, the open unclaimed issues carrying all its `filter_labels` in its Backlog.
    A ticket with no board belongs on the Triage page only (docs/triage.md). Raises `WorkflowNotFound` and
    `WorkflowInactive` (no active version, or an unusable one)."""
    store = WorkflowStore(project)
    meta = store.meta(workflow_id)
    try:
        version = store.active(workflow_id)
    except WorkflowInvalid as exc:
        raise WorkflowInactive(workflow_id, str(exc)) from exc
    if version is None:
        raise WorkflowInactive(workflow_id)
    status = runtime.status()
    viewer = ticket_ok.cached_viewer(runtime)
    confirmed = ticket_ok.confirmed_numbers(engine)
    graph = version.graph
    from . import prod_verify

    verifies = prod_verify.verify_node(graph) is not None
    mode = prod_verify.get_mode(engine, workflow_id) if verifies else "off"
    # the Deploying / Verifying / Done columns show once the board verifies (mode not Off), or for a task that still has
    # a verify run from before it was switched off
    has_sandbox = bool(sandbox_mod.names(project))
    tests_in = load_settings(project).tests_in
    columns = board_columns(flow_columns(graph), prod_verify=mode != "off", sandbox=has_sandbox)
    column_by_id = {c.id: c for c in columns}
    flow = [c for c in columns if c.kind in ("node", "group", "review")]
    trigger = trigger_label(graph)
    needed = set(meta.filter_labels)

    with Session(engine) as session:
        issues = list(session.exec(select(IssueRow)).all())
        run_rows = list(session.exec(select(RunRow).where(col(RunRow.issue_number).is_not(None))).all())

    by_number = {i.number: i for i in issues}
    final_pr: dict[int, int] = {}  # integrated umbrella in `merging` -> its final PR: that review run joins the merge line
    if load_settings(project).umbrellas:
        from .runtime import integration

        for u in integration.integrated_umbrellas(engine):
            st = integration.state(engine, u)
            if st.get("phase") == "merging" and st.get("pr"):
                final_pr[u] = int(st["pr"])
    latest: dict[int, RunRow] = {}
    latest_verify: dict[int, RunRow] = {}
    held_seq: dict[int, int] = {}  # issue -> seq of its newest run cancelled before it started (a Backlog hold)
    feedback_pending: set[int] = set()
    umbrella_runs: set[int] = set()  # issues mifal has run an umbrella run for
    for r in run_rows:
        n = r.issue_number
        assert n is not None
        if r.kind == "umbrella":
            umbrella_runs.add(n)
        if r.kind == "verify":  # after the merge: its own card state, never the task's latest run
            if r.workflow_id in (None, workflow_id):
                if n not in latest_verify or r.seq > latest_verify[n].seq:
                    latest_verify[n] = r
            continue
        if r.kind == "review" and not (n in final_pr and r.pr_number == final_pr[n]):
            continue  # a rerun of the reviews changes nothing about the card (but an umbrella's final PR joins the line)
        if is_withdrawn_feedback(r.kind, r.status, r.started_at):
            continue  # a feedback run cancelled before it started: the card is as it was
        if r.workflow_id not in (None, workflow_id):
            continue  # a run of another workflow (the issue was moved here since): not this board's history
        if is_cancelled_unstarted(r.kind, r.status, r.started_at):
            # a queued run held in Backlog: the card shows as if it did not exist, and so do the runs before it
            held_seq[n] = max(held_seq.get(n, 0), r.seq)
            continue
        if n not in latest or r.seq > latest[n].seq:
            latest[n] = r
        if r.kind == "feedback" and is_live(r.status):
            feedback_pending.add(n)
    for n, seq in held_seq.items():
        if n in latest and latest[n].seq < seq:
            del latest[n]  # held after that run (a retry moved to Backlog): the old failure does not decide the column

    from .merge_manager import (  # it imports this module
        enabled, line_view, mark_matches_run, merge_states, outcome_details, retarget_conflicts, review_marks, stage_records,
        turn_history,
    )

    deploys_paused = prod_verify.deploys_paused(project)
    from . import base_health  # import merge_manager, which imports this module

    merge_on = enabled(project)  # off: no marks or merge badges, whatever an earlier merge run left
    marks = review_marks(engine) if merge_on else {}
    merge_state = merge_states(engine) if merge_on else {}
    outcome_texts = outcome_details(engine) if merge_on else {}
    stages = stage_records(engine) if merge_on else {}
    retargets = retarget_conflicts(engine) if merge_on else {}
    line = line_view(engine, runtime) if merge_on else {}
    snapshot = base_health.snapshot(engine) if merge_on else None
    line_paused = bool(snapshot and snapshot.paused)
    stage_active = getattr(runtime, "merge_stage_active", None)
    verify_turns = getattr(runtime, "verify_turns", {})

    def runtime_active(number: int) -> bool:
        return bool(stage_active(number)) if stage_active is not None else False

    umbrellas_on = load_settings(project).umbrellas  # toggle mifal-167-umbrellas (features.is_on)
    stack_setting = load_settings(project).stack_umbrellas
    tracking_column = flow[0].id if flow else "ready"
    integrated = _integrated_states(engine) if umbrellas_on else {}
    lane_steps = _lane_steps(engine, integrated)
    cards: list[BoardCard] = []
    ready_since: dict[int, datetime | None] = {}
    overlap_of: dict[int, set[int]] = {}  # issue #206: the tickets each live run's plan overlaps
    for issue in issues:
        labels: list[str] = json.loads(issue.labels_json)
        mine = issue.workflow_id == workflow_id
        if not mine and issue.workflow_id is None and issue.number in final_pr and issue.number in latest:
            mine = True  # an umbrella has no workflow of its own: its final PR's review run puts it on this board
        if issue.workflow_id is not None and not mine:
            continue  # claimed by another workflow
        row = latest.get(issue.number) if mine else None
        if not mine:
            if issue.state != "open":
                continue
            # an unclaimed ticket waits on the Triage page, not here (#522); a bare trigger label that still needs a
            # workflow stays visible on every board, where it is chosen
            sub_parent = by_number.get(issue.parent) if issue.parent else None
            waiting_sub = (
                sub_parent is not None and sub_parent.workflow_id == workflow_id and issue.number not in latest
                and ticket_ok.waiting_sub(issue, sub_parent, viewer, confirmed)
            )  # a sub-ticket that waits for the OK shows on its umbrella's board, whatever `backlog` says
            if not waiting_sub and not issue.needs_workflow and (meta.backlog != "all" or not needed <= set(labels)):
                continue
            column_id = "backlog"
        else:
            if issue.state == "closed" and row is None:
                continue
            record: RunRecord | None = None
            if row is not None and (needs_run_record(row.status) or row.stack_held):
                try:
                    record = runtime.index.load(row.ticket, row.seq)
                except (FileNotFoundError, ValueError):
                    record = None
            if row is not None and is_review_run(
                row.status, record.started_at if record else row.started_at, row.wait_reason,
            ):
                if "review" not in column_by_id:
                    # the run waits at a review node of its own snapshot, which the active version no longer has
                    review = _review_column([])
                    columns.insert(next(i for i, c in enumerate(columns) if c.id == "done"), review)
                    column_by_id["review"] = review
                column_id = "review"
            elif row is not None and row.status == "waiting" and row.wait_reason == "usage_limit":
                column_id = "ready"  # paused for the Claude usage limit: the engine resumes it, the owner has nothing to do
            elif row is not None and is_live(row.status):
                column_id = "ready" if row.status == "queued" else None
                if column_id is None and record is not None:
                    column_id = _active_column(record, flow)
                column_id = column_id or "ready"
            elif trigger in labels:
                column_id = "ready"
            elif row is not None and row.error_reason == "set_aside":
                column_id = "backlog"  # set aside by an autonomous umbrella: out of the way, not "Failed" (docs/autonomous-umbrella.md)
            elif row is not None:
                column_id = "done" if row.status == "succeeded" else "failed"
            elif issue.state == "open" and not (
                issue.umbrella and not issue.tracking and issue.number in umbrella_runs
            ):
                column_id = "backlog"  # a stopped umbrella that mifal tracked is closing, never a Backlog ticket
            else:
                continue

        step = lane_steps.get(issue.number)
        if step is not None:  # #1582: a step of a lane never runs; it waits in Backlog (a closed one has no card)
            if issue.state != "open":
                continue
            column_id = "backlog"
        card_state = merge_state.get(issue.number) if mine else None
        card_stage = stages.get(issue.number) if mine else None
        if _stale_merge(card_stage, card_state, row):  # a newer run exists: the PR of the old run is not this card's
            card_state, card_stage = None, None
        group = _merge_group(column_id, card_state, issue.number in line) if mine and merge_on else None
        hold_text = _decision_hold(project, engine, issue.number, row) if card_state == "needs_review" else None

        tracking = umbrellas_on and mine and issue.umbrella and issue.tracking and issue.state == "open"
        final_phase = str(integrated[issue.number].get("phase") or "subs") if tracking and issue.number in integrated else None
        if final_phase in ("merging", "closing"):
            # run as one: the final PR is in the merge line of the base branch, like any PR
            column_id = "done"
            group = _merge_group("done", card_state, issue.number in line) if merge_on else None
            if group is None:  # the merge line has no state of the final PR yet: the stored CI read stands in
                final_state = _final_pr_state(final_phase, integrated[issue.number].get("ci_state"))
                group = "merged" if final_state == "merged" else "blocked" if final_state in ("ci_failed", "needs_review") else "line"
        elif final_phase == "stuck":
            column_id = column_id if column_id == "review" else "failed"  # Check again is on the card
        elif tracking:
            column_id = tracking_column  # Tracking: the umbrella is in progress while its sub-tickets run
        verify_card: CardVerify | None = None
        vrecord = None
        vrow = latest_verify.get(issue.number) if mine and verifies else None
        if vrow is not None and (row is None or vrow.seq > row.seq):
            try:
                vrecord = runtime.index.load(vrow.ticket, vrow.seq)
            except (FileNotFoundError, ValueError):
                vrecord = None
            if vrecord is not None:
                verify_card = _card_verify(vrecord)
                column_id = _verify_column(vrecord)
                if "deploying" not in column_by_id or column_id not in column_by_id:
                    _add_verify_columns(columns, column_by_id, sandbox=column_id == "sandbox" or has_sandbox)

        if not mine:
            record = None
        if record is not None and record.overlaps and row is not None and is_active(row.status):
            overlap_of[issue.number] = {o.ticket for o in record.overlaps if o.ticket != issue.number}
        blockers = open_blockers(issue.blocked_by_json)
        is_umbrella = umbrellas_on and issue.umbrella
        subs = build_sub_tickets(
            issues, latest, issue.number, runtime,
            str(integrated[issue.number].get("branch") or integration_branch(issue.number)) if issue.number in integrated else None,
            lane_steps,
        ) if is_umbrella else []
        ready_since[issue.number] = issue.ready_since
        run_stack = _card_run(row, record, column_by_id[column_id], graph) if row is not None else None
        if run_stack is not None and record is not None and is_executing(record.status):
            live = progress_mod.for_run(project.root, record)
            run_stack.progress = StepProgressData.model_validate(next(iter(live.values()))) if live else None
        cards.append(
            BoardCard(
                blocked_by=blockers,
                blocked_waiting=column_id == "ready" and bool(blockers) and _unstarted_issue_run(row),
                number=issue.number,
                title=issue.title,
                url=issue.url,
                state=issue.state,  # type: ignore[arg-type]
                labels=labels,
                author=issue.author,
                written_by=ticket_ok.written_by_model(issue.author, viewer),
                awaiting_ok=row is None and (
                    (column_id == "ready" and ticket_ok.awaiting(issue, viewer, confirmed, [i for i in issues if i.parent == issue.number] if is_umbrella else []))
                    or (column_id == "backlog" and ticket_ok.waiting_sub(issue, by_number.get(issue.parent) if issue.parent else None, viewer, confirmed))
                ),
                assignees=json.loads(issue.assignees_json),
                created_at=issue.created_at,
                updated_at=issue.updated_at,
                column=column_id,
                queue_pos=issue.queue_pos,
                low_priority=issue.low_priority,
                run=run_stack,
                feedback_pending=issue.number in feedback_pending,
                workflow_id=issue.workflow_id,
                needs_workflow=issue.needs_workflow and issue.workflow_id is None,
                merge_reviewed=mark_matches_run(marks.get(issue.number), *_pr_and_seq(row)),
                merge_state=card_state,  # type: ignore[arg-type]
                merge_group=group,  # type: ignore[arg-type]
                merge_gate=(MERGE_GATE_REASON.get(card_state or "") or _merge_summary(card_stage, card_state))
                if group == "blocked" else None,
                merge_held=hold_text is not None,
                merge_detail=hold_text or _merge_detail(
                    card_stage, card_state,
                    _line_text(line.get(issue.number), run_stack, _stack_base_merged(run_stack, latest)),
                    _retarget_note(retargets.get(issue.number), run_stack),
                    _review_reason(outcome_texts.get(issue.number), run_stack, row.pr_number if row else None)),
                **(_merge_line_fields(card_stage, line.get(issue.number), line_paused,
                                      bool(card_stage) and runtime_active(issue.number),
                                      _verify_phase(vrecord, verify_turns, issue.number)) if mine else {}),
                test_time_note=_test_time_note(card_stage),
                merge_summary=_merge_summary(card_stage, card_state),
                merge_run_seq=_merge_run_seq(card_stage, card_state),
                verify=verify_card,
                model_override=issue.model_override,
                effort_override=issue.effort_override,
                umbrella=umbrellas_on and issue.umbrella,
                lane=CardLane(ticket=step.ticket, step=step.n, steps=step.of) if step is not None and step.ticket is not None and step.n else None,
                tracking=tracking,
                sub_done=issue.sub_done if umbrellas_on else 0,
                sub_total=issue.sub_total if umbrellas_on else 0,
                parent=issue.parent if umbrellas_on else None,
                no_stack=umbrellas_on and issue.no_stack,
                sub_tickets=subs,
                stack_enabled=(stack_setting and not issue.no_stack) if is_umbrella else None,
                stack_hold=next((t.stack_hold for t in subs if t.stack_hold is not None and t.stack_hold.kind != "lane"), None),
            )
        )

    _flag_dependency_loops(cards, issues, status.repo)
    _flag_overlaps(cards, overlap_of)
    carried = getattr(getattr(runtime, "stack", None), "carried_from", None) or {}
    for c in cards:
        c.carried_from = carried.get(c.number)
    if umbrellas_on:
        _flag_inspector_suggestions(cards, engine)
        _flag_umbrella_mode(cards, integrated)
        _flag_final_pr(cards, integrated)
        _flag_autonomous(cards, integrated, engine)
    ready = sorted((c for c in cards if c.column == "ready"), key=lambda c: _ready_key(c, ready_since))
    others = sorted((c for c in cards if c.column not in ("ready", "done")), key=lambda c: c.updated_at, reverse=True)
    merge = sorted((c for c in cards if c.column == "done"), key=_merge_order)
    cards = [*ready, *others, *merge]
    counts: dict[str, int] = {}
    for c in cards:
        counts[c.column] = counts.get(c.column, 0) + 1
    if tests_in == "ci":  # the Tests column (guard tests only) shows only for a card that still sits there
        hidden = hidden_check_columns(graph)
        columns[:] = [c for c in columns if not (c.id in hidden and counts.get(c.id, 0) == 0)]
    for column in columns:
        column.count = counts.get(column.id, 0)

    return Board(
        tests_in=tests_in,
        repo=status.repo,
        workflow=workflow_id,
        workflow_version=version.version,
        columns=columns,
        cards=cards,
        runtime=status,
        synced_at=status.last_sync_at,
        merge_enabled=merge_on,
        prod_verify=verifies,
        prod_verify_mode=mode,
        deploys_paused=deploys_paused,
        quarantine_overdue=flaky.overdue_count(engine),
        base_health=snapshot,
        disk=_disk_banner(project),
        merge_turn_seconds=[float(h["seconds"]) for h in turn_history(engine) if isinstance(h.get("seconds"), (int, float))]
        if merge_on else [],
    )


def _disk_banner(project: Project) -> DiskBanner | None:
    """#359: set only while the free space is below the limit."""
    from . import disk
    from .settings import load_settings

    need = load_settings(project).min_free_disk_gb
    free = disk.free_gb(project.root)
    if free >= need:
        return None
    return DiskBanner(free_gb=round(free, 1), need_gb=need, reason=disk.waiting_reason(free, need))


def _flag_overlaps(cards: list[BoardCard], overlap_of: dict[int, set[int]]) -> None:
    """The "overlaps #N" badge (issue #206): both tickets must be open cards; the badge shows on both of them."""
    open_cards = {c.number for c in cards if c.state == "open"}
    found: dict[int, set[int]] = {}
    for a, others in overlap_of.items():
        for b in others:
            if a in open_cards and b in open_cards:
                found.setdefault(a, set()).add(b)
                found.setdefault(b, set()).add(a)
    for c in cards:
        c.overlaps = sorted(found.get(c.number, ()))


def _flag_inspector_suggestions(cards: list[BoardCard], engine: Engine) -> None:
    """The umbrella inspector's pause or re-plan that waits for the owner: the card says so and links to the umbrella run."""
    from .runtime.manager import store

    by_ticket: dict[int, CardSuggestion] = {}
    for row in store.list_problems(engine, "waiting_owner"):
        if row.kind != "inspector" or row.ticket is None:
            continue
        detail = store.data_of(row)
        kind = detail.get("action")
        if kind in ("pause", "replan", "run_as_one") and isinstance(detail.get("umbrella"), int):
            by_ticket[row.ticket] = CardSuggestion(kind=kind, umbrella=detail["umbrella"], key=row.key, link=row.link)
    for card in cards:
        card.inspector_suggestion = by_ticket.get(card.number)


def _integrated_states(engine: Engine) -> dict[int, dict[str, Any]]:
    """The stored state of every umbrella that runs as one."""
    from .runtime import integration

    return {n: integration.state(engine, n) for n in integration.integrated_umbrellas(engine)}


def integration_branch(number: int) -> str:
    from .runtime import integration

    return integration.branch_name(number)


def _flag_umbrella_mode(cards: list[BoardCard], integrated: dict[int, dict[str, Any]]) -> None:
    """Run as one: the mode on the umbrella card and on its sub-ticket cards (the phase and the branch too)."""
    for card in cards:
        umbrella = card.number if card.number in integrated else card.parent if card.parent in integrated else None
        if umbrella is not None:
            st = integrated[umbrella]
            card.umbrella_mode, card.umbrella_phase = "integrated", str(st.get("phase") or "subs")
            card.umbrella_branch = str(st.get("branch") or integration_branch(umbrella))
        elif card.umbrella:
            card.umbrella_mode = "separate"


_MERGE_STATE_ROW = {"merging": "merging", "train": "merging", "base_red": "merging", "merged": "merged",
                    "needs_review": "needs_review"}


def _final_pr_state(phase: str, ci_state: str | None, merge_state: str | None = None) -> str:
    """The row's state of the final PR: from the phase, and while it is being merged from the CI read kept in the
    umbrella's stored state (`_note_final_ci`)."""
    if phase in ("closing", "done"):
        return "merged"
    if phase == "stuck":
        return "stuck"
    if phase == "fixing":
        return "ci_failed"
    if phase == "your_turn":
        return "needs_review"  # #1532: the gate ended; the owner reads the result
    if phase != "merging":
        return "waiting_ci"  # the CI read is of the PR being merged; before that it may be of an older head
    if merge_state in _MERGE_STATE_ROW:  # the merge line's own state of the PR wins over the stored CI read
        return _MERGE_STATE_ROW[merge_state]
    return {"failed": "ci_failed", "draft": "needs_review", "green": "merging"}.get(ci_state or "", "waiting_ci")


def _flag_autonomous(cards: list[BoardCard], integrated: dict[int, dict[str, Any]], engine: Engine) -> None:
    """#1535: the promises and the owner's turn on the card of an open autonomous umbrella, and the run that is its page."""
    from .runtime import umbrella_progress

    for card in cards:
        st = integrated.get(card.number)
        if st is None or st.get("autonomous") is not True or card.state != "open" or not card.umbrella:
            continue
        counts = umbrella_progress.card_counts(engine, card.number, st)
        with Session(engine) as s:
            seq = s.exec(select(RunRow.seq).where(RunRow.ticket == str(card.number), RunRow.kind == "umbrella").order_by(col(RunRow.seq).desc())).first()
        card.autonomous = CardAutonomous(
            promises_met=counts[0] if counts else None, promises_total=counts[1] if counts else None,
            your_turn=umbrella_progress.waits_for_owner(engine, card.number, st) is not None, run_seq=seq,
            on_hold=umbrella_progress.on_hold_text(engine, card.number, str(st.get("phase") or "subs")) is not None,
        )


def _flag_final_pr(cards: list[BoardCard], integrated: dict[int, dict[str, Any]]) -> None:
    """Run as one: the in-branch counts and, once the final PR exists, its row on the umbrella card. The PR's state and CI
    counts are read from the umbrella's stored state (`waiting_ci` and no counts until the first read)."""
    for card in cards:
        if card.umbrella_mode != "integrated" or not card.umbrella or not card.tracking:
            continue
        subs = [t for t in card.sub_tickets if t.stack_state not in ("closed_not_planned", "in_lane")]
        card.branch_total = len(subs)
        card.branch_done = sum(1 for t in subs if t.stack_state in ("in_branch", "merged"))
        st = integrated.get(card.number, {})
        phase = card.umbrella_phase or "subs"
        if phase == "subs" or not st.get("pr"):
            continue
        card.final_pr = FinalPr(
            number=int(st["pr"]), url=st.get("pr_url"), state=_final_pr_state(phase, st.get("ci_state"), card.merge_state),  # type: ignore[arg-type]
            branch=card.umbrella_branch, ci_done=st.get("ci_done"), ci_total=st.get("ci_total"),
        )


def _decision_hold(project: Project, engine: Engine, number: int, row: RunRow | None) -> str | None:
    """The text of the autonomy hold (issue #622) on a card whose merge waits for the owner's approval, else None."""
    if row is None:
        return None
    from . import autonomy
    return autonomy.merge_hold(project, engine, number, row.seq)


def _pr_and_seq(row: RunRow | None) -> tuple[int | None, int | None]:
    return (row.pr_number, row.seq) if row is not None else (None, None)


def stack_of(engine: Engine, index: Any, ticket: str, stack_on: int | None) -> RunStack | None:
    """The run page's stack strip: the blocker below and the runs stacked on top of this ticket (None = neither)."""
    if not ticket.isdigit():
        return None
    number = int(ticket)

    def ref(n: int, run: RunRow | None, session: Session) -> StackRef:
        issue = session.get(IssueRow, n)
        if issue is None:
            return StackRef(number=n, stack_state=_stack_state_bare(run), run_seq=run.seq if run else None)
        return StackRef(
            number=n, title=issue.title, url=issue.url, state=issue.state,  # type: ignore[arg-type]
            stack_state=_stack_state(issue, run, False),  # type: ignore[arg-type]
            run_seq=run.seq if run else None,
        )

    with Session(engine) as session:
        below: StackRef | None = None
        if stack_on is not None:
            lrow = session.exec(
                select(RunRow).where(RunRow.ticket == str(stack_on), col(RunRow.kind).not_in(("review", "verify")))
                .order_by(col(RunRow.seq).desc()).limit(1)
            ).first()
            below = ref(stack_on, lrow, session)
        above = [ref(int(r.ticket), r, session) for r in index.stacked_on(number)]
    if below is None and not above:
        return None
    return RunStack(on=below, above=above)


def _stack_state_bare(run: RunRow | None) -> str:
    return "queued" if run is None else ("merged" if run.pr_state == "merged" else "coding")
