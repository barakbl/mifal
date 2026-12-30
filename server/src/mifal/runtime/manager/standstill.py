"""The whole line stands still (docs/manager.md, "What is detected": `no_progress`).

Tickets are running, but nothing has merged for longer than usual for this repo. Time is *active time*: the union of the
agent and check steps of all runs, so a night without runs, or a wait for a person, does not count. The usual gap is the
median active time between merges over 14 days (at least 3 gaps); the limit is `max(2 h, 3 x usual)`. No model."""

from __future__ import annotations

import statistics
from datetime import datetime, timedelta
from typing import Any

from sqlmodel import Session, col, select

from ...db import RunRow
from .. import states
from .circles import WORK_TYPES
from .signals import STANDSTILL, Signal, when

WINDOW = timedelta(days=14)
MIN_GAPS = 3
MIN_LIMIT = timedelta(hours=2)
FACTOR = 3

#: (db url, ticket, seq, finished_at) -> the step intervals of a finished run, as epoch seconds
_CACHE: dict[tuple[str, str, int, str], list[tuple[float, float]]] = {}
_CACHE_MAX = 2000


def _run_intervals(ctx: Any, row: RunRow) -> list[tuple[float, float]]:
    finished = bool(row.finished_at) and states.is_finished(row.status)
    key = (str(ctx.engine.url), row.ticket, row.seq, str(row.finished_at))
    if finished and key in _CACHE:
        return _CACHE[key]
    try:
        record = ctx.index.load(row.ticket, row.seq)
    except (OSError, ValueError):
        return []
    now = ctx.now.timestamp()
    out: list[tuple[float, float]] = []
    for st in record.steps:
        start = when(st.started_at)
        if st.node_type not in WORK_TYPES or start is None or st.status == "skipped":
            continue
        end = when(st.finished_at)
        out.append((start.timestamp(), end.timestamp() if end is not None else now))
    if finished:
        if len(_CACHE) > _CACHE_MAX:
            _CACHE.clear()
        _CACHE[key] = out
    return out


def active_intervals(ctx: Any, since: datetime) -> list[tuple[float, float]]:
    """The union of the agent and check step intervals of every run that ended after `since` (or has not ended)."""
    with Session(ctx.engine) as s:
        rows = list(s.exec(select(RunRow).where(RunRow.kind != "verify", col(RunRow.started_at).is_not(None))).all())
    floor = since.isoformat()
    raw: list[tuple[float, float]] = []
    for row in rows:
        if row.finished_at and str(row.finished_at) < floor:
            continue
        raw.extend(_run_intervals(ctx, row))
    raw.sort()
    merged: list[tuple[float, float]] = []
    for a, b in raw:
        if b <= a:
            continue
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def active_between(intervals: list[tuple[float, float]], a: datetime, b: datetime) -> float:
    """Seconds of work between two moments."""
    lo, hi = a.timestamp(), b.timestamp()
    return sum(max(0.0, min(end, hi) - max(start, lo)) for start, end in intervals)


def merges(ctx: Any, since: datetime) -> list[tuple[datetime, int]]:
    """(merged at, PR number), once per PR, oldest first, for the PRs merged after `since`."""
    with Session(ctx.engine) as s:
        rows = list(s.exec(select(RunRow).where(RunRow.pr_state == "merged", col(RunRow.pr_merged_at).is_not(None))).all())
    by_pr: dict[int, datetime] = {}
    for row in rows:
        at = when(row.pr_merged_at)
        if at is None or row.pr_number is None:
            continue
        if row.pr_number not in by_pr or at < by_pr[row.pr_number]:
            by_pr[row.pr_number] = at
    return sorted(((at, pr) for pr, at in by_pr.items() if at >= since), key=lambda p: p[0])


def usual_gap_s(ctx: Any) -> float | None:
    """The median active seconds between merges over 14 days, or None with fewer than 3 gaps."""
    since = ctx.now - WINDOW
    found = merges(ctx, since)
    if len(found) < MIN_GAPS + 1:
        return None
    ivs = active_intervals(ctx, since)
    gaps = [active_between(ivs, a[0], b[0]) for a, b in zip(found, found[1:])]
    return statistics.median(gaps)


#: the signature never changes: the number of the last merged PR does, with every merge, so a second standstill would never
#: match the first one's fix ("did not come back"). The PR stays in `extra` for the text.
SIG = "standstill:line"


def detect(ctx: Any) -> list[Signal]:
    """One signal when tickets run and nothing merged for the limit; none while the usage limit is in effect."""
    if getattr(ctx, "usage_limited", False):
        return []
    running = sorted(
        {int(r.ticket) for r in ctx.index.active() if r.status == "running" and str(r.ticket).isdigit()}
    )
    if not running:
        return []
    usual = usual_gap_s(ctx)
    if usual is None:
        return []
    found = merges(ctx, ctx.now - WINDOW)
    if not found:
        return []
    last_at, last_pr = found[-1]
    limit = max(MIN_LIMIT.total_seconds(), FACTOR * usual)
    worked = active_between(active_intervals(ctx, last_at), last_at, ctx.now)
    if worked < limit:
        return []
    tickets = ", ".join(f"#{t}" for t in running)
    return [Signal(
        sig=SIG, kind=STANDSTILL, ticket=None, rounds=1, minutes=int(worked // 60),
        first_at=last_at.isoformat(), started_at=last_at.isoformat(),
        evidence=[
            f"Nothing merged since PR #{last_pr} at {last_at.strftime('%d %b %H:%M')} UTC; {worked / 3600:.1f} h of work since "
            f"(usually {usual / 60:.0f} min between merges, limit {limit / 3600:.1f} h).",
            f"Running now: {tickets}.",
        ],
        extra={"tickets": running, "last_pr": last_pr, "usual_s": int(usual)},
    )]
