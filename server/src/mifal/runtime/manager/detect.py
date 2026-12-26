"""Problem detection for the board manager (docs/manager.md). Detectors only read; they return `Problem`s.

Every problem has a cause key: a hash of kind, ticket, run, head sha and failing ids. The same cause gives the same
key on every sweep, as the attention ids do."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from ... import merge_hold
from ... import merge_manager as mm
from ...db import IssueRow, MergeOutcomeRow, RunRow
from ...schemas import AttentionItem
from ..runindex import RunIndex, latest_runs
from ..states import ACTIVE, is_failed_or_interrupted
from .. import web_requests as web_req
from ..leftovers import short as leftovers_short
from . import facts

ATTENTION_KINDS = ("question", "environment", "run_failed", "merge_failed", "needs_review")
STUCK_FACTOR = 3
STUCK_MIN = timedelta(minutes=20)
#: a running Tests step whose counts have not moved for this long is stalled (#836)
TEST_STALL = timedelta(minutes=10)
READY_IDLE = timedelta(hours=2)
WAITING_IDLE = timedelta(hours=12)
LOOP_SAME_CHECK = 3


@dataclass
class Problem:
    key: str
    kind: str
    ticket: int | None
    summary: str
    link: str = ""
    run_seq: int | None = None
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass
class DetectCtx:
    repo_id: str
    engine: Engine
    index: RunIndex
    now: datetime
    free_slots: int
    attention: Callable[[], list[AttentionItem]] | None = None
    #: a step is stuck at this many times its usual duration (`manager.stuck_factor`)
    stuck_factor: int = STUCK_FACTOR
    #: (run, step) -> what the step waits for (a baseline or a check slot), or None; a progressing wait is not stuck
    wait_of: Callable[[Any, Any], Any] | None = None
    #: (run, step) -> the live progress snapshot of a Tests step (`runtime.progress`), or None
    progress_of: Callable[[Any, Any], dict[str, Any] | None] | None = None
    #: the processes the leftover watcher flagged (`leftovers.Runaway`); None = no watcher (a standalone runtime)
    runaways: Callable[[], list[Any]] | None = None
    #: the repo's project (reads a held PR's run record for the board manager's brief); None in a bare context
    project: Any = None
    #: Claude's usage limit is in effect: nothing is stuck, so the standstill detector says nothing
    usage_limited: bool = False


def cause_key(kind: str, ticket: int | str | None, run: int | str | None, head: str | None, ids: list[str] | tuple[str, ...]) -> str:
    """The same cause gives the same key; any change of kind, ticket, run, head or failing ids gives a new one."""
    parts = [kind, ticket if ticket is not None else "", run if run is not None else "", head or "", *sorted(ids)]
    return hashlib.sha256("\x1f".join(str(p) for p in parts).encode("utf-8", errors="replace")).hexdigest()[:12]


def _when(value: datetime | str | None) -> datetime | None:
    """A stored timestamp as an aware UTC datetime (SQLite hands datetimes back naive)."""
    if value is None or value == "":
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _link(ctx: DetectCtx, sub: str = "") -> str:
    from ...attention import repo_link

    return repo_link(ctx.repo_id, sub)


def _ticket(value: str | int | None) -> int | None:
    return int(value) if value is not None and str(value).isdigit() else None


def _latest_runs(engine: Engine) -> dict[int, RunRow]:
    """Open issue number -> its latest run (a withdrawn feedback run and a verify run are not the ticket's state)."""
    with Session(engine) as s:
        issues = {i.number: i for i in s.exec(select(IssueRow).where(IssueRow.state == "open")).all()}
        rows = s.exec(select(RunRow).where(col(RunRow.issue_number).is_not(None), RunRow.kind != "verify")).all()
    return latest_runs(rows, issues)


# ---- the attention list --------------------------------------------------------------------------


#: a PR the merge manager holds for the owner is one problem whichever of these two kinds it is in (#1186): a failed
#: stage that says "review before merging" and the `needs_review` outcome that follows share one cause key
HOLD_KINDS = ("merge_failed", "needs_review")


def attention_cause_key(item: AttentionItem) -> str:
    """The cause key of a plain attention item; the manager item that replaces it in the list has the same one."""
    if item.kind in HOLD_KINDS:
        return cause_key("merge_hold", item.issue_number, item.run_seq, "", [])
    return cause_key(item.kind, item.issue_number, item.run_seq, "", [item.id])


def from_attention(ctx: DetectCtx) -> list[Problem]:
    if ctx.attention is None:
        return []
    out: list[Problem] = []
    for item in ctx.attention():
        if item.kind not in ATTENTION_KINDS:
            continue
        detail: dict[str, Any] = {"attention_id": item.id, "title": item.title}
        if item.kind in HOLD_KINDS and item.issue_number is not None and item.run_seq is not None:
            detail["hold"] = merge_hold.facts_for(ctx.project, ctx.engine, item.issue_number, item.run_seq).to_dict()
        out.append(Problem(
            key=attention_cause_key(item), kind=item.kind,
            ticket=item.issue_number, summary=item.summary, link=item.link, run_seq=item.run_seq, detail=detail,
        ))
    return out


# ---- red CI before the merge line ----------------------------------------------------------------

_CI_NAMES = re.compile(r"^CI failed(?: on tests this PR touches)?: (.*?)\.?$")


def _failing_names(detail: str) -> list[str]:
    m = _CI_NAMES.match(detail.strip())
    names = [n.strip() for n in m.group(1).split(",") if n.strip()] if m else []
    return names or ([hashlib.sha256(detail.encode()).hexdigest()[:8]] if detail else [])


def detect_red_ci(ctx: DetectCtx) -> list[Problem]:
    """A mifal PR whose required checks failed and that has no active run or merge stage ("Checks not passing")."""
    stages = mm.stage_records(ctx.engine)
    out: list[Problem] = []
    for number, run in _latest_runs(ctx.engine).items():
        if run.status in ACTIVE or run.pr_number is None or run.pr_state not in (None, "open"):
            continue
        if (stages.get(number) or {}).get("status") == "running":
            continue
        with Session(ctx.engine) as s:
            rows = s.exec(
                select(MergeOutcomeRow).where(
                    MergeOutcomeRow.ticket == number, MergeOutcomeRow.run_seq == run.seq,
                    MergeOutcomeRow.pr == run.pr_number,
                ).order_by(col(MergeOutcomeRow.at))
            ).all()
        outcome = rows[-1] if rows else None
        if outcome is None or outcome.outcome != "checks":
            continue
        names = _failing_names(outcome.detail)
        out.append(Problem(
            key=cause_key("red_ci", number, run.seq, outcome.head_sha, names), kind="red_ci", ticket=number,
            run_seq=run.seq, link=_link(ctx, f"/runs/{run.ticket}/{run.seq}"),
            summary=f"Checks are failing on PR #{run.pr_number}: {', '.join(names)}",
            detail={"pr": run.pr_number, "head": outcome.head_sha, "failing": names},
        ))
    return out


# ---- stuck step ----------------------------------------------------------------------------------


def detect_stuck_steps(ctx: DetectCtx) -> list[Problem]:
    """A step running `stuck_factor` (3) times longer than its usual duration, and for at least 20 minutes."""
    out: list[Problem] = []
    for record in ctx.index.active():
        if record.status != "running":
            continue
        for st in record.steps:
            started = _when(st.started_at)
            if st.status != "running" or started is None:
                continue
            timed = record.step_time.get(st.node_id)
            if timed is not None and timed.step_id == st.id and (timed.ask is not None or timed.extra_s):
                continue  # #1405: the step's own time check asks the owner; the manager offers no wait or cancel of its own
            usual = ctx.index.usual_step_ms(st.node_id, record)
            if usual is None:
                continue  # no history: there is nothing to compare with
            elapsed = ctx.now - started - timedelta(milliseconds=web_req.held_ms(record, st.id, ctx.now))  # #713: a call held for an answer is not idle
            if elapsed < max(timedelta(milliseconds=ctx.stuck_factor * usual), STUCK_MIN):
                continue
            minutes = int(elapsed.total_seconds() // 60)
            wait = ctx.wait_of(record, st) if ctx.wait_of is not None else None
            if wait is not None and wait.moving and not wait.over_limit:
                continue  # waiting for a baseline or a slot and getting there: not stuck
            extra: dict[str, Any] = {}
            if wait is not None:
                extra["waiting"] = {"kind": wait.kind, "since": wait.since, "sha": wait.sha, "ahead": wait.ahead,
                                    "moving": wait.moving, "over_limit": wait.over_limit}
            out.append(Problem(
                key=cause_key("stuck_step", record.ticket, record.seq, "", [st.id]), kind="stuck_step",
                ticket=_ticket(record.ticket), run_seq=record.seq,
                link=_link(ctx, f"/runs/{record.ticket}/{record.seq}"),
                summary=f"{st.node_name} has run for {minutes} min (usually {facts.usual_minutes(usual)} min)"
                + (f"; {wait.text()}" if wait is not None else ""),
                detail={"step": st.id, "usual_ms": usual, "elapsed_s": int(elapsed.total_seconds()), **extra},
            ))
    return out


def detect_stalled_tests(ctx: DetectCtx) -> list[Problem]:
    """A running Tests step whose counts have not moved for `TEST_STALL` (10 min): a hung test or worker (#836).
    A step waiting for a check slot is not stalled; the stuck-step detector judges it."""
    out: list[Problem] = []
    if ctx.progress_of is None:
        return out
    for record in ctx.index.active():
        if record.status != "running":
            continue
        for st in record.steps:
            if st.status != "running":
                continue
            snap = ctx.progress_of(record, st)
            if not snap or snap.get("state") != "running" or not snap.get("has_counts"):
                continue
            moved = _when(snap.get("last_move_at"))
            if moved is None or ctx.now - moved < TEST_STALL:
                continue
            minutes = int((ctx.now - moved).total_seconds() // 60)
            current = snap.get("current")
            out.append(Problem(
                key=cause_key("stuck_step", record.ticket, record.seq, "", [st.id, "stalled"]), kind="stuck_step",
                ticket=_ticket(record.ticket), run_seq=record.seq,
                link=_link(ctx, f"/runs/{record.ticket}/{record.seq}"),
                summary=f"{st.node_name}: no test finished for {minutes} min" + (f" (current: {current})" if current else "")
                + "; the worker may be hung: stop it or the step",
                detail={"step": st.id, "stalled_s": int((ctx.now - moved).total_seconds()), "current": current,
                        "done": snap.get("done"), "failed": snap.get("failed"), "total": snap.get("total")},
            ))
    return out


# ---- runaway processes ---------------------------------------------------------------------------


def detect_runaway_processes(ctx: DetectCtx) -> list[Problem]:
    """A marked process of a running step, re-parented to pid 1, using a lot of CPU for minutes (`leftovers.Watcher`, #487)."""
    out: list[Problem] = []
    for r in (ctx.runaways() if ctx.runaways is not None else []):
        minutes = max(int(r.elapsed_s // 60), 0)
        command = leftovers_short(r.command)
        out.append(Problem(
            key=cause_key("runaway_process", _ticket(r.ticket), r.seq, "", [str(r.pid), r.step]), kind="runaway_process",
            ticket=_ticket(r.ticket), run_seq=r.seq, link=_link(ctx, f"/runs/{r.ticket}/{r.seq}"),
            summary=f"pid {r.pid}, {command}, CPU {r.cpu:.0f}%, running {minutes} min (left by {r.step})",
            detail={"ticket": r.ticket, "seq": r.seq, "step": r.step, "pid": r.pid, "command": command,
                    "cpu": r.cpu, "elapsed_s": r.elapsed_s},
        ))
    return out


# ---- idle card -----------------------------------------------------------------------------------


def detect_idle_cards(ctx: DetectCtx) -> list[Problem]:
    """Ready for over 2 hours with free slots and no run; or a card waiting for the owner for over 12 hours."""
    out: list[Problem] = []
    with Session(ctx.engine) as s:
        issues = list(s.exec(select(IssueRow).where(IssueRow.state == "open")).all())
        has_run = {n for n in s.exec(select(RunRow.issue_number).where(col(RunRow.issue_number).is_not(None))).all()}
    if ctx.free_slots > 0:
        for i in issues:
            since = _when(i.ready_since)
            if since is None or i.umbrella or i.blocked_open > 0 or i.needs_workflow or i.number in has_run:
                continue
            if ctx.now - since < READY_IDLE:
                continue
            hours = int((ctx.now - since).total_seconds() // 3600)
            out.append(Problem(
                key=cause_key("idle_card", i.number, None, "", [since.isoformat()]), kind="idle_card", ticket=i.number,
                link=_link(ctx), summary=f"#{i.number} has been Ready for {hours} h and nothing started it",
                detail={"reason": "ready", "ready_since": since.isoformat()},
            ))
    for number, run in _latest_runs(ctx.engine).items():
        if run.status != "waiting" or run.wait_reason == "usage_limit":
            continue
        since = _when(run.started_at)
        try:
            record = ctx.index.load(run.ticket, run.seq)
            since = _when(record.waiting_since) or since
            if any(s.status == "waiting" and s.review is not None and s.review.kind == "more_time" for s in record.steps):
                continue  # #1405: only a person gives more time: the Attention item asks, the manager adds nothing
        except (OSError, ValueError):
            pass
        if since is None or ctx.now - since < WAITING_IDLE:
            continue
        hours = int((ctx.now - since).total_seconds() // 3600)
        out.append(Problem(
            key=cause_key("idle_card", number, run.seq, "", [since.isoformat()]), kind="idle_card", ticket=number,
            run_seq=run.seq, link=_link(ctx, f"/runs/{run.ticket}/{run.seq}"),
            summary=f"#{number} has waited for you for {hours} h",
            detail={"reason": "waiting", "since": since.isoformat()},
        ))
    return out


# ---- loops ---------------------------------------------------------------------------------------


def detect_loops(ctx: DetectCtx) -> list[Problem]:
    """The same check failing with the same test ids 3 times in one run, or the same failure reason on 2 consecutive
    runs of a ticket."""
    out: list[Problem] = []
    for number, run in _latest_runs(ctx.engine).items():
        if run.status == "succeeded":
            continue
        link = _link(ctx, f"/runs/{run.ticket}/{run.seq}")
        try:
            record = ctx.index.load(run.ticket, run.seq)
        except (OSError, ValueError):
            record = None
        if record is not None:
            seen: Counter[tuple[str, tuple[str, ...]]] = Counter()
            for st in record.steps:
                if st.node_type != "check" or st.status != "failed" or st.check_kind == "ci":
                    continue  # (a GitHub job counts from the second time: `circles.py`)
                ids = tuple(sorted(st.new_failed_tests)) or ((f"summary:{st.summary}",) if st.summary else ())
                if ids:
                    seen[(st.node_id, ids)] += 1
            for (node_id, ids), n in seen.items():
                if n < LOOP_SAME_CHECK:
                    continue
                out.append(Problem(
                    key=cause_key("loop", number, run.seq, node_id, list(ids)), kind="loop", ticket=number,
                    run_seq=run.seq, link=link,
                    summary=f"The same check keeps failing ({n} times in run {run.seq}): {', '.join(ids)[:200]}",
                    detail={"reason": "same_check", "node": node_id, "ids": list(ids), "times": n},
                ))
        reason = (run.error_reason or "").strip()
        if reason and is_failed_or_interrupted(run.status):
            with Session(ctx.engine) as s:
                prev = s.exec(
                    select(RunRow).where(
                        RunRow.issue_number == number, RunRow.seq < run.seq, RunRow.kind != "verify",
                    ).order_by(col(RunRow.seq).desc()).limit(1)
                ).first()
            if prev is not None and (prev.error_reason or "").strip() == reason and is_failed_or_interrupted(prev.status):
                out.append(Problem(
                    key=cause_key("loop", number, run.seq, "", [reason]), kind="loop", ticket=number, run_seq=run.seq,
                    link=link, summary=f"Runs {prev.seq} and {run.seq} failed for the same reason: {reason[:200]}",
                    detail={"reason": "same_reason", "error": reason, "runs": [prev.seq, run.seq]},
                ))
    return out


#: (name, detector, the problem kinds it reports): a detector that breaks leaves its kinds as they were
DETECTORS: list[tuple[str, Callable[[DetectCtx], list[Problem]], tuple[str, ...]]] = [
    ("attention", from_attention, ATTENTION_KINDS),
    ("red_ci", detect_red_ci, ("red_ci",)),
    ("stuck_step", detect_stuck_steps, ("stuck_step",)),
    ("stalled_tests", detect_stalled_tests, ("stuck_step",)),
    ("idle_card", detect_idle_cards, ("idle_card",)),
    ("loop", detect_loops, ("loop",)),
    ("runaway_process", detect_runaway_processes, ("runaway_process",)),
]
