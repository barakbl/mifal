"""The manager's two tables: problem records and the activity log (docs/manager.md). Later tickets write here too."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any, Iterable

from sqlalchemy import Engine
from sqlmodel import Session, col, delete, select

import logging

from ...db import ManagerEventRow, ManagerProblemRow
from . import ledger

log = logging.getLogger("mifal.manager")

#: states of a problem that still wait for something; `resolved` and `ignored` do not
UNRESOLVED = ("open", "handling", "waiting_owner")
#: the kind of the problem row behind a daily digest in the inbox (`digest.py`); no detector finds it, so nothing resolves it
DIGEST_KIND = "digest"
#: a text-only item too: "the cause of #N did not come back in 14 days" (`causes.watch`)
WATCH_KIND = "cause_watch"
#: the kinds of text-only items: no detector finds them, so nothing resolves them, and they are not waiting for a choice
TEXT_KINDS = (DIGEST_KIND, WATCH_KIND)
#: a PR held for the owner moves between these kinds under one problem key (`detect.HOLD_KINDS`)
HOLD_KINDS = ("merge_failed", "needs_review")
DEFAULT_EVENTS = 100
MAX_EVENTS = 500


def ledger_hook(fn: Any, *args: Any) -> None:
    """A ledger hook; a bug in the ledger never breaks the sweep, the click or the undo."""
    try:
        fn(*args)
    except Exception:  # noqa: BLE001
        log.exception("manager ledger: %s failed", getattr(fn, "__name__", fn))


def stamp(at: datetime) -> str:
    return at.isoformat()


def add_event(
    engine: Engine, kind: str, text: str, *, at: datetime, problem_key: str | None = None, ticket: int | None = None,
    link: str = "", data: dict[str, Any] | None = None,
) -> int:
    """Append to the activity log; returns the event id."""
    with Session(engine) as s:
        row = ManagerEventRow(
            at=stamp(at), kind=kind, problem_key=problem_key, ticket=ticket, text=text, link=link,
            data_json=json.dumps(data or {}, default=str),
        )
        s.add(row)
        s.commit()
        s.refresh(row)
        return int(row.id or 0)


def upsert_problem(engine: Engine, p: Any, at: datetime) -> bool:
    """Record one detected problem (a `detect.Problem`). True when it is new (or came back after it was resolved).
    A problem the owner ignored, or that is being handled, keeps its state; only `last_seen` and the text move."""
    now = stamp(at)
    with Session(engine) as s:
        row = s.get(ManagerProblemRow, p.key)
        fresh = row is None
        came_back = row is not None and row.state == "resolved"
        if row is None:
            row = ManagerProblemRow(key=p.key, kind=p.kind, ticket=p.ticket, first_seen=now)
        row.last_seen, row.summary, row.link = now, p.summary, p.link
        row.detail_json = json.dumps(p.detail, default=str)
        moved_from = row.kind if row is not None and row.kind != p.kind and {row.kind, p.kind} <= set(HOLD_KINDS) else None
        if moved_from is not None:  # the held PR's state changed (#1186): the same problem, decided again
            row.kind, row.last_decision_id = p.kind, None
            if row.state in ("handling", "waiting_owner"):
                row.state = "open"
        if came_back:
            row.state = "open"
        s.add(row)
        s.commit()
    if moved_from is not None and not fresh:
        add_event(
            engine, "detected", f"Moved from {moved_from} to {p.kind}: {p.summary}", at=at, problem_key=p.key,
            ticket=p.ticket, link=p.link, data={"kind": p.kind, "from": moved_from},
        )
    if fresh or came_back:
        add_event(
            engine, "detected", p.summary if fresh else f"Back again: {p.summary}", at=at, problem_key=p.key,
            ticket=p.ticket, link=p.link, data={"kind": p.kind},
        )
        ledger_hook(ledger.on_back, engine, p.kind, p.ticket, at)
        return True
    return False


def resolve_gone(engine: Engine, seen: set[str], at: datetime, skip_kinds: Iterable[str] = ()) -> list[str]:
    """Mark every unresolved problem whose cause is no longer detected as resolved (kinds in `skip_kinds` were not
    checked this pass, so their problems stay). Returns the resolved keys."""
    skip = set(skip_kinds)
    gone: list[tuple[str, int | None, str, str]] = []
    with Session(engine) as s:
        rows = s.exec(select(ManagerProblemRow).where(col(ManagerProblemRow.state).in_(UNRESOLVED))).all()
        for row in rows:
            if row.key in seen or row.kind in skip or row.kind in (*TEXT_KINDS, "inspector", "track_record"):
                continue
            row.state = "resolved"
            s.add(row)
            gone.append((row.key, row.ticket, row.summary, row.link))
        s.commit()
    for key, ticket, summary, link in gone:
        add_event(engine, "resolved", f"Cause gone: {summary}", at=at, problem_key=key, ticket=ticket, link=link)
    if gone:
        ledger_hook(ledger.on_resolved, engine, [g[0] for g in gone], at)
    return [g[0] for g in gone]


#: how long the activity log and the settled problems are kept (#780)
RETENTION_DAYS = 90


def prune(engine: Engine, at: datetime, days: int = RETENTION_DAYS) -> tuple[int, int]:
    """Delete the events older than `days` and the resolved or ignored problems not seen for `days`. Returns
    (events, problems) deleted. Open, handling and waiting problems stay whatever their age."""
    cutoff = stamp(at - timedelta(days=days))
    with Session(engine) as s:
        events = s.exec(delete(ManagerEventRow).where(col(ManagerEventRow.at) < cutoff))
        problems = s.exec(
            delete(ManagerProblemRow).where(
                col(ManagerProblemRow.state).in_(("resolved", "ignored")), col(ManagerProblemRow.last_seen) < cutoff,
                ManagerProblemRow.kind != "track_record",  # a settled offer is the memory that holds it from coming back
            )
        )
        s.commit()
        return int(events.rowcount or 0), int(problems.rowcount or 0)


def list_problems(engine: Engine, state: str | None = None) -> list[ManagerProblemRow]:
    q = select(ManagerProblemRow).order_by(col(ManagerProblemRow.first_seen).desc(), col(ManagerProblemRow.key))
    if state is not None:
        q = q.where(ManagerProblemRow.state == state)
    with Session(engine) as s:
        return list(s.exec(q).all())


def list_events(
    engine: Engine, limit: int = DEFAULT_EVENTS, *, kind: str | None = None, ticket: int | None = None,
    auto: bool | None = None, needs_me: bool = False, before_id: int | None = None,
) -> list[ManagerEventRow]:
    """Newest first. `kind` and `ticket` narrow; `auto` keeps the events the manager did by itself (True) or the
    others (False); `needs_me` keeps the events of problems that wait for the owner; `before_id` pages."""
    limit = max(1, min(MAX_EVENTS, limit))
    q = select(ManagerEventRow).order_by(col(ManagerEventRow.id).desc())
    if kind is not None:
        q = q.where(ManagerEventRow.kind == kind)
    if ticket is not None:
        q = q.where(ManagerEventRow.ticket == ticket)
    if before_id is not None:
        q = q.where(col(ManagerEventRow.id) < before_id)
    with Session(engine) as s:
        if needs_me:
            keys = s.exec(select(ManagerProblemRow.key).where(
                ManagerProblemRow.state == "waiting_owner", col(ManagerProblemRow.kind).not_in(TEXT_KINDS))).all()
            q = q.where(col(ManagerEventRow.problem_key).in_(list(keys)))
        if auto is None:
            return list(s.exec(q.limit(limit)).all())
        out: list[ManagerEventRow] = []
        for row in s.exec(q):  # `auto` lives in the JSON data: filter as the rows stream in
            if (data_of(row).get("auto") is True) == auto:
                out.append(row)
                if len(out) >= limit:
                    break
        return out


def get_problem(engine: Engine, key: str) -> ManagerProblemRow | None:
    with Session(engine) as s:
        return s.get(ManagerProblemRow, key)


def get_event(engine: Engine, event_id: int | None) -> ManagerEventRow | None:
    if event_id is None:
        return None
    with Session(engine) as s:
        return s.get(ManagerEventRow, event_id)


def set_state(engine: Engine, key: str, state: str, *, last_decision_id: int | None = None) -> None:
    """Move a problem to `state` (and point it at its latest decision when given)."""
    with Session(engine) as s:
        row = s.get(ManagerProblemRow, key)
        if row is None:
            return
        row.state = state
        if last_decision_id is not None:
            row.last_decision_id = last_decision_id
        s.add(row)
        s.commit()


def bump_auto(engine: Engine, key: str, *, to: int | None = None) -> int:
    """Count one automatic action on the cause (or set the count to `to`); returns the count."""
    with Session(engine) as s:
        row = s.get(ManagerProblemRow, key)
        if row is None:
            return 0
        row.auto_actions = to if to is not None else row.auto_actions + 1
        s.add(row)
        s.commit()
        return row.auto_actions


def mark_undone(engine: Engine, event_id: int, undo_id: int) -> None:
    """Note on an `action` event that Undo reverted it (`data.undone` = the `undo` event's id)."""
    with Session(engine) as s:
        row = s.get(ManagerEventRow, event_id)
        if row is None:
            return
        data = data_of(row)
        data["undone"] = undo_id
        row.data_json = json.dumps(data, default=str)
        s.add(row)
        s.commit()
        undo = s.get(ManagerEventRow, undo_id)
    when = _undo_time(undo)
    if when is not None:
        ledger_hook(ledger.on_undone, engine, event_id, when)


def _undo_time(undo: ManagerEventRow | None) -> datetime | None:
    try:
        return datetime.fromisoformat(undo.at) if undo is not None and undo.at else None
    except ValueError:
        return None


def events_of(engine: Engine, *, problem_key: str | None = None, ticket: int | None = None,
              kinds: Iterable[str] = (), since_id: int = 0) -> list[ManagerEventRow]:
    """Events of one problem and/or ticket, oldest first; only those with an id above `since_id` when it is given."""
    q = select(ManagerEventRow).order_by(col(ManagerEventRow.id))
    if since_id:
        q = q.where(col(ManagerEventRow.id) > since_id)
    if problem_key is not None:
        q = q.where(ManagerEventRow.problem_key == problem_key)
    if ticket is not None:
        q = q.where(ManagerEventRow.ticket == ticket)
    wanted = list(kinds)
    if wanted:
        q = q.where(col(ManagerEventRow.kind).in_(wanted))
    with Session(engine) as s:
        return list(s.exec(q).all())


def data_of(row: ManagerEventRow | ManagerProblemRow) -> dict[str, Any]:
    raw = row.data_json if isinstance(row, ManagerEventRow) else row.detail_json
    try:
        data = json.loads(raw or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}
