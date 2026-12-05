"""A base commit that is really red (#383): tests that failed twice on it, handled once per commit.

The baseline service (`runtime/baseline.py`) retries the failing ids on the base. Ids that fail again are stored here with
the commit. Every run on that commit then passes its Tests step as `preexisting` for exactly those ids (no Coder, no Repair,
no question), and `report` opens or reuses ONE top-priority ticket "main is red: <tests>" and feeds one `base_red` attention
item. DB-only, apart from the ticket calls of `report`."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, select

from .db import IssueRow
from .schemas import MoveIssueRequest
from .settings import get_setting, set_setting

log = logging.getLogger("mifal.base_red")

KEY = "base_red"
KEEP_SHAS = 5
MARKER = "<!-- mifal:base-red {} -->"


def _load(engine: Engine) -> dict[str, Any]:
    raw = get_setting(engine, KEY, {})
    data: dict[str, Any] = dict(raw) if isinstance(raw, dict) else {}
    if not isinstance(data.get("shas"), dict):
        data["shas"] = {}
    if not isinstance(data.get("tickets"), dict):
        data["tickets"] = {}
    return data


def _save(engine: Engine, data: dict[str, Any]) -> None:
    shas = data["shas"]
    while len(shas) > KEEP_SHAS:  # insertion order: drop the oldest
        del shas[next(iter(shas))]
    set_setting(engine, KEY, data)


def key_of(ids: list[str]) -> str:
    return "|".join(sorted(set(ids)))


def ids_for(engine: Engine, sha: str) -> list[str]:
    """The tests stored as really failing on `sha` (empty: none)."""
    ids = _load(engine)["shas"].get(sha)
    return [str(i) for i in ids] if isinstance(ids, list) else []


def store(engine: Engine, sha: str, ids: list[str]) -> bool:
    """Store the ids that failed twice on `sha`; empty `ids` clears the commit. True when this changed the store."""
    data = _load(engine)
    cur = data["shas"].get(sha)
    if not ids:
        if sha in data["shas"]:
            del data["shas"][sha]
            _save(engine, data)
            return True
        return False
    if cur == sorted(set(ids)):
        return False
    data["shas"][sha] = sorted(set(ids))
    _save(engine, data)
    return True


def current(engine: Engine) -> tuple[str, list[str]] | None:
    """The newest red base commit and its tests, for the attention list and the board manager. None once the ticket for
    those tests is closed: the fix merged (main moved on), so the stored commit is history. The same tests failing again
    on a newer commit store that commit and `report` opens a new ticket."""
    data = _load(engine)
    shas = data["shas"]
    for sha in reversed(list(shas)):
        if shas[sha]:
            ids = [str(i) for i in shas[sha]]
            n = data["tickets"].get(key_of(ids))
            if isinstance(n, int) and n > 0 and _closed(engine, n):
                return None
            return sha, ids
    return None


def _closed(engine: Engine, number: int) -> bool:
    """The board's copy of the ticket says closed (a ticket mifal opened always has a row: `report` puts it on top)."""
    with Session(engine) as s:
        row = s.get(IssueRow, number)
    return row is not None and row.state == "closed"


def ticket_for(engine: Engine, ids: list[str]) -> int | None:
    n = _load(engine)["tickets"].get(key_of(ids))
    return n if isinstance(n, int) and n > 0 else None


def title_of(ids: list[str]) -> str:
    names = [i.split("::", 1)[-1] for i in sorted(set(ids))]
    shown = ", ".join(f"`{n}`" for n in names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
    return f"main is red: {shown}"


def body_of(sha: str, ids: list[str]) -> str:
    lines = [f"These tests failed twice on the base commit `{sha[:7]}` (mifal reruns the failing tests once on the base). "
             "Runs on that commit pass their Tests step for exactly these tests and ask no question.", "", "## Failing tests", ""]
    lines += [f"- `{i}`" for i in sorted(set(ids))[:50]]
    lines += ["", "Find the cause and fix it on main. Do not skip or delete the tests.", "", MARKER.format(key_of(ids)[:64])]
    return "\n".join(lines)


def _top(engine: Engine, number: int) -> None:
    with Session(engine) as s:
        top = min((r.queue_pos for r in s.exec(select(IssueRow)).all() if r.queue_pos is not None), default=1.0)
        row = s.get(IssueRow, number) or IssueRow(number=number)
        row.low_priority = False
        row.queue_pos = top - 1.0
        s.add(row)
        s.commit()


async def report(engine: Engine, hub: Any, runtime: Any, sha: str, ids: list[str]) -> int | None:
    """Once per set of failing tests: open (or reuse) the ticket and put it on top of Ready. Idempotent; never raises."""
    import asyncio

    if not ids or hub is None:
        return None
    key = key_of(ids)
    data = _load(engine)
    if key in data["tickets"]:
        claimed = ticket_for(engine, ids)
        if claimed is None:
            return None  # another call is opening it right now
        try:
            if any(i.number == claimed for i in await asyncio.to_thread(hub.list_open_issues)):
                return claimed
        except Exception as exc:  # noqa: BLE001 - cannot tell: keep the claim, open nothing
            log.warning("could not check the main-is-red ticket: %s", exc)
            return claimed
        # the ticket was closed and the same tests fail again: that is a new red main, open (or reuse) a ticket
    data["tickets"][key] = 0  # a claim: a second run of the same failure finds it and opens nothing
    set_setting(engine, KEY, data)
    try:
        marker = MARKER.format(key[:64])
        existing = next((i for i in await asyncio.to_thread(hub.list_open_issues) if marker in (i.body or "")), None)
        number = existing.number if existing is not None else (
            await asyncio.to_thread(hub.create_issue, title_of(ids), body_of(sha, ids), [])).number
        data = _load(engine)
        data["tickets"][key] = number
        set_setting(engine, KEY, data)
        if existing is None and runtime is not None:
            active = runtime.active_workflows()
            if active:
                await runtime.move_issue(number, MoveIssueRequest(to="ready", workflow=active[0].id))
        await asyncio.to_thread(_top, engine, number)
        return number
    except Exception as exc:  # noqa: BLE001 - the run must not fail because of the ticket
        log.warning("could not open the main-is-red ticket: %s", exc)
        data = _load(engine)
        if data["tickets"].get(key) == 0:
            del data["tickets"][key]
            set_setting(engine, KEY, data)
        return None
