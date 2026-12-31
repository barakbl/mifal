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
import re
from typing import Any

from sqlmodel import Session

from ..db import IssueRow
from ..schemas import MoveIssueRequest
from ..schemas.umbrella_contract import NewTicket
from . import integration, lane_units, origin, umbrella_contract
from .ports import GitHubError

log = logging.getLogger("mifal.runtime")

LANE_MARK = lane_units.LANE_MARK
MAX_LANE_BODY = 60_000  # GitHub refuses a body over 65,536 characters
_HIDDEN = re.compile(r"<!--\s*mifal:.*?-->", re.S)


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
    _wake(rt)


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
    if workflow is None and (contract.new_tickets or contract.lanes):
        _blocked(rt, umbrella, ["the umbrella is on no board yet"])
        return False
    meta = next((m for m in rt.active_workflows() if m.id == workflow), None)
    labels = list(meta.filter_labels) if meta is not None else []
    viewer = await asyncio.to_thread(ticket_ok.cached_viewer, rt)
    taken = data.get("lanes") if isinstance(data.get("lanes"), dict) else None
    if contract.lanes and taken is None:  # #1582: which given tickets join a lane is decided once, before the first ticket opens
        taken = await _decide_taken(rt, gh, umbrella, contract, viewer)
        if taken is None:
            return False
        data = umbrella_contract.read(rt.engine, umbrella)
        contract = umbrella_contract.contract_of(data) or contract
    lane_keys = {ln.key for ln in contract.lanes}
    have_subs = {s.number for s in subs}
    opened: dict[str, int] = dict(data.get("opened") or {})
    for nt in order(lane_units.lane_units(contract, taken)):
        number = opened.get(nt.key)
        if not isinstance(number, int):
            try:
                if nt.key in lane_keys:
                    nt = nt.model_copy(update={"text": await _lane_text(rt, gh, umbrella, contract, nt.key, taken or {})})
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
            if nt.key in lane_keys and workflow is not None:
                await _hold_steps(rt, [x for x in (taken or {}).get(nt.key, []) if isinstance(x, int)], workflow)
        except GitHubError as exc:
            log.info("umbrella %s: could not link #%s: %s", umbrella, number, exc)
            return False
        except Exception:  # noqa: BLE001 - placing a ticket is tried again at the next pass
            log.warning("umbrella %s: could not put #%s on the board", umbrella, number, exc_info=True)
            return False
    umbrella_contract.update(rt.engine, umbrella, lambda d: (d.__setitem__("opened_done", True), d.pop("blocked", None)))
    _wake(rt)
    rt.bus.board()
    return True


def _wake(rt: Any) -> None:
    """The scheduler looks again (what was held in the gap may start now). A stub runtime has no event."""
    wake = getattr(rt, "_wake", None)
    if wake is not None:
        wake.set()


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


# ------------------------------------------------------------------ lanes (#1582)


def _runs_of(rt: Any, number: int) -> list[Any]:
    """The runs of an ordinary ticket (not review, verify or umbrella runs), newest first."""
    try:
        rows = rt.index.list(str(number))
    except IndexError:
        return []
    return [r for r in rows if r.kind not in ("review", "verify", "umbrella")]


def _why_not_taken(rt: Any, number: int, detail: Any, viewer: str | None) -> str | None:
    """Why a given ticket is not taken into a lane, or None when it is. It goes on by itself when it has a run that started, or is
    closed; and it is left alone when another author wrote it and the owner never said OK to its text."""
    from .. import ticket_ok

    with Session(rt.engine) as s:
        row = s.get(IssueRow, number)
    if (row is not None and row.state == "closed") or detail.state == "closed":
        return "it is closed"
    for run in _runs_of(rt, number):  # every run, not only the latest: an earlier one may have a PR that a newer queued one hides
        if run.started_at or run.pr is not None:
            return "it already has a run. It goes on by itself"
    if ticket_ok.is_other_author(detail.author, viewer) and ticket_ok.get(rt.engine, number) is None:
        return "it was written by someone else and has no OK from you. It goes on by itself"
    return None


async def _decide_taken(rt: Any, gh: Any, umbrella: int, contract: Any, viewer: str | None) -> dict[str, list[str | int]] | None:
    """Which steps of each lane are taken, saved once (`lanes`). None when GitHub cannot say yet (the next pass tries again)."""
    from .. import autonomous

    given = [s for ln in contract.lanes for s in ln.steps if isinstance(s, int)]
    if given and viewer is None:
        return None
    left: dict[int, tuple[str, str]] = {}
    for ln in contract.lanes:
        for s in ln.steps:
            if not isinstance(s, int):
                continue
            try:
                detail = await asyncio.to_thread(gh.get_issue, s)
            except GitHubError as exc:
                log.info("umbrella %s: could not read #%s: %s", umbrella, s, exc)
                return None
            if (why := _why_not_taken(rt, s, detail, viewer)) is not None:
                left[s] = (ln.key, why)
    taken: dict[str, list[str | int]] = {ln.key: [s for s in ln.steps if s not in left] for ln in contract.lanes}
    got = umbrella_contract.update(rt.engine, umbrella, lambda d: d.setdefault("lanes", taken))
    if got is taken:  # first to save: say what was left out, once
        for n, (key, why) in left.items():
            try:
                autonomous.log_event(rt, umbrella, "decided", f"#{n} is not taken into lane {key}: {why}", ticket=n)
            except LookupError:
                pass
    return got


def _clean_text(text: str) -> str:
    """A step's text without mifal's hidden markers: one inside the ticket of a lane would turn it into something else."""
    return _HIDDEN.sub("", text or "").strip()


def _fit(texts: list[str], budget: int) -> list[bool]:
    """Cut the longest texts to a common length so that all fit in `budget` (in place). Returns which were cut."""
    cut = [False] * len(texts)
    if sum(len(t) for t in texts) <= budget:
        return cut
    lo, hi = 0, max(len(t) for t in texts)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if sum(min(len(t), mid) for t in texts) <= budget:
            lo = mid
        else:
            hi = mid - 1
    for i, t in enumerate(texts):
        if len(t) > lo:
            texts[i], cut[i] = t[:lo].rstrip(), True
    return cut


async def _lane_text(rt: Any, gh: Any, umbrella: int, contract: Any, key: str, taken: dict[str, list[str | int]]) -> str:
    """The body of a lane's ticket: the steps in order, each with its title and full text, then the files the lane owns."""
    from .. import ticket_ok

    lane = next(ln for ln in contract.lanes if ln.key == key)
    rows = {r.key: r for r in contract.new_tickets}
    steps = [s for s in (taken.get(key) or []) if s in lane.steps]
    titles: list[str] = []
    texts: list[str] = []
    where: list[str] = []
    for s in steps:
        if isinstance(s, str):
            row = rows[s]
            titles.append(row.title)
            texts.append(_clean_text(row.text))
            where.append(f"the contract file `{umbrella_contract.contract_path(umbrella)}`")
        else:
            detail = ticket_ok.pinned(rt.engine, await asyncio.to_thread(gh.get_issue, s))
            titles.append(f"{detail.title} (#{s})")
            texts.append(_clean_text(detail.body or ""))
            where.append(f"#{s}")
    owns = "\n".join(f"- `{p}`" for p in lane.owns)
    head = (
        f"{LANE_MARK}\nThis ticket is one lane of the autonomous umbrella #{umbrella}: {len(steps)} step{'s' if len(steps) != 1 else ''} "
        "that change the same files, built one after the other in this one ticket, in the order below.\n\n"
    )
    tail = f"\n\n## Files this lane owns\n\n{owns}"
    if lane.helpers:  # #1585: inside the same section, so every Coder session of the lane gets it
        tail += "\n\n### Shared helpers to use\n\nUse these. Do not write your own copy:\n\n" + "\n".join(
            f"- {_clean_text(h)}" for h in lane.helpers)
    fixed = len(head) + len(tail) + sum(len(f"## Step {i} of {len(steps)}: {t}\n\n\n\n") + 120 + len(lane_units.part_mark(i)) + 1 for i, t in enumerate(titles, 1)) + 2000
    cut = _fit(texts, max(MAX_LANE_BODY - fixed, 1000))
    parts = []
    for i, (title, text, was_cut) in enumerate(zip(titles, texts, cut), 1):
        more = f"\n\n[Cut here: the rest is in {where[i - 1]}.]" if was_cut else ""
        parts.append(f"{lane_units.part_mark(i)}\n## Step {i} of {len(steps)}: {title}\n\n{text}{more}")
    return head + "\n\n".join(parts) + tail


async def _hold_steps(rt: Any, steps: list[int], workflow: str) -> None:
    """A given ticket that is a step goes to the Backlog (its queued run, which never started, is cancelled): the lane's ticket
    builds it. Safe to repeat."""
    for n in steps:
        with Session(rt.engine) as s:
            row = s.get(IssueRow, n)
        if row is not None and row.state == "closed":
            continue
        await rt.claim_issue(n, workflow)


def lane_done(rt: Any, lane: int, branch: str) -> bool:
    """The lane's ticket is in the shared branch, or it was closed after a run that succeeded ("nothing to change")."""
    if integration.merged_into_branch(rt.index, lane, branch):
        return True
    with Session(rt.engine) as s:
        row = s.get(IssueRow, lane)
    if row is None or row.state != "closed":
        return False
    try:
        latest = rt.index.latest_for_issue(lane)
    except IndexError:
        return False
    return latest is not None and latest.status == "succeeded"


async def close_steps(rt: Any, umbrella: int, branch: str) -> None:
    """The given tickets of a lane close, each with one comment that names the lane, once the lane is done. A lane that was set
    aside, or closed by a person with no run that succeeded, leaves them open. Safe to repeat."""
    gh = rt.ports.github
    data = umbrella_contract.read(rt.engine, umbrella)
    saved, opened = data.get("lanes"), data.get("opened")
    if gh is None or not isinstance(saved, dict) or not isinstance(opened, dict):
        return
    closed = {x for x in data.get("closed_steps", []) if isinstance(x, int)} if isinstance(data.get("closed_steps"), list) else set()
    done = False
    for key, steps in saved.items():
        lane = opened.get(key)
        if not isinstance(lane, int) or not isinstance(steps, list) or not lane_done(rt, lane, branch):
            continue
        for n in (x for x in steps if isinstance(x, int) and x not in closed):  # a step a person reopened is not closed again
            with Session(rt.engine) as s:
                row = s.get(IssueRow, n)
            if row is not None and row.state == "closed":
                continue
            try:
                detail = await asyncio.to_thread(gh.get_issue, n)
                if detail.state != "closed":
                    marker = lane_step_marker(umbrella, n)
                    # a comment that is there already (the close failed after it): close without a second one
                    said = any(marker in (c.body or "") for c in detail.comments)
                    comment = None if said else (f"{marker}\nBuilt by lane #{lane} of the autonomous umbrella #{umbrella}, "
                                                 f"which is merged into `{branch}`. Closing this ticket.")
                    async with rt.issue_guard(n):
                        await asyncio.to_thread(gh.close_issue, n, comment, "completed")
            except GitHubError as exc:
                log.info("umbrella %s: could not close #%s of lane #%s: %s", umbrella, n, lane, exc)
                continue
            umbrella_contract.update(rt.engine, umbrella, lambda d, n=n: d.setdefault("closed_steps", []).append(n) if n not in d.get("closed_steps", []) else None)
            with Session(rt.engine) as s:
                row = s.get(IssueRow, n)
                if row is not None:
                    row.state = "closed"
                    s.add(row)
                    s.commit()
            done = True
    if done:
        rt.bus.board()


def lane_step_marker(umbrella: int, ticket: int) -> str:
    return f"<!-- mifal:lane-step {umbrella} {ticket} -->"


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
