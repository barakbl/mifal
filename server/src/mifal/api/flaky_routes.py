"""The flaky-test registry, read-only (docs/flaky-tests.md): the Flaky tests panel of the repo's Logs page."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request

from .. import flaky
from ..db import FlakyTest
from ..schemas import FlakyOccurrence, FlakyTestView
from .deps import ctx_of, resolve_ctx

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])

_ORDER = {"quarantined": 0, "active": 1, "unproven": 2, "dormant": 3, "fixed": 4}


def _iso(dt: datetime | None) -> str | None:
    return None if dt is None else (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")


def view(row: FlakyTest, now: datetime) -> FlakyTestView:
    overdue = (row.state == "quarantined" and row.quarantined_at is not None
               and now - flaky._aware(row.quarantined_at) > flaky.DEADLINE)
    return FlakyTestView(
        test_id=row.test_id, state=row.state,  # type: ignore[arg-type]
        count=row.count, runs=flaky.runs_seen(row, now), load_runs=flaky.load_runs(row, now),
        first_seen=_iso(row.first_seen) or "", last_seen=_iso(row.last_seen) or "",
        quarantined_at=_iso(row.quarantined_at), days_quarantined=flaky.days_quarantined(row, now), overdue=overdue,
        fix_ticket=row.fix_ticket or None, prior_ticket=row.prior_ticket, fixed_at=_iso(row.fixed_at),
        quarantine_passes=row.quarantine_passes, cause=row.cause or "",
        occurrences=[FlakyOccurrence.model_validate(o) for o in reversed(flaky.occurrences(row))],
    )


@router.get("/flaky-tests")
def list_flaky_tests(request: Request) -> list[FlakyTestView]:
    """Quarantined tests first, then active, unproven, dormant, fixed; the latest flake first within each."""
    now = datetime.now(timezone.utc)
    rows = flaky.list_all(ctx_of(request).engine)
    rows.sort(key=lambda r: (_ORDER.get(r.state, 4), -flaky._aware(r.last_seen).timestamp()))
    return [view(r, now) for r in rows]
