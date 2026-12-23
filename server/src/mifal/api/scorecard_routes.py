"""The run scorecards (#1207, docs/challenger.md "Scorecard rules"). Behind the toggle `mifal-1204-challenger`: off, the
list is empty and a single card is 404."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from .. import features
from ..db import ScorecardRow
from ..runtime import scorecard
from ..runtime.paths import RuntimePaths
from ..schemas import ScorecardList, ScorecardOut, SeenBefore
from .deps import ctx_of, resolve_ctx

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])

TOGGLE = "mifal-1204-challenger"
MAX_LIMIT = 500
MAX_BUILDS = 25  # cards one list request builds (missing or from an older builder); the rest wait for the next one


def _iso(dt: datetime) -> str:
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _out(row: ScorecardRow) -> ScorecardOut:
    return ScorecardOut(
        ticket=row.ticket, seq=row.seq, version=row.version, built_at=_iso(row.built_at),
        scorecard=json.loads(row.data_json),
    )


def _bound(value: str | None, default: datetime, name: str) -> datetime:
    if value is None:
        return default
    parsed = scorecard._parse(value)  # noqa: SLF001 - the one ISO reader of the module
    if parsed is None:
        raise HTTPException(422, f"{name} is not an ISO time: {value!r}")
    return parsed


@router.get("/scorecards")
def list_scorecards(
    request: Request, since: str | None = None, until: str | None = None,
    limit: int = Query(100, ge=1, le=MAX_LIMIT),
) -> ScorecardList:
    """The scorecards of the runs that finished in [since, until] (default: the last 30 days), newest first."""
    ctx = ctx_of(request)
    now = datetime.now(timezone.utc)
    start = _bound(since, now - timedelta(days=scorecard.BACKFILL_DAYS), "since")
    end = _bound(until, now, "until")
    if not features.is_on(TOGGLE, ctx.project.home):
        return ScorecardList(since=_iso(start), until=_iso(end))
    paths = RuntimePaths(ctx.project)
    out: list[ScorecardOut] = []
    builds = 0
    for run in scorecard.finished_runs(ctx.engine, start, end)[:limit]:
        row = scorecard.stored(ctx.engine, run.ticket, run.seq)
        if row is None or row.version != scorecard.VERSION:
            if builds >= MAX_BUILDS:
                continue
            builds += 1
            row = scorecard.ensure(paths, ctx.engine, run.ticket, run.seq)
        if row is not None:
            out.append(_out(row))
    return ScorecardList(since=_iso(start), until=_iso(end), scorecards=out)


def _with_seen(ctx, out: ScorecardOut, ticket: str, seq: int) -> ScorecardOut:
    seen = scorecard.seen_before(ctx.engine, ticket, seq, datetime.now(timezone.utc))
    return out.model_copy(update={"seen_before": SeenBefore.model_validate(seen) if seen else None})


@router.post("/scorecards/{ticket}/{seq}")
def make_scorecard(request: Request, ticket: str, seq: int) -> ScorecardOut:
    """#1312 D23: "Make scorecard · free": build the card of a finished run now (code only: no model, no cost)."""
    ctx = ctx_of(request)
    if not features.is_on(TOGGLE, ctx.project.home):
        raise HTTPException(404, "the Challenger is off")
    row = scorecard.make(RuntimePaths(ctx.project), ctx.engine, ticket, seq)
    if row is None:
        raise HTTPException(404, f"no finished run {ticket}/{seq}")
    return _with_seen(ctx, _out(row), ticket, seq)


@router.get("/scorecards/{ticket}/{seq}")
def get_scorecard(request: Request, ticket: str, seq: int) -> ScorecardOut:
    """The scorecard of one finished run, built now when it is missing or from an older builder."""
    ctx = ctx_of(request)
    if not features.is_on(TOGGLE, ctx.project.home):
        raise HTTPException(404, "the Challenger is off")
    row = scorecard.ensure(RuntimePaths(ctx.project), ctx.engine, ticket, seq)
    if row is None:
        raise HTTPException(404, f"no finished run {ticket}/{seq}")
    return _with_seen(ctx, _out(row), ticket, seq)
