"""The Inbox reminder of the effort comparison (issue #1309): when the comparison of #1308 has 40 finished runs in each hard
group, the Inbox shows one item "The effort comparison has enough runs: look at the result". The owner can dismiss it;
it never comes back after that (the state is the repo's `tip_compare_reminder` settings row)."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.engine import Engine
from sqlmodel import Session, col, func, select

from . import dashboard_effort
from .db import RunRow
from .hub import RepoContext
from .runtime.paths import RuntimePaths
from .runtime.states import FINISHED
from .tip_verdict import _load, _lock, _save

KEY = "tip_compare_reminder"
_CACHE: dict[str, tuple[int, bool]] = {}  # repo root -> (finished-run count, ready): in memory, so the polled path writes nothing
ENOUGH = 40  # finished runs in each of the two hard groups


def state(engine: Engine) -> dict:
    return _load(engine, KEY, {})


def dismiss(engine: Engine) -> None:
    with _lock:
        _save(engine, KEY, {**state(engine), "dismissed_at": datetime.now(timezone.utc).isoformat()})


def ready(ctx: RepoContext, st: dict | None = None) -> bool:
    """40 or more finished runs in the hard-on-high group and in the hard-on-medium group (all of the repo's runs).

    Cheap on the polled Inbox path: under 2 * ENOUGH finished runs it is "no" without reading a file, and above that the
    answer is cached in the reminder's row, keyed by the finished-run count, so run.json files are read only when it changes."""
    st = state(ctx.engine) if st is None else st
    where = (col(RunRow.status).in_(FINISHED), RunRow.kind != "explore")
    with Session(ctx.engine) as s:
        count = s.exec(select(func.count()).select_from(RunRow).where(*where)).one()
        if count < 2 * ENOUGH:
            return False
        key = str(ctx.project.root)
        cached = _CACHE.get(key)
        if cached and cached[0] == count:
            return cached[1]
        rows = list(s.exec(select(RunRow.ticket, RunRow.seq).where(*where)))
    paths = RuntimePaths(ctx.project)
    cmp = dashboard_effort.effort_comparison([(paths, t, q) for t, q in rows])
    groups = {g.key: g.runs for g in cmp.groups}
    result = groups.get("hard_high", 0) >= ENOUGH and groups.get("hard_medium", 0) >= ENOUGH
    _CACHE[key] = (len(rows), result)
    return result
