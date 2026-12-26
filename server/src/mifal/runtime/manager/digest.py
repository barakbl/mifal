"""The activity log's per-day summary and the optional daily digest (docs/manager.md, "Visibility").

`summarize` counts, for each UTC day, what the manager handled alone, what it left for the owner and what its agent
cost. `maybe_send` (setting `runtime.manager.digest`, off by default) turns yesterday's numbers into one inbox item
(a `manager` attention item without options, until dismissed); Telegram pushes it like any other item."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from sqlalchemy import Engine
from sqlmodel import Session

from ...db import ManagerProblemRow
from ...schemas import ManagerDaySummary
from ...settings import get_setting, load_manager, set_setting
from .agent import _utc, day_of
from . import store

if TYPE_CHECKING:
    from ..engine import Runtime

log = logging.getLogger("mifal.manager")

#: the digest goes out at the first sweep after this hour (UTC)
SEND_HOUR_UTC = 8
SENT_KEY = "manager_digest_day"
DEFAULT_DAYS = 14
MAX_DAYS = 90


def _day(at: str) -> str | None:
    try:
        return day_of(_utc(datetime.fromisoformat(at)))
    except ValueError:
        return None


def summarize(engine: Engine, now: datetime, days: int = DEFAULT_DAYS) -> list[ManagerDaySummary]:
    """Newest day first; days without any activity are left out, today is always there."""
    days = max(1, min(MAX_DAYS, days))
    first = day_of(now - timedelta(days=days - 1))
    by_day: dict[str, ManagerDaySummary] = {}

    def of(day: str) -> ManagerDaySummary:
        return by_day.setdefault(day, ManagerDaySummary(day=day))

    for e in store.events_of(engine, kinds=["action", "decision"]):
        day = _day(e.at)
        if day is None or day < first:
            continue
        data = store.data_of(e)
        if e.kind == "decision":
            of(day).cost_usd += float(data.get("cost_usd") or 0.0)
        elif data.get("auto") is True and not data.get("undone"):
            of(day).handled_alone += 1
    for row in store.list_problems(engine, "waiting_owner"):
        if row.kind in store.TEXT_KINDS:
            continue
        event = store.get_event(engine, row.last_decision_id)
        day = _day(event.at if event is not None else row.first_seen)
        if day is not None and day >= first:
            of(day).waiting += 1
    of(day_of(now))
    for item in by_day.values():
        item.cost_usd = round(item.cost_usd, 4)
    return [by_day[d] for d in sorted(by_day, reverse=True)]


def build(engine: Engine, day: str, now: datetime, challenger_line: str = "") -> str:
    """The digest of `day`: what was handled, what waits now and the cost, then the Challenger's line (the same line as
    the daily's recap; "" when it has nothing to say or its toggle is off). Empty when there is nothing to say."""
    mine = next((d for d in summarize(engine, now, MAX_DAYS) if d.day == day), ManagerDaySummary(day=day))
    waiting = len([r for r in store.list_problems(engine, "waiting_owner") if r.kind not in store.TEXT_KINDS])
    parts = []
    if mine.handled_alone or waiting or mine.cost_usd:
        parts.append(f"Manager, {day}: handled alone {mine.handled_alone} · waiting for you {waiting} · cost ${mine.cost_usd:.2f}")
    if challenger_line:
        parts.append(challenger_line)
    return " · ".join(parts)  # one line: the inbox item and Telegram show a single summary


def maybe_send(rt: Runtime) -> bool:
    """Once per UTC day, after `SEND_HOUR_UTC`, when `manager.digest` is on: the digest of yesterday. True when sent."""
    settings = load_manager(rt.project)
    if not settings.enabled or not settings.digest:
        return False
    now = rt.manager_clock()
    today = day_of(now)
    if _utc(now).astimezone(timezone.utc).hour < SEND_HOUR_UTC or get_setting(rt.engine, SENT_KEY) == today:
        return False
    set_setting(rt.engine, SENT_KEY, today)  # once a day, whether or not there is something to say
    yesterday = _utc(now).astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
    from ..daily_facts import challenger_line  # the toggle `mifal-1204-challenger` off: an empty line

    line = challenger_line(rt, yesterday.isoformat(), _utc(now).isoformat()).line()
    text = build(rt.engine, day_of(now - timedelta(days=1)), now, line)
    if not text:
        return False
    key = f"digest:{today}"
    event_id = store.add_event(rt.engine, "digest", text, at=now, problem_key=key, data={"day": today})
    with Session(rt.engine) as s:
        s.merge(ManagerProblemRow(
            key=key, kind=store.DIGEST_KIND, first_seen=store.stamp(now), last_seen=store.stamp(now),
            state="waiting_owner", last_decision_id=event_id, summary=text,
        ))
        s.commit()
    rt.bus.attention()
    return True

