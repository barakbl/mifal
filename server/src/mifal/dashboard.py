"""GET /api/dashboard: one cross-repo aggregate of runs (docs/dashboard.md).

Everything but the step segments and the merge stages comes from the `runs` index; `run.json` is opened only for the
runs of the lanes that are returned. The merge stages (`merge/stages/<n>.json`, docs/merge-stage.md) are read for the
tickets that have a run in the window: they are drawn after the runs of their lane and their Coder cost is added to the
totals. A stage is not a run, so it never counts in the success numbers.

Skill turns (`skill_usage` rows of the global DB, docs/skills.md) are spend too, behind the `mifal-141-skill-updates` toggle
(toggle mifal-141-skill-updates): they add to the cost and tokens, the daily series and the repo breakdown, and get
their own `skills` entry in the role and board breakdowns. They are not runs, so they never count in the
finished/success numbers or the lanes."""

from __future__ import annotations

import json
import logging
import statistics
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import or_
from sqlmodel import Session, col, func, select

from .dashboard_tips import model_tip_groups
from .dashboard_effort import effort_comparison
from .dashboard_model import model_comparison
from .dashboard_planner import planner_comparison
from .runtime.states import LISTED_ACTIVE, is_finished
from . import features
from . import home as home_mod
from . import merge_manager
from .db import FindingRow, IssueRow, RunRow, SkillUsageRow
from .runtime.finding_outcomes import ACCEPTED_OUTCOMES
from .runtime.paths import RuntimePaths
from .settings import get_setting
from .runtime.runindex import is_review_run
from .schemas import (
    DashAttention,
    DashBreakdownRow,
    DashBreakdowns,
    DashboardResponse,
    DashDay,
    DashFailureReason,
    DashKpis,
    DashKpiWindow,
    DashLane,
    DashLive,
    DashPr,
    DashReviewer,
    DashRun,
    DashStep,
    DashWorkflow,
    MergeStageRecord,
    TokenUsage,
)
from .util import iso

if TYPE_CHECKING:
    from .hub import Hub, RepoContext

log = logging.getLogger("mifal.dashboard")

DEFAULT_WINDOW = timedelta(days=7)
MAX_WINDOW = timedelta(days=400)
DEFAULT_LANE_LIMIT = 200
MAX_LANE_LIMIT = 1000
ATTENTION_LIMIT = 20
_STEP_READERS = 8


class DashboardError(ValueError):
    """Bad query parameters (the route turns it into a 422)."""


@dataclass
class DashQuery:
    from_: datetime
    to: datetime
    tz: tzinfo
    tz_name: str
    repos: list[str] = field(default_factory=list)
    workflows: list[str] = field(default_factory=list)
    status: str | None = None
    kind: str | None = None
    q: str | None = None
    reason: str | None = None
    limit: int = DEFAULT_LANE_LIMIT


def parse_time(value: str, name: str) -> datetime:
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise DashboardError(f"`{name}` is not an ISO time: {value!r}") from exc
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def make_query(
    from_: str | None, to: str | None, tz: str | None, repos: list[str], workflows: list[str],
    status: str | None, kind: str | None, q: str | None, limit: int | None,
    reason: str | None = None,
) -> DashQuery:
    now = datetime.now(timezone.utc)
    end = parse_time(to, "to") if to else now
    start = parse_time(from_, "from") if from_ else end - DEFAULT_WINDOW
    if start >= end:
        raise DashboardError("`from` must be before `to`")
    if end - start > MAX_WINDOW:
        raise DashboardError("the window is longer than 400 days")
    name = tz or "UTC"
    try:
        zone: tzinfo = ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise DashboardError(f"`tz` is not a time zone: {name!r}") from exc
    lanes = DEFAULT_LANE_LIMIT if limit is None else max(1, min(limit, MAX_LANE_LIMIT))
    return DashQuery(
        from_=start, to=end, tz=zone, tz_name=name, repos=repos, workflows=workflows,
        status=status or None, kind=kind or None, q=(q or "").strip() or None,
        reason=(reason or "").strip()[:200] or None, limit=lanes,
    )


def _dt(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _start_of(r: RunRow) -> datetime | None:
    return _dt(r.started_at) or _dt(r.created_at)


def _activity(r: RunRow) -> datetime | None:
    """When the run counts for the windowed totals: its finish, or its start while it is unfinished."""
    return _dt(r.finished_at) or _start_of(r)


def _stage_start(st: MergeStageRecord) -> datetime | None:
    return _dt(st.started_at)


def _stage_activity(st: MergeStageRecord) -> datetime | None:
    """When a stage counts for the windowed totals: its finish, or its start while it runs (like a run)."""
    return _dt(st.finished_at) or _stage_start(st)


def _skill_rows(hub: Hub, q: DashQuery, lo: datetime) -> list[tuple[SkillUsageRow, datetime]]:
    """Skill turns in [lo, q.to] (with their UTC time) that match the repo filter. A workflow filter drops them all:
    a skill turn belongs to no workflow. Empty while the `mifal-141-skill-updates` toggle is off."""
    if q.workflows or not features.is_on("mifal-141-skill-updates", hub.home):
        return []
    stmt = select(SkillUsageRow).where(SkillUsageRow.created_at >= lo, SkillUsageRow.created_at <= q.to)
    if q.repos:
        stmt = stmt.where(col(SkillUsageRow.repo).in_(q.repos))
    with Session(home_mod.home_engine(hub.home)) as s:
        rows = list(s.exec(stmt).all())
    return [(r, r.created_at if r.created_at.tzinfo else r.created_at.replace(tzinfo=timezone.utc)) for r in rows]


@dataclass
class _Spend:
    """Spend that is not a run (the same fields a `SkillUsageRow` has, so the KPI loop treats both alike)."""

    cost_usd: float
    tokens_in: int = 0
    tokens_out: int = 0
    cache_read: int = 0
    cache_write: int = 0


def _backfill_rows(contexts: list[RepoContext], q: DashQuery, lo: datetime) -> list[tuple[_Spend, datetime]]:
    """The one-time follow-up ranking batches (`follow_up_backfill` repo setting) in [lo, q.to]. Like a skill turn
    they belong to no workflow, so a workflow filter drops them."""
    if q.workflows:
        return []
    out: list[tuple[_Spend, datetime]] = []
    for ctx in contexts:
        try:
            state = get_setting(ctx.engine, "follow_up_backfill", None)
        except Exception:  # noqa: BLE001 - a repo without a readable DB must not break the dashboard
            log.warning("dashboard: unreadable backfill spend of %s", ctx.id, exc_info=True)
            continue
        for run in state.get("runs", []) if isinstance(state, dict) else []:
            at = _dt(run.get("at")) if isinstance(run, dict) else None
            if at is None or not (lo <= at <= q.to):
                continue
            t = run.get("tokens") or {}
            out.append((_Spend(
                float(run.get("cost_usd") or 0), int(t.get("input") or 0), int(t.get("output") or 0),
                int(t.get("cache_read") or 0), int(t.get("cache_write") or 0),
            ), at))
    return out


def _stage_cost_in(stages: list[MergeStageRecord], lo: datetime, hi: datetime) -> list[MergeStageRecord]:
    return [st for st in stages if (a := _stage_activity(st)) is not None and lo <= a <= hi]


@dataclass
class _Row:
    repo: RepoContext
    run: RunRow
    start: datetime | None
    end: datetime | None  # None = not finished
    activity: datetime | None


def _filters(q: DashQuery) -> list[Any]:
    out: list[Any] = []
    if q.workflows:
        out.append(col(RunRow.workflow_id).in_(q.workflows))
    if q.status:
        out.append(RunRow.status == q.status)
    if q.kind:
        out.append(RunRow.kind == q.kind)
    if q.reason:
        out.append(RunRow.status == "failed")
        if q.reason == "unknown":  # the breakdown buckets failed runs without a reason under "unknown"
            out.append(or_(col(RunRow.error_reason).is_(None), RunRow.error_reason == ""))
        else:
            out.append(RunRow.error_reason == q.reason)
    if q.q:
        needle = q.q.lstrip("#")
        titles = select(IssueRow.number).where(col(IssueRow.title).contains(q.q, autoescape=True))
        cond = col(RunRow.issue_number).in_(titles)
        if needle.isdigit():
            cond = or_(cond, RunRow.issue_number == int(needle))
        out.append(cond)
    return out


def _overlapping(ctx: RepoContext, q: DashQuery, lo: datetime) -> list[_Row]:
    """Runs alive at some point in [lo, q.to]: started by `to`, not finished before `lo` (a run that started earlier
    and still runs is included). The string compare is safe: every timestamp is UTC isoformat."""
    lo_s, hi_s = iso(lo), iso(q.to)
    started = func.coalesce(RunRow.started_at, RunRow.created_at)
    stmt = select(RunRow).where(
        started <= hi_s, or_(col(RunRow.finished_at).is_(None), col(RunRow.finished_at) >= lo_s), *_filters(q)
    )
    with Session(ctx.engine) as s:
        rows = list(s.exec(stmt).all())
    return [_Row(ctx, r, _start_of(r), _dt(r.finished_at), _activity(r)) for r in rows]


def _pr_rows(ctx: RepoContext, q: DashQuery, lo: datetime) -> list[RunRow]:
    """Runs whose PR reached a terminal state (merged at / run finished) in [lo, q.to]."""
    lo_s, hi_s = iso(lo), iso(q.to)
    when = func.coalesce(RunRow.pr_merged_at, RunRow.finished_at, RunRow.created_at)
    stmt = select(RunRow).where(
        col(RunRow.pr_state).in_(("merged", "closed")), RunRow.pr_number.is_not(None), when >= lo_s, when <= hi_s,
        *_filters(q),
    )
    with Session(ctx.engine) as s:
        return list(s.exec(stmt).all())


def _first_starts(ctx: RepoContext, numbers: set[int]) -> dict[int, datetime]:
    """Per issue, the start of its first run (the lead time begins there)."""
    if not numbers:
        return {}
    stmt = (
        select(RunRow.issue_number, func.min(func.coalesce(RunRow.started_at, RunRow.created_at)))
        .where(col(RunRow.issue_number).in_(numbers)).group_by(RunRow.issue_number)
    )
    with Session(ctx.engine) as s:
        rows = s.exec(stmt).all()
    return {n: d for n, ts in rows if n is not None and (d := _dt(ts)) is not None}


def _live(ctx: RepoContext, q: DashQuery) -> DashLive:
    has_start = col(RunRow.started_at).is_not(None)
    stmt = select(RunRow.status, has_start, func.count()).where(
        col(RunRow.status).in_(LISTED_ACTIVE)
    ).group_by(RunRow.status, has_start)
    if q.workflows:
        stmt = stmt.where(col(RunRow.workflow_id).in_(q.workflows))
    live = DashLive()
    with Session(ctx.engine) as s:
        for status, started, n in s.exec(stmt).all():
            if status == "running":
                live.running += n
            elif is_review_run(status, started):
                live.waiting += n
            else:
                live.queued += n
    return live


def _kpi_window(
    lo: datetime, hi: datetime, rows: list[_Row], pr_rows: list[tuple[RepoContext, RunRow]],
    first_starts: dict[tuple[str, int], datetime], stages: list[MergeStageRecord] | None = None,
    skills: list[tuple[Any, datetime]] | None = None,
) -> DashKpiWindow:
    k = DashKpiWindow(from_=iso(lo), to=iso(hi))
    tokens = TokenUsage()
    for r in rows:
        if r.activity is None or not (lo <= r.activity <= hi):
            continue
        run = r.run
        if is_finished(run.status):
            k.finished += 1
            if run.status == "succeeded":
                k.succeeded += 1
            elif run.status == "failed":
                k.failed += 1
            else:
                k.cancelled += 1
        k.cost_usd += run.cost_usd
        tokens.input += run.tokens_input
        tokens.output += run.tokens_output
        tokens.cache_read += run.tokens_cache_read
        tokens.cache_write += run.tokens_cache_write
        if run.billing == "api":
            k.billing_api += 1
        elif run.billing == "subscription":
            k.billing_subscription += 1
    for st in _stage_cost_in(stages or [], lo, hi):  # the Coder's conflict fix: spend, not a run
        k.cost_usd += st.cost_usd
        tokens.input += st.tokens.input
        tokens.output += st.tokens.output
        tokens.cache_read += st.tokens.cache_read
        tokens.cache_write += st.tokens.cache_write
    for u, at in skills or []:  # skill turns: spend, not runs
        if lo <= at <= hi:
            k.cost_usd += u.cost_usd
            tokens.input += u.tokens_in
            tokens.output += u.tokens_out
            tokens.cache_read += u.cache_read
            tokens.cache_write += u.cache_write
    k.tokens = tokens
    done = k.succeeded + k.failed
    k.success_pct = round(100 * k.succeeded / done, 1) if done else None
    k.cost_usd = round(k.cost_usd, 6)

    # one outcome per distinct PR (a PR can be on several runs of its ticket); a merge wins over a close
    prs: dict[tuple[str, int, int], tuple[str, datetime | None]] = {}
    for ctx, run in pr_rows:
        if run.issue_number is None or run.pr_number is None:
            continue
        when = _dt(run.pr_merged_at) or _dt(run.finished_at) or _dt(run.created_at)
        if when is None or not (lo <= when <= hi):
            continue
        key = (ctx.id, run.issue_number, run.pr_number)
        if run.pr_state == "merged" or key not in prs:
            prs[key] = (run.pr_state or "closed", _dt(run.pr_merged_at))
    leads: list[float] = []
    for (repo, issue, _), (state, merged_at) in prs.items():
        if state == "merged":
            k.prs_merged += 1
            first = first_starts.get((repo, issue))
            if first is not None and merged_at is not None and merged_at >= first:
                leads.append((merged_at - first).total_seconds() * 1000)
        else:
            k.prs_closed += 1
    total = k.prs_merged + k.prs_closed
    k.merge_rate_pct = round(100 * k.prs_merged / total, 1) if total else None
    k.median_lead_time_ms = int(statistics.median(leads)) if leads else None
    return k


def _read_steps(paths: RuntimePaths, ticket: str, seq: int) -> list[DashStep]:
    try:
        data = json.loads(paths.run_json(ticket, seq).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log.warning("dashboard: unreadable run.json for %s/%s", ticket, seq)
        return []
    steps: list[DashStep] = []
    for s in data.get("steps") or []:
        try:
            steps.append(DashStep(
                id=s["id"], role=s.get("role"), node_type=s["node_type"], status=s["status"],
                started_at=s.get("started_at"), finished_at=s.get("finished_at"),
            ))
        except (KeyError, ValueError, TypeError):
            continue
    return steps


def _read_step_costs(paths: RuntimePaths, ticket: str, seq: int) -> list[tuple[str, float, int]]:
    """(role or node type, cost, duration) per step, for the role breakdown."""
    try:
        data = json.loads(paths.run_json(ticket, seq).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [
        (str(s.get("role") or s.get("node_type") or "other"), float(s.get("cost_usd") or 0.0),
         int(s.get("duration_ms") or 0))
        for s in data.get("steps") or []
    ]


def _read_reviewer_steps(paths: RuntimePaths, ticket: str, seq: int) -> list[tuple[str, float, bool, str | None]]:
    """(node name, cost, succeeded, verdict) per reviewer step of a run."""
    try:
        data = json.loads(paths.run_json(ticket, seq).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out: list[tuple[str, float, bool, str | None]] = []
    for s in data.get("steps") or []:
        if isinstance(s, dict) and s.get("role") == "reviewer" and s.get("node_name"):
            out.append((str(s["node_name"]), float(s.get("cost_usd") or 0.0), s.get("status") == "succeeded",
                        s.get("verdict")))
    return out


def _reviewer_rows(runs: list[_Row]) -> list[DashReviewer]:
    """The Reviewers table: per reviewer (node name) over `runs`, which the dashboard filters already applied.
    Sessions, cost and the share of rounds asking for changes come from the runs' steps, the findings and their
    outcomes from the `findings` table. Ratios are None where the divisor is 0."""
    runs = [r for r in runs if r.run.kind != "explore"]
    if not runs:
        return []
    with ThreadPoolExecutor(max_workers=_STEP_READERS) as pool:
        read = list(pool.map(lambda r: _read_reviewer_steps(RuntimePaths(r.repo.project), r.run.ticket, r.run.seq), runs))
    table: dict[str, DashReviewer] = {}

    def row(name: str) -> DashReviewer:
        return table.setdefault(name, DashReviewer(node_name=name))

    for steps in read:
        for name, cost, ok, verdict in steps:
            rv = row(name)
            rv.cost_usd = round(rv.cost_usd + cost, 6)
            if ok:
                rv.sessions += 1
                if verdict in ("approve", "request_changes"):
                    rv.rounds += 1
                    rv.rounds_changes += verdict == "request_changes"
    by_repo: dict[str, tuple[RepoContext, set[tuple[str, int]]]] = {}
    for r in runs:
        by_repo.setdefault(r.repo.id, (r.repo, set()))[1].add((r.run.ticket, r.run.seq))
    for ctx, keys in by_repo.values():
        try:
            with Session(ctx.engine) as s:
                found = s.exec(select(FindingRow).where(col(FindingRow.run_ticket).in_({t for t, _ in keys}))).all()
        except Exception:  # noqa: BLE001 - an old file without the table: no finding data, the rest still shows
            log.warning("could not read the findings of repo %s", ctx.id, exc_info=True)
            continue
        for f in found:
            if (f.run_ticket, f.run_seq) not in keys:
                continue
            rv = row(f.reviewer)
            rv.raised += 1
            if f.severity in ("blocking", "should_fix", "nice_to_have"):
                setattr(rv, f.severity, getattr(rv, f.severity) + 1)
            rv.accepted += f.outcome in ACCEPTED_OUTCOMES
    for rv in table.values():
        rv.resolution_rate = round(rv.accepted / rv.raised, 4) if rv.raised else None
        rv.cost_per_accepted = round(rv.cost_usd / rv.accepted, 6) if rv.accepted else None
        rv.changes_share = round(rv.rounds_changes / rv.rounds, 4) if rv.rounds else None
    return sorted(table.values(), key=lambda v: (-v.cost_usd, v.node_name))


def _read_stages(ctx: RepoContext, ticket: str) -> list[MergeStageRecord]:
    return merge_manager.list_stages(RuntimePaths(ctx.project), ticket)


def _titles(ctx: RepoContext, numbers: set[int]) -> dict[int, tuple[str, str]]:
    if not numbers:
        return {}
    with Session(ctx.engine) as s:
        rows = s.exec(select(IssueRow.number, IssueRow.title, IssueRow.url).where(col(IssueRow.number).in_(numbers))).all()
    return {n: (t, u) for n, t, u in rows}


#: attention kinds that are about a task and show in "Needs you" (docs/attention.md)
_NEEDS_YOU_KINDS = ("question", "environment", "run_failed", "merge_failed", "needs_review", "web_access")


def _attention_rows(hub: Hub, contexts: list[RepoContext]) -> list[DashAttention]:
    """"Needs you": the attention list's task items of these repos, newest first. A failure that a later run replaced
    is not in the list, and the list is "now": the time window does not filter it."""
    items = [i for c in contexts for i in hub.attention(c.id).items if i.kind in _NEEDS_YOU_KINDS]
    items.sort(key=lambda i: (i.since or "", i.id), reverse=True)
    items = items[:ATTENTION_LIMIT]
    by_ctx = {c.id: c for c in contexts}
    status_of: dict[tuple[str, int], str] = {}
    for repo_id in {i.repo for i in items if i.kind == "run_failed"}:
        with Session(by_ctx[repo_id].engine) as s:
            for number, seq, status in s.exec(select(RunRow.issue_number, RunRow.seq, RunRow.status).where(
                col(RunRow.issue_number).in_({i.issue_number for i in items if i.repo == repo_id and i.issue_number}),
            )).all():
                status_of[(repo_id, number, seq)] = status  # type: ignore[index]
    out: list[DashAttention] = []
    for i in items:
        failed = i.kind in ("run_failed", "merge_failed")
        status = status_of.get((i.repo, i.issue_number, i.run_seq), "failed") if i.kind == "run_failed" else (
            "failed" if failed else "waiting"
        )
        out.append(DashAttention(
            repo=i.repo, repo_name=i.repo_name, ticket=str(i.issue_number), seq=i.run_seq or 0,
            issue_number=i.issue_number, title=i.title, status=status,  # type: ignore[arg-type]
            reason=i.summary,
            at=i.since or iso(datetime.now(timezone.utc)), kind=i.kind, link=i.link,
        ))
    return out


def build_dashboard(hub: Hub, q: DashQuery) -> DashboardResponse:
    window = q.to - q.from_
    prev_from = q.from_ - window
    contexts = [c for c in hub.contexts() if not q.repos or c.id in q.repos]
    types = {t.id: t for t in home_mod.list_types(hub.home)}

    rows: list[_Row] = []
    pr_rows: list[tuple[RepoContext, RunRow]] = []
    first_starts: dict[tuple[str, int], datetime] = {}
    live = DashLive()
    workflows: dict[tuple[str, str], DashWorkflow] = {}
    for ctx in contexts:
        rows.extend(_overlapping(ctx, q, prev_from))
        repo_pr_rows = _pr_rows(ctx, q, prev_from)
        pr_rows.extend((ctx, r) for r in repo_pr_rows)
        for n, d in _first_starts(ctx, {r.issue_number for r in repo_pr_rows if r.issue_number is not None}).items():
            first_starts[(ctx.id, n)] = d
        part = _live(ctx, q)
        live.running += part.running
        live.queued += part.queued
        live.waiting += part.waiting
        for meta in ctx.workflows.list():
            t = types.get(meta.type)
            workflows[(ctx.id, meta.id)] = DashWorkflow(id=meta.id, name=meta.name, color=t.color if t else "")

    # merge stages of the tickets that have a run in the (current or previous) window
    stage_keys = sorted({(r.repo.id, r.run.ticket) for r in rows if r.run.kind != "explore" and r.run.ticket.isdigit()})
    ctx_of = {c.id: c for c in contexts}
    with ThreadPoolExecutor(max_workers=_STEP_READERS) as pool:
        read = list(pool.map(lambda k: _read_stages(ctx_of[k[0]], k[1]), stage_keys))
    stages_of: dict[tuple[str, str], list[MergeStageRecord]] = {k: v for k, v in zip(stage_keys, read) if v}
    all_stages = [st for v in stages_of.values() for st in v]

    skill_rows = _skill_rows(hub, q, prev_from)
    spend_rows = [*skill_rows, *_backfill_rows(contexts, q, prev_from)]  # spend that is not a run
    current = [r for r in rows if r.end is None or r.end >= q.from_]
    kpis = DashKpis(
        live=live,
        current=_kpi_window(q.from_, q.to, rows, pr_rows, first_starts, all_stages, spend_rows),
        previous=_kpi_window(prev_from, q.from_, rows, pr_rows, first_starts, all_stages, spend_rows),
    )

    # ---- lanes
    groups: dict[tuple[str, str], list[_Row]] = defaultdict(list)
    for r in current:
        key = "explore" if r.run.kind == "explore" else r.run.ticket
        groups[(r.repo.id, key)].append(r)
    ordered = sorted(
        groups.items(),
        key=lambda kv: (
            any(r.run.status == "running" for r in kv[1]),
            max((r.activity or r.start or q.from_ for r in kv[1])),
        ),
        reverse=True,
    )
    total_lanes = len(ordered)
    shown = ordered[: q.limit]

    titles = {c.id: _titles(c, {r.run.issue_number for (rid, _), rs in shown if rid == c.id for r in rs
                                if r.run.issue_number is not None}) for c in contexts}
    # step segments, only for the runs that are returned
    wanted = [r for _, rs in shown for r in rs]
    with ThreadPoolExecutor(max_workers=_STEP_READERS) as pool:
        steps = list(pool.map(lambda r: _read_steps(RuntimePaths(r.repo.project), r.run.ticket, r.run.seq), wanted))
        step_costs = list(pool.map(lambda r: _read_step_costs(RuntimePaths(r.repo.project), r.run.ticket, r.run.seq),
                                   wanted))
    steps_of = {id(r): s for r, s in zip(wanted, steps)}
    releases = {id(r): _read_release(RuntimePaths(r.repo.project), r.run.ticket, r.run.seq) for r in wanted if r.run.kind == "verify"}

    lanes: list[DashLane] = []
    for (repo_id, key), rs in shown:
        ctx = rs[0].repo
        rs = sorted(rs, key=lambda r: r.run.seq)
        latest = rs[-1].run
        explore = key == "explore"
        number = None if explore else latest.issue_number
        title, url = ("Repo exploration", None) if explore else titles[repo_id].get(number or -1, ("", None))
        if not explore and not title:
            title = f"#{number}" if number is not None else latest.ticket
        lane_stages = [st for st in stages_of.get((repo_id, key), []) if _stage_overlaps(st, q)]
        wf = workflows.get((repo_id, latest.workflow_id or ""), DashWorkflow(id=latest.workflow_id)) \
            if not explore else DashWorkflow()
        lanes.append(DashLane(
            key=f"{repo_id}:{key}", repo=repo_id, repo_name=ctx.name, workflow=wf, explore=explore,
            issue_number=number, title=title, url=url or None,
            running=any(r.run.status == "running" for r in rs) or any(st.status == "running" for st in lane_stages),
            last_activity=iso(max([r.activity or r.start or q.from_ for r in rs]
                                  + [a for st in lane_stages if (a := _stage_activity(st)) is not None])),
            runs=[_dash_run(r.run, steps_of[id(r)], releases.get(id(r))) for r in rs],
            stages=lane_stages,
        ))

    # ---- series: per local day, by the day the run finished (or started while unfinished)
    days: dict[date, DashDay] = {}
    day = q.from_.astimezone(q.tz).date()
    last = q.to.astimezone(q.tz).date()
    while day <= last:
        days[day] = DashDay(date=day.isoformat())
        day += timedelta(days=1)
    for r in rows:
        if r.activity is None or not (q.from_ <= r.activity <= q.to):
            continue
        d = days.get(r.activity.astimezone(q.tz).date())
        if d is None:
            continue
        if is_finished(r.run.status):
            setattr(d, r.run.status, getattr(d, r.run.status) + 1)
        else:
            d.other += 1
        d.cost_usd = round(d.cost_usd + r.run.cost_usd, 6)
    for st in _stage_cost_in(all_stages, q.from_, q.to):
        a = _stage_activity(st)
        d = days.get(a.astimezone(q.tz).date()) if a is not None else None
        if d is not None:
            d.cost_usd = round(d.cost_usd + st.cost_usd, 6)

    skill_now = [(u, at) for u, at in skill_rows if q.from_ <= at <= q.to]
    for u, at in skill_now:
        d = days.get(at.astimezone(q.tz).date())
        if d is not None:
            d.cost_usd = round(d.cost_usd + u.cost_usd, 6)

    # ---- breakdowns
    in_window = [r for r in rows if r.activity is not None and q.from_ <= r.activity <= q.to]
    by_role: dict[str, DashBreakdownRow] = {}
    for costs in step_costs:
        for role, cost, dur in costs:
            row = by_role.setdefault(role, DashBreakdownRow(key=role, label=role))
            row.count += 1
            row.cost_usd = round(row.cost_usd + cost, 6)
            row.duration_ms += dur
    for _, rs in shown:  # merge stages: one `merge` entry (the Coder's conflict fixes and the wait for the checks)
        if rs[0].run.kind == "explore":
            continue
        for st in _stage_cost_in(stages_of.get((rs[0].repo.id, rs[0].run.ticket), []), q.from_, q.to):
            row = by_role.setdefault("merge", DashBreakdownRow(key="merge", label="merge"))
            row.count += 1
            row.cost_usd = round(row.cost_usd + st.cost_usd, 6)
            row.duration_ms += _stage_ms(st)
    by_repo: dict[str, DashBreakdownRow] = {}
    by_board: dict[str, DashBreakdownRow] = {}
    reasons: dict[str, int] = defaultdict(int)
    for r in in_window:
        run = r.run
        for table, key, label in (
            (by_repo, r.repo.id, r.repo.name),
            (by_board, f"{r.repo.id}:{run.workflow_id or 'explore'}",
             f"{r.repo.name} / {workflows.get((r.repo.id, run.workflow_id or ''), DashWorkflow(name='Repo exploration')).name or run.workflow_id}"),
        ):
            row = table.setdefault(key, DashBreakdownRow(key=key, label=label))
            row.count += 1
            row.cost_usd = round(row.cost_usd + run.cost_usd, 6)
            row.duration_ms += run.duration_ms or 0
        if run.status == "failed":
            reasons[run.error_reason or "unknown"] += 1
    latest_row: dict[tuple[str, str], _Row] = {}
    for r in sorted(rows, key=lambda r: r.run.seq):
        latest_row[(r.repo.id, r.run.ticket)] = r
    for key, stage_list in stages_of.items():
        r = latest_row[key]
        for st in _stage_cost_in(stage_list, q.from_, q.to):  # the cost and time, not the count: it is not a run
            for table, tkey, label in (
                (by_repo, r.repo.id, r.repo.name),
                (by_board, f"{r.repo.id}:{r.run.workflow_id or 'explore'}",
                 f"{r.repo.name} / {workflows.get((r.repo.id, r.run.workflow_id or ''), DashWorkflow(name='Repo exploration')).name or r.run.workflow_id}"),
            ):
                row = table.setdefault(tkey, DashBreakdownRow(key=tkey, label=label))
                row.cost_usd = round(row.cost_usd + st.cost_usd, 6)
                row.duration_ms += _stage_ms(st)

    repo_names = {c.id: c.name for c in contexts}
    for u, _ in skill_now:  # skill turns: cost and a turn count under their own `skills` entries, never a run count
        for table, key, label in (
            (by_role, "skills", "skills"), (by_board, "skills", "Skills"),
            (by_repo, u.repo, repo_names.get(u.repo, u.repo or "(no repo)")),
        ):
            row = table.setdefault(key, DashBreakdownRow(key=key, label=label))
            if table is not by_repo:  # a repo's count stays its run count
                row.count += 1
            row.cost_usd = round(row.cost_usd + u.cost_usd, 6)

    attention = _attention_rows(hub, contexts)
    breakdowns = DashBreakdowns(
        by_role=sorted(by_role.values(), key=lambda b: -b.cost_usd),
        by_repo=sorted(by_repo.values(), key=lambda b: -b.cost_usd),
        by_board=sorted(by_board.values(), key=lambda b: -b.cost_usd),
        failure_reasons=[DashFailureReason(reason=k, count=v) for k, v in sorted(reasons.items(), key=lambda kv: (-kv[1], kv[0]))],
        attention=attention,
        reviewers=_reviewer_rows(current),
        effort_comparison=effort_comparison([
            (RuntimePaths(r.repo.project), r.run.ticket, r.run.seq) for r in current if r.run.kind != "explore"
        ]),
        model_comparison=model_comparison([
            (RuntimePaths(r.repo.project), r.run.ticket, r.run.seq) for r in current if r.run.kind != "explore"
        ]),
        planner_comparison=planner_comparison([
            (RuntimePaths(r.repo.project), r.run.ticket, r.run.seq) for r in current if r.run.kind != "explore"
        ]),
        model_tips=model_tip_groups([
            (RuntimePaths(r.repo.project), r.repo.id, r.repo.name, r.run.ticket, r.run.seq, r.run.pr_state == "merged")
            for r in current if r.run.kind != "explore"
        ]),
    )
    return DashboardResponse(
        from_=iso(q.from_), to=iso(q.to), tz=q.tz_name, lanes=lanes, total_lanes=total_lanes,
        truncated=total_lanes > len(shown), kpis=kpis, series=list(days.values()), breakdowns=breakdowns,
    )


def _stage_ms(st: MergeStageRecord) -> int:
    start, end = _stage_start(st), _dt(st.finished_at)
    return int((end - start).total_seconds() * 1000) if start and end and end >= start else 0


def _stage_overlaps(st: MergeStageRecord, q: DashQuery) -> bool:
    start, end = _stage_start(st), _dt(st.finished_at)
    return start is not None and start <= q.to and (end is None or end >= q.from_)


def _read_release(paths: RuntimePaths, ticket: str, seq: int) -> str | None:
    """The release a `verify` run deployed (from its run.json), None before the deploy."""
    try:
        data = json.loads(paths.run_json(ticket, seq).read_text(encoding="utf-8"))
        return str((data.get("verify") or {}).get("release") or "") or None
    except (OSError, ValueError, AttributeError):
        return None


def _dash_run(run: RunRow, steps: list[DashStep], release: str | None = None) -> DashRun:
    pr = None
    if run.pr_number is not None:
        pr = DashPr(number=run.pr_number, url=run.pr_url or "", state=run.pr_state, merged_at=run.pr_merged_at)  # type: ignore[arg-type]
    return DashRun(
        seq=run.seq, kind=run.kind, feedback_kind=run.feedback_kind, status=run.status,  # type: ignore[arg-type]
        created_at=run.created_at, started_at=run.started_at, finished_at=run.finished_at,
        duration_ms=run.duration_ms, waited_ms=run.waited_ms, cost_usd=run.cost_usd,
        tokens=TokenUsage(input=run.tokens_input, output=run.tokens_output, cache_read=run.tokens_cache_read,
                          cache_write=run.tokens_cache_write),
        billing=run.billing, error_reason=run.error_reason, pr=pr, steps=steps, release=release,  # type: ignore[arg-type]
    )
