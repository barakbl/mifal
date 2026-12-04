"""The "Fix flaky test" ticket, opened from any source of a flake (#383): CI, a local check, a Repair step or a base run.

`flaky.py` is DB-only and says when a ticket is due (3 flakes in 7 days, from any source); this module opens it."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy import Engine

from . import flaky
from .schemas import MoveIssueRequest

log = logging.getLogger("mifal.flaky")


def _mark_low_priority(engine: Engine, number: int) -> None:
    from sqlmodel import Session

    from .db import IssueRow

    with Session(engine) as s:
        row = s.get(IssueRow, number) or IssueRow(number=number)
        row.low_priority = True
        s.add(row)
        s.commit()


async def open_fix_ticket(engine: Engine, hub: Any, runtime: Any, test_id: str, excerpt: str = "") -> bool:
    """"Fix flaky test <id>" in Ready with low priority. The caller holds the claim (`flaky.claim_fix_ticket`); a failure
    releases it so the next flake tries again."""
    row = await asyncio.to_thread(flaky.get, engine, test_id)
    try:
        if row is None or hub is None:
            await asyncio.to_thread(flaky.release_fix_ticket, engine, test_id)
            return False
        title = flaky.FIX_TITLE.format(test_id)
        body = flaky.fix_ticket_body(row, {test_id: excerpt} if excerpt else None)
        issue = await asyncio.to_thread(hub.create_issue, title, body, [])
        await asyncio.to_thread(flaky.set_fix_ticket, engine, test_id, issue.number)
        await asyncio.to_thread(_mark_low_priority, engine, issue.number)
        active = runtime.active_workflows() if runtime is not None else []
        if active:
            await runtime.move_issue(issue.number, MoveIssueRequest(to="ready", workflow=active[0].id))
        return True
    except Exception as exc:  # noqa: BLE001 - recording the flake must not fail the run or the stage
        log.warning("could not open the fix ticket of %s: %s", test_id, exc)
        await asyncio.to_thread(flaky.release_fix_ticket, engine, test_id)
        return False


async def open_due(engine: Engine, hub: Any, runtime: Any, test_ids: list[str]) -> list[str]:
    """Open the fix ticket of every test of `test_ids` that is due one. Returns the tests a ticket was opened for."""
    opened: list[str] = []
    for tid in dict.fromkeys(test_ids):
        if await asyncio.to_thread(flaky.claim_fix_ticket, engine, tid) and await open_fix_ticket(engine, hub, runtime, tid):
            opened.append(tid)
    return opened
