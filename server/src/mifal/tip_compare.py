"""The Inbox reminder of the effort comparison (issue #1309): when the comparison of #1308 has 40 finished runs in each hard
group, the Inbox shows one item "The effort comparison has enough runs: look at the result". The owner can dismiss it;
it never comes back after that (the state is the repo's `tip_compare_reminder` settings row)."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

from . import dashboard_effort
from .db import RunRow
from .hub import RepoContext
from .runtime.paths import RuntimePaths
from .runtime.states import FINISHED
from .tip_verdict import _load, _lock, _save

KEY = "tip_compare_reminder"
ENOUGH = 40  # finished runs in each of the two hard groups


def state(engine: Engine) -> dict:
    return _load(engine, KEY, {})


def dismiss(engine: Engine) -> None:
    with _lock:
        _save(engine, KEY, {**state(engine), "dismissed_at": datetime.now(timezone.utc).isoformat()})


def ready(ctx: RepoContext) -> bool:
    """40 or more finished runs in the hard-on-high group and in the hard-on-medium group (all of the repo's runs)."""
    with Session(ctx.engine) as s:
        rows = list(s.exec(select(RunRow.ticket, RunRow.seq).where(
            col(RunRow.status).in_(FINISHED), RunRow.kind != "explore")))
    paths = RuntimePaths(ctx.project)
    cmp = dashboard_effort.effort_comparison([(paths, t, q) for t, q in rows])
    groups = {g.key: g.runs for g in cmp.groups}
    return groups.get("hard_high", 0) >= ENOUGH and groups.get("hard_medium", 0) >= ENOUGH
