"""The "Fix flaky test" ticket, opened from any source of a flake (#383): CI, a local check, a Repair step or a base run.

`flaky.py` is DB-only and says when a ticket is due (flakes in 2 runs within 7 days, from any source); this module opens it."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from collections.abc import Callable
from typing import Any

from sqlalchemy import Engine

from . import flaky, flaky_guard
from . import triage as triage_mod
from .schemas import MoveIssueRequest

log = logging.getLogger("mifal.flaky")

_COMMENT_OCCURRENCES = 3


def _mark_low_priority(engine: Engine, number: int) -> None:
    from sqlmodel import Session

    from .db import IssueRow

    with Session(engine) as s:
        row = s.get(IssueRow, number) or IssueRow(number=number)
        row.low_priority = True
        s.add(row)
        s.commit()


def _same_test(issue: Any, test_id: str) -> bool:
    """An open issue that is the fix ticket of `test_id`: it has the marker, or (a ticket from before the marker) the title."""
    return flaky.marker_of(test_id) in (issue.body or "") or issue.title == flaky.FIX_TITLE.format(test_id)


def _release(engine: Engine, test_id: str, now: datetime | None = None, *, claim: bool = True) -> None:
    """Give up the claim of `test_id`: its row and its burst slot (`claim=False`: the row keeps its ticket)."""
    if claim:
        flaky.release_fix_ticket(engine, test_id)
    flaky_guard.ticket_released(engine, now)


async def open_fix_ticket(engine: Engine, hub: Any, runtime: Any, test_id: str, excerpt: str = "",
                          now: datetime | None = None) -> bool:
    """"Fix flaky test <id>" in Ready with low priority. The caller holds the claim (`flaky.claim_fix_ticket`); a failure
    releases it so the next flake tries again."""
    row = await asyncio.to_thread(flaky.get, engine, test_id)
    created = False
    try:
        if row is None or hub is None:
            await asyncio.to_thread(_release, engine, test_id, now)
            return False
        existing = next((i for i in await asyncio.to_thread(hub.list_open_issues) if _same_test(i, test_id)), None)
        if existing is not None:  # the column lost its ticket (#496): reuse the open one, add the flakes as a comment
            await asyncio.to_thread(flaky.set_fix_ticket, engine, test_id, existing.number)
            occ = flaky.occurrence_lines(row)
            shown = f"latest {_COMMENT_OCCURRENCES} of {len(occ)}, " if len(occ) > _COMMENT_OCCURRENCES else ""
            lines = [f"More flakes of `{test_id}` ({shown}{row.count} recorded):", ""] + occ[-_COMMENT_OCCURRENCES:]
            await asyncio.to_thread(_release, engine, test_id, now, claim=False)
            await asyncio.to_thread(hub.create_comment, existing.number, "\n".join(lines))
            return False
        title = flaky.FIX_TITLE.format(test_id)
        body = flaky.fix_ticket_body(row, {test_id: excerpt} if excerpt else None)
        issue = await asyncio.to_thread(hub.create_issue, title, body, [])
        created = True  # from here the ticket exists: its burst slot stays counted
        triage_mod.mark_mifal_created(engine, issue.number)
        await asyncio.to_thread(flaky.set_fix_ticket, engine, test_id, issue.number)
        await asyncio.to_thread(_mark_low_priority, engine, issue.number)
        active = runtime.active_workflows() if runtime is not None else []
        if active:
            await runtime.move_issue(issue.number, MoveIssueRequest(to="ready", workflow=active[0].id))
        return True
    except Exception as exc:  # noqa: BLE001 - recording the flake must not fail the run or the stage
        log.warning("could not open the fix ticket of %s: %s", test_id, exc)
        if not created:
            await asyncio.to_thread(_release, engine, test_id, now)
        return False


def claim_due(engine: Engine, git: Any, test_id: str, now: datetime | None = None,
              on_change: Callable[[], None] | None = None) -> bool:
    """`flaky.claim_fix_ticket` after dropping the flakes recorded on commits older than the merged fix (#496). A test
    that is due while the hour's burst limit is used up is held (not claimed) and raises the environment notice; it
    stays due, so the next flake after the hour opens it."""
    if git is not None:
        flaky.drop_before_fix(engine, test_id, git.is_ancestor)
    row = flaky.get(engine, test_id)
    if row is None or not flaky.fix_ticket_due(row, now):
        return flaky.claim_fix_ticket(engine, test_id, now)
    if not flaky.claim_fix_ticket(engine, test_id, now):
        return False
    if not flaky_guard.claim_burst(engine, now):  # the row is claimed (once per test): now a slot, or give the row back
        flaky.release_fix_ticket(engine, test_id)
        flaky_guard.hold(engine, test_id, now, on_change)
        return False
    return True


async def close_duplicates(engine: Engine, hub: Any, ticket: int, test_ids: list[str], sha: str) -> list[int]:
    """The fix of `ticket` merged: every other open ticket of the same tests is a duplicate, closed with a link. Never raises."""
    closed: list[int] = []
    if hub is None or not test_ids:
        return closed
    try:
        open_issues = await asyncio.to_thread(hub.list_open_issues)
        for tid in dict.fromkeys(test_ids):
            for issue in open_issues:
                if issue.number == ticket or issue.number in closed or not _same_test(issue, tid):
                    continue
                try:
                    note = f"Duplicate of #{ticket}: its fix is merged" + (f" (`{sha[:7]}`)" if sha else "") + "."
                    await asyncio.to_thread(hub.close_issue, issue.number, note, "not_planned")
                    closed.append(issue.number)
                except Exception as exc:  # noqa: BLE001
                    log.warning("could not close the duplicate #%s: %s", issue.number, exc)
    except Exception as exc:  # noqa: BLE001
        log.warning("could not look for duplicate fix tickets of #%s: %s", ticket, exc)
    return closed


async def open_due(engine: Engine, hub: Any, runtime: Any, test_ids: list[str],
                   on_change: Callable[[], None] | None = None) -> list[str]:
    """Open the fix ticket of every test of `test_ids` that is due one. Returns the tests a ticket was opened for."""
    opened: list[str] = []
    for tid in dict.fromkeys(test_ids):
        git = getattr(getattr(runtime, "ports", None), "git", None)
        if await asyncio.to_thread(claim_due, engine, git, tid, None, on_change) and await open_fix_ticket(engine, hub, runtime, tid):
            opened.append(tid)
    return opened
