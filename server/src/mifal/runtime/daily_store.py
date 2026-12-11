"""Storage of the dailies (docs/daily.md): rows of `dailies` and `daily_entries`. Plain functions over an engine."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, func, select

from ..db import DailyEntryRow, DailyRow
from ..schemas import DailyEntry, DailyItem, DailyParticipant, DailyRecap, DailySummary
from ..util import iso

#: statuses of a daily that is still going on
OPEN = ("starting", "running", "summarizing")
FINAL = ("summary_failed", "done", "interrupted")


#: the recap never reaches back further than this
MAX_WINDOW = timedelta(days=7)


def window_start(engine: Engine, now: datetime) -> tuple[str, bool]:
    """Where the recap begins: the start of the last daily that reached `done` (an interrupted or summary_failed daily
    does not close the window), but never more than 7 days before `now`. The flag is True when that cap applies (no done
    daily within the week)."""
    floor = now - MAX_WINDOW
    with Session(engine) as s:
        last = s.exec(select(DailyRow.started_at).where(DailyRow.status == "done").order_by(col(DailyRow.id).desc())).first()
    try:
        started = datetime.fromisoformat(last) if last else None
    except ValueError:
        started = None
    if started is None or started < floor:
        return iso(floor), True
    return iso(started), False


def last_done(engine: Engine) -> DailyRow | None:
    with Session(engine) as s:
        return s.exec(select(DailyRow).where(DailyRow.status == "done").order_by(col(DailyRow.id).desc())).first()


def create(
    engine: Engine, *, started_at: str, started_by: str, participants: list[DailyParticipant], users: list[dict[str, str]],
    recap: DailyRecap | None = None,
) -> int:
    row = DailyRow(
        started_at=started_at, started_by=started_by, status="starting",
        since=recap.since if recap else None, until=recap.until if recap else None,
        window_capped=recap.capped if recap else False, recap_json=recap.model_dump_json() if recap else None,
        participants_json=json.dumps([p.model_dump(mode="json") for p in participants]),
        users_json=json.dumps(users),
    )
    with Session(engine) as s:
        s.add(row)
        s.commit()
        s.refresh(row)
        assert row.id is not None
        return row.id


def get(engine: Engine, daily_id: int) -> DailyRow | None:
    with Session(engine) as s:
        return s.get(DailyRow, daily_id)


def running(engine: Engine) -> DailyRow | None:
    with Session(engine) as s:
        return s.exec(select(DailyRow).where(col(DailyRow.status).in_(OPEN)).order_by(col(DailyRow.id).desc())).first()


def update(engine: Engine, daily_id: int, **fields: Any) -> DailyRow:
    with Session(engine) as s:
        row = s.get(DailyRow, daily_id)
        assert row is not None
        for key, value in fields.items():
            setattr(row, key, value)
        s.add(row)
        s.commit()
        s.refresh(row)
        return row


def add_cost(engine: Engine, daily_id: int, cost: float) -> None:
    if not cost:
        return
    with Session(engine) as s:
        row = s.get(DailyRow, daily_id)
        if row is not None:
            row.cost_usd = round(row.cost_usd + cost, 6)
            s.add(row)
            s.commit()


def list_page(engine: Engine, limit: int, offset: int) -> tuple[list[DailyRow], int]:
    with Session(engine) as s:
        total = int(s.exec(select(func.count()).select_from(DailyRow)).one())
        rows = s.exec(select(DailyRow).order_by(col(DailyRow.id).desc()).offset(offset).limit(limit)).all()
        return list(rows), total


def add_entry(
    engine: Engine, daily_id: int, *, at: str, kind: str, speaker: str, text: str, agent: str | None = None,
    ticket: int | None = None, in_progress: bool = False, data: dict[str, Any] | None = None,
) -> DailyEntry:
    row = DailyEntryRow(
        daily_id=daily_id, at=at, kind=kind, speaker=speaker, agent=agent, ticket=ticket, in_progress=in_progress,
        text=text, data_json=json.dumps(data or {}),
    )
    with Session(engine) as s:
        s.add(row)
        s.commit()
        s.refresh(row)
        return entry_of(row)


def entries_after(engine: Engine, daily_id: int, after: int = 0) -> list[DailyEntry]:
    with Session(engine) as s:
        q = select(DailyEntryRow).where(DailyEntryRow.daily_id == daily_id, DailyEntryRow.id > after).order_by(col(DailyEntryRow.id))
        return [entry_of(r) for r in s.exec(q).all()]


def entry_of(row: DailyEntryRow) -> DailyEntry:
    return DailyEntry(
        id=row.id or 0, at=row.at, kind=row.kind, speaker=row.speaker, agent=row.agent, ticket=row.ticket,  # type: ignore[arg-type]
        in_progress=row.in_progress, text=row.text, data=json.loads(row.data_json or "{}"),
    )


def participants_of(row: DailyRow) -> list[DailyParticipant]:
    return [DailyParticipant.model_validate(p) for p in json.loads(row.participants_json or "[]")]


def items_of(row: DailyRow) -> list[DailyItem]:
    return [DailyItem.model_validate(i) for i in json.loads(row.items_json or "[]")]


def recap_of(row: DailyRow) -> DailyRecap | None:
    if not row.recap_json:
        return None
    try:
        return DailyRecap.model_validate_json(row.recap_json)
    except ValueError:
        return None


def users_of(row: DailyRow) -> list[dict[str, Any]]:
    return list(json.loads(row.users_json or "[]"))


def duration_s(row: DailyRow) -> int | None:
    if not row.ended_at:
        return None
    try:
        return max(0, int((datetime.fromisoformat(row.ended_at) - datetime.fromisoformat(row.started_at)).total_seconds()))
    except ValueError:
        return None


def summary_of(row: DailyRow) -> DailySummary:
    return DailySummary(
        id=row.id or 0, started_at=row.started_at, ended_at=row.ended_at, duration_s=duration_s(row),
        status=row.status,  # type: ignore[arg-type]
        ended_by=row.ended_by, started_by=row.started_by, participants=len(participants_of(row)), items=len(items_of(row)),
        since=row.since, until=row.until, window_capped=row.window_capped,
    )


def interrupt_open(engine: Engine, at: str) -> int:
    """A daily still open when the server starts died with the last server: `interrupted` (never resumed)."""
    with Session(engine) as s:
        rows = list(s.exec(select(DailyRow).where(col(DailyRow.status).in_(OPEN))).all())
        for row in rows:
            row.status, row.ended_at, row.ended_by = "interrupted", row.ended_at or at, row.ended_by or "interrupted"
            s.add(row)
        s.commit()
        return len(rows)
