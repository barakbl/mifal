"""The tickets the contract says are missing (docs/autonomous-umbrella.md, #1529).

When the contract ticket is in the shared branch and locked, mifal opens the rows of `new_tickets:` by code: at most 20, in the
order of their blockers, each linked to the umbrella and to what blocks it, and put on the umbrella's board. Tickets that were
given are never changed.

Safe after a crash: every row is looked up first (the number saved in `opened`, else the hidden marker in an issue mifal's own
account wrote), and the number is saved the moment the issue exists. The links and the placing look at GitHub's real state
and add only what is missing."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlmodel import Session

from ..db import IssueRow
from ..schemas import MoveIssueRequest
from ..schemas.umbrella_contract import NewTicket
from . import integration, origin, umbrella_contract
from .ports import GitHubError

log = logging.getLogger("mifal.runtime")


def ticket_marker(umbrella: int, key: str) -> str:
    return f"<!-- mifal:autonomous ticket {umbrella} {key} -->"


def _body(umbrella: int, nt: NewTicket) -> str:
    promises = f"\n\nPromises of the contract: {', '.join(nt.promises)}" if nt.promises else ""
    return (
        f"{ticket_marker(umbrella, nt.key)}\n{nt.text}{promises}\n\n"
        f"Part of the autonomous umbrella #{umbrella}. Its contract is `{umbrella_contract.contract_path(umbrella)}`; do not change it.\n"
    )


def order(tickets: list[NewTicket]) -> list[NewTicket]:
    """The rows with what they wait for first. `parse` refused cycles and unknown keys."""
    done: list[NewTicket] = []
    left = list(tickets)
    while left:
        have = {t.key for t in done}
        ready = [t for t in left if all(not isinstance(b, str) or b in have for b in t.blocked_by)]
        if not ready:  # cannot happen after `parse`; never loop forever
            ready = left[:1]
        done += ready
        left = [t for t in left if t not in ready]
    return done


def _workflow(rt: Any, umbrella: int) -> str | None:
    with Session(rt.engine) as s:
        row = s.get(IssueRow, umbrella)
    return (row.workflow_id if row is not None else None) or integration._workflow_of(rt, umbrella)  # noqa: SLF001


def _tracking(rt: Any, umbrella: int) -> bool:
    with Session(rt.engine) as s:
        row = s.get(IssueRow, umbrella)
    return bool(row is not None and row.tracking)


def _blocked(rt: Any, umbrella: int, errors: list[str]) -> None:
    """The contract cannot be used to open tickets: tell the log once and the owner (an Inbox item) until it is fixed."""
    from .. import autonomous  # late: it imports the runtime

    text = "The missing tickets could not be opened: " + "; ".join(errors)[:600]
    prior = umbrella_contract.read(rt.engine, umbrella).get("blocked")
    if prior == text:
        return
    try:
        autonomous.log_event(rt, umbrella, "contract", text)
    except LookupError:
        return
    umbrella_contract.update(rt.engine, umbrella, lambda d: d.__setitem__("blocked", text))


def _create(rt: Any, gh: Any, umbrella: int, nt: NewTicket, labels: list[str], viewer: str | None) -> int:
    """The number of the issue of this row: the one found by its marker, else a new one."""
    from .. import autonomous, triage as triage_mod
    from .sync import seed_issue

    marker = ticket_marker(umbrella, nt.key)
    found = autonomous._find_marker(gh, marker, viewer)  # noqa: SLF001
    if found is not None:
        return found
    issue = gh.create_issue(nt.title, _body(umbrella, nt), labels)
    seed_issue(rt.engine, issue)
    triage_mod.mark_mifal_created(rt.engine, issue.number)
    return int(issue.number)


async def open_missing(rt: Any, umbrella: int) -> bool:
    """Open the missing tickets of the contract (once the contract is locked). True when all of them exist and are linked
    (`opened_done`); False when something is left for the next pass, or the contract cannot be used (then `blocked` says why)."""
    from .. import autonomous, ticket_ok  # late: they import the runtime

    gh = rt.ports.github
    data = umbrella_contract.read(rt.engine, umbrella)
    if gh is None or data.get("opened_done"):
        return bool(data.get("opened_done"))
    contract = umbrella_contract.contract_of(data)
    if contract is None:
        return False
    try:
        subs = await asyncio.to_thread(gh.list_sub_issues, umbrella)
    except GitHubError as exc:
        log.info("umbrella %s: could not read the sub-issues: %s", umbrella, exc)
        return False
    # numbers saved in `opened` count as tickets even when their sub-issue link is still missing (a crash between the two)
    saved = [n for n in (data.get("opened") or {}).values() if isinstance(n, int)]
    errors = umbrella_contract.check_rules(contract, [s.number for s in subs] + saved)
    if errors:
        _blocked(rt, umbrella, errors)
        return False
    workflow = _workflow(rt, umbrella)
    if workflow is None and contract.new_tickets:
        _blocked(rt, umbrella, ["the umbrella is on no board yet"])
        return False
    meta = next((m for m in rt.active_workflows() if m.id == workflow), None)
    labels = list(meta.filter_labels) if meta is not None else []
    viewer = await asyncio.to_thread(ticket_ok.cached_viewer, rt)
    have_subs = {s.number for s in subs}
    opened: dict[str, int] = dict(data.get("opened") or {})
    for nt in order(contract.new_tickets):
        number = opened.get(nt.key)
        if not isinstance(number, int):
            try:
                number = await asyncio.to_thread(_create, rt, gh, umbrella, nt, labels, viewer)
            except GitHubError as exc:
                log.info("umbrella %s: could not open %s: %s", umbrella, nt.key, exc)
                return False
            opened[nt.key] = number
            umbrella_contract.update(rt.engine, umbrella, lambda d, k=nt.key, n=number: d.setdefault("opened", {}).__setitem__(k, n))
            try:
                autonomous.log_event(rt, umbrella, "decided", f"Opened #{number} for the contract: {nt.title}", ticket=number)
            except LookupError:
                pass
        try:
            await _link(rt, gh, umbrella, nt, number, opened, have_subs)
            await _place(rt, umbrella, number, workflow)
        except GitHubError as exc:
            log.info("umbrella %s: could not link #%s: %s", umbrella, number, exc)
            return False
        except Exception:  # noqa: BLE001 - placing a ticket is tried again at the next pass
            log.warning("umbrella %s: could not put #%s on the board", umbrella, number, exc_info=True)
            return False
    umbrella_contract.update(rt.engine, umbrella, lambda d: (d.__setitem__("opened_done", True), d.pop("blocked", None)))
    rt.bus.board()
    return True


async def _link(rt: Any, gh: Any, umbrella: int, nt: NewTicket, number: int, opened: dict[str, int], have_subs: set[int]) -> None:
    """The sub-issue link and the blocked-by links, each only when GitHub does not have it; then the cached rows, so that Ready
    sees them at once."""
    from .. import autonomous  # late: it imports the runtime

    async with rt.issue_guard(umbrella):
        if number not in have_subs:
            await asyncio.to_thread(gh.add_sub_issue, umbrella, number)
            have_subs.add(number)
        await asyncio.to_thread(autonomous._write_cache, rt, gh, umbrella, umbrella=True)  # noqa: SLF001
    async with rt.issue_guard(number):
        blockers = [opened[b] if isinstance(b, str) else b for b in nt.blocked_by]
        have = {b.number for b in await asyncio.to_thread(gh.list_blocked_by, number)}
        for other in blockers:
            if other not in have:
                await asyncio.to_thread(gh.add_blocked_by, number, other)
        await asyncio.to_thread(integration.add_tickets, rt.engine, umbrella, [number])  # #1563: before Ready sees it
        await asyncio.to_thread(autonomous._write_cache, rt, gh, number, parent=umbrella, blockers=True)  # noqa: SLF001


async def _place(rt: Any, umbrella: int, number: int, workflow: str | None) -> None:
    """The new ticket goes to Ready of the umbrella's board (the scheduler holds it for its blockers); when the umbrella is
    held (not Tracking) it goes to the Backlog of that board instead. A ticket that has a run or a claim already is left."""
    if workflow is None:
        return
    with Session(rt.engine) as s:
        row = s.get(IssueRow, number)
    if row is not None and row.workflow_id is not None and rt.index.latest_for_issue(number) is not None:
        return
    if not _tracking(rt, umbrella):
        await rt.claim_issue(number, workflow)
        return
    if rt.index.latest_for_issue(number) is not None:
        return
    with origin.acting("owner", "owner"):
        await rt.move_issue(number, MoveIssueRequest(to="ready", workflow=workflow))


async def open_plain(rt: Any, umbrella: int, marker: str, title: str, body: str) -> int:
    """One ticket the gate opens (#1532) with a title and a body of its own: found by its hidden `marker` first, else created;
    linked to the umbrella and put on its board. Safe to repeat. Raises `GitHubError` when GitHub refuses."""
    from .. import ticket_ok  # late: it imports the runtime

    gh = rt.ports.github
    assert gh is not None
    workflow = _workflow(rt, umbrella)
    meta = next((m for m in rt.active_workflows() if m.id == workflow), None)
    labels = list(meta.filter_labels) if meta is not None else []
    viewer = await asyncio.to_thread(ticket_ok.cached_viewer, rt)
    number = await asyncio.to_thread(_create_plain, rt, gh, marker, title, f"{marker}\n{body}", labels, viewer)
    subs = await asyncio.to_thread(gh.list_sub_issues, umbrella)
    nt = NewTicket(key=marker, title=title, text=body)
    await _link(rt, gh, umbrella, nt, number, {}, {s.number for s in subs})
    await _place(rt, umbrella, number, workflow)
    return number


def _create_plain(rt: Any, gh: Any, marker: str, title: str, body: str, labels: list[str], viewer: str | None) -> int:
    from .. import autonomous, triage as triage_mod
    from .sync import seed_issue

    found = autonomous._find_marker(gh, marker, viewer)  # noqa: SLF001
    if found is not None:
        return found
    issue = gh.create_issue(title, body, labels)
    seed_issue(rt.engine, issue)
    triage_mod.mark_mifal_created(rt.engine, issue.number)
    return int(issue.number)
