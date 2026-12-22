"""Stubs (issue #532): stand-ins the Coder declares because they wait on another ticket.

The Coder lists them in its handover (`mifal-handoff`, `stubs`). mifal records them per run (`StubRow`), shows the open
ones in the umbrella body (`## Open stubs`), and when the ticket a stub waits on merges it re-queues the stub's owner
ticket as a small `feedback` run or, when that ticket is closed, opens a follow-up ticket claimed for the same board.
An umbrella with open stubs does not close.

A stub whose ticket can no longer merge (it does not exist, is the run's own ticket, or was closed without a merged PR)
is `orphaned` (issue #651): it asks the owner (attention item `stub`) to turn it into a ticket, re-point it or drop it.
Statuses: `open | resolving | resolved | orphaned | dropped`. An orphaned stub keeps the umbrella open too.
`resolving` is the claim on a stub while its follow-up ticket (or the group's feedback run) is created: it is never retried, so a crash between the
created ticket and the mark leaves a missing follow-up rather than a duplicate one.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from sqlalchemy import update
from sqlmodel import Session, col, select

from ..db import IssueRow, RunRow, StubRow, utcnow
from ..github.transport import _NotFound
from ..schemas.runs import FeedbackRef, Stub
from ..workflows import claim_label
from .states import is_active

if TYPE_CHECKING:
    from .engine import Runtime
    from .ports import GitHub

log = logging.getLogger("mifal.runtime")

MARK_START = "<!-- mifal:stubs -->"
MARK_END = "<!-- /mifal:stubs -->"
HEADING = "## Open stubs"
#: stubs that are unfinished work: they keep an umbrella open
UNFINISHED = ("open", "orphaned")
ACTIONS = ("ticket", "repoint", "drop")


class StubError(ValueError):
    """An owner action on a stub that cannot be done (`missing`: no such stub; otherwise a refused input)."""

    def __init__(self, message: str, missing: bool = False) -> None:
        super().__init__(message)
        self.missing = missing


def where(row: StubRow | Stub) -> str:
    """`file:line` of a stub."""
    return f"{row.file}:{row.line}" if row.line else row.file


def record(rt: Runtime, ticket: str, seq: int, step_id: str, stubs: list[Stub]) -> None:
    """The stubs a Coder step declared. They replace what the run declared before (a later round overrides an earlier
    one); resolved rows stay as the record."""
    with Session(rt.engine) as s:
        for old in s.exec(select(StubRow).where(StubRow.run_ticket == ticket, StubRow.run_seq == seq,
                col(StubRow.status).in_(UNFINISHED))).all():
            s.delete(old)
        for st in stubs:
            s.add(StubRow(
                run_ticket=ticket, run_seq=seq, step_id=step_id, file=st.file, line=st.line, waits_on=st.waits_on,
                what=st.what,
                requirement=(st.requirement or "").strip(),
            ))
        s.commit()


def open_for_run(engine, ticket: str, seq: int) -> list[StubRow]:
    with Session(engine) as s:
        return list(s.exec(select(StubRow).where(
            StubRow.run_ticket == ticket, StubRow.run_seq == seq, StubRow.status == "open").order_by(col(StubRow.id))).all())


def open_requirements(engine, ticket: str, seq: int, exclude_waits_on: int | None = None) -> dict[str, int]:
    """#1243: requirement id (lower case) -> the ticket it waits on, for the run's OPEN stubs that name a requirement.
    A stub that waits on `exclude_waits_on` (the ticket's own umbrella) does not count."""
    out: dict[str, int] = {}
    for r in open_for_run(engine, ticket, seq):
        if r.requirement and r.waits_on != exclude_waits_on and str(r.waits_on) != ticket:
            out.setdefault(r.requirement.strip().lower(), r.waits_on)
    return out


def _req_note(r: StubRow) -> str:
    return f" (requirement {r.requirement}, declared by the Coder)" if r.requirement else ""


def orphaned_for_run(engine, ticket: str, seq: int) -> list[StubRow]:
    with Session(engine) as s:
        return list(s.exec(select(StubRow).where(
            StubRow.run_ticket == ticket, StubRow.run_seq == seq, StubRow.status == "orphaned").order_by(col(StubRow.id))).all())


def open_for_tickets(engine, tickets: set[str]) -> list[StubRow]:
    """Unfinished stubs (open or orphaned) whose owner is one of `tickets`."""
    if not tickets:
        return []
    with Session(engine) as s:
        return list(s.exec(select(StubRow).where(
            col(StubRow.run_ticket).in_(tickets), col(StubRow.status).in_(UNFINISHED)).order_by(col(StubRow.id))).all())


def brief_section(rows: list[StubRow], orphaned: list[StubRow] | None = None) -> str:
    """The reviewers' `## Declared stubs` section: what the Coder declared, and the rule for the undeclared ones."""
    lines = ["## Declared stubs", ""]
    if rows or orphaned:
        lines += [f"- `{where(r)}` waits on #{r.waits_on}: {r.what}{_req_note(r)}" for r in rows]
        lines += [
            f"- `{where(r)}` waits on #{r.waits_on}: {r.what}. ORPHANED: {r.resolution}. The Coder must fix the stand-in "
            f"or the number in this run (report it as `should_fix` otherwise)."
            for r in orphaned or []
        ]
    else:
        lines.append("The Coder declared no stubs.")
    lines += [
        "",
        "A comment or code in the diff that mentions \"until #N\", \"when … lands\", \"placeholder\" or \"TODO(#N)\" "
        "without a matching stub above is a stand-in nobody tracks: report it as `should_fix`, and ask the Coder to "
        "declare it in the `stubs` of its handover.",
    ]
    return "\n".join(lines)


# ---- the umbrella body ---------------------------------------------------------------------------------------


def render_block(rows: list[StubRow]) -> str:
    """The marked `## Open stubs` block of an umbrella body ("" when nothing is open)."""
    if not rows:
        return ""
    lines = [MARK_START, HEADING, ""]
    for r in rows:
        line = f"- `{where(r)}` waits on #{r.waits_on} (from #{r.run_ticket}): {r.what}{_req_note(r)}"
        if r.status == "orphaned":  # the item is on the owner ticket in the mifal inbox
            line += f" **orphaned: needs your decision** ({r.resolution}); see the item on #{r.run_ticket} in the mifal inbox"
        lines.append(line)
    lines.append(MARK_END)
    return "\n".join(lines)


def replace_block(body: str, block: str) -> str:
    """`body` with its marked block replaced by `block`; no block removes it, a body without one gets it at the end."""
    start, end = body.find(MARK_START), body.find(MARK_END)
    if start != -1 and end > start:
        head, tail = body[:start].rstrip("\n"), body[end + len(MARK_END):].lstrip("\n")
        return "\n\n".join(x for x in (head, block, tail) if x) + ("\n" if body.endswith("\n") and not tail else "")
    if not block:
        return body
    return body.rstrip("\n") + "\n\n" + block + "\n"


# ---- when the blocker merges -----------------------------------------------------------------------------------


def _text(row: StubRow) -> str:
    return f"{row.what}, now that #{row.waits_on} merged"


def _followup_body(row: StubRow) -> str:
    return (
        "<!-- mifal:stub -->\n"
        f"{_text(row)}.\n\n"
        f"A stand-in is waiting for this: `{where(row)}` (declared by the Coder of #{row.run_ticket}, "
        f"which waits on #{row.waits_on}).\n"
    )


async def on_merged(rt: Runtime, gh: GitHub, number: int) -> int:
    """The ticket `number` merged: resolve the open stubs that wait on it, the rows of one owner ticket together (one
    `feedback` run per owner, whichever run declared them). Returns how many were resolved. Stubs of an owner that is
    open and busy stay open for the next pass; a failure leaves them open too."""
    with Session(rt.engine) as s:
        rows = list(s.exec(select(StubRow).where(
            StubRow.waits_on == number, StubRow.status == "open").order_by(col(StubRow.id))).all())
    groups: dict[str, list[StubRow]] = {}
    for row in rows:
        groups.setdefault(row.run_ticket, []).append(row)
    resolved = 0
    for owner_ticket, group in groups.items():
        try:
            resolved += await _resolve_group(rt, gh, group)
        except Exception:  # noqa: BLE001 - bookkeeping on top of the sync: tried again on the next pass
            log.warning("could not resolve the stubs of #%s waiting on #%s", owner_ticket, number, exc_info=True)
    return resolved


def _note(rows: list[StubRow]) -> str:
    """The stand-ins of a group, each text once (first seen first)."""
    texts = list(dict.fromkeys(_text(r) for r in rows))
    return texts[0] if len(texts) == 1 else "\n".join(f"- {t}" for t in texts)


def _open_rows(rt: Runtime, rows: list[StubRow]) -> list[StubRow]:
    with Session(rt.engine) as s:
        return list(s.exec(select(StubRow).where(
            col(StubRow.id).in_([r.id for r in rows]), StubRow.status == "open").order_by(col(StubRow.id))).all())


async def _resolve_group(rt: Runtime, gh: GitHub, rows: list[StubRow]) -> int:
    """The open stubs of one owner ticket that wait on the same merged ticket: one feedback run for all of them."""
    from . import integration

    row = rows[0]
    owner = int(row.run_ticket) if row.run_ticket.isdigit() else None
    if owner is None:
        return 0
    parent = integration.parent_of(rt.engine, owner)
    if parent is not None:  # the merged ticket is the owner's own umbrella: not a blocker the owner can wait on
        keep = []
        for r in rows:
            if r.waits_on == parent:
                await _orphan(rt, r, _umbrella_reason(parent, owner))
            else:
                keep.append(r)
        rows = keep
        if not rows:
            return 0
        row = rows[0]
    detail = await asyncio.to_thread(gh.get_issue, owner)
    with Session(rt.engine) as s:
        issue = s.get(IssueRow, owner)
        runs = [s.exec(select(RunRow).where(RunRow.ticket == r.run_ticket, RunRow.seq == r.run_seq)).first() for r in rows]
    workflow_id = (issue.workflow_id if issue is not None else None) or next((x.workflow_id for x in runs if x is not None), None)
    if detail.state == "open":
        pr_number = await _open_pr(rt, gh, owner)
        if pr_number is not None and workflow_id is not None and workflow_id in {m.id for m in rt.active_workflows()}:
            async with rt.issue_guard(owner):
                rows = await asyncio.to_thread(_open_rows, rt, rows)  # a pass that ran meanwhile may have taken them
                if not rows:
                    return 0
                latest = rt.index.latest_for_issue(owner)
                if (latest is not None and is_active(latest.status)) or rt.index.active_review(owner) is not None \
                        or rt.merge_stage_active(owner):
                    return 0  # busy: the stubs are picked up together when its run ends
                feedback = FeedbackRef(
                    kind="stub", pr_number=pr_number, review_id=0,
                    reviewer="mifal", submitted_at=utcnow().isoformat(), note=_note(rows),
                )
                ids = [r.id for r in rows]
                if not await asyncio.to_thread(_claim_all, rt, ids, "open", "resolving"):
                    return 0  # somebody took one of them meanwhile
                try:
                    record = rt.create_run("feedback", row.run_ticket, detail, workflow_id=workflow_id, feedback=feedback)
                except BaseException:
                    await asyncio.shield(asyncio.to_thread(_claim_all, rt, ids, "resolving", "open"))
                    raise
            try:
                await asyncio.to_thread(_mark_all, rt, ids, f"feedback run #{record.ticket}/{record.seq}")
            except Exception:
                log.error("stubs of #%s: feedback run #%s/%s created but the stubs could not be marked; they stay resolving",
                          row.run_ticket, record.ticket, record.seq, exc_info=True)
                raise
            return len(rows)
        if pr_number is not None:
            return 0  # its workflow is not active: tried again on the next pass
        # open issue, but no open PR to send the work back on: a follow-up ticket per stub below
    done = 0
    for r in rows:
        title = f"{r.what}, now that #{r.waits_on} merged"
        created = await _follow_up(
            rt, gh, r, owner, workflow_id, title, _followup_body(r), f"waited on #{r.waits_on}, which merged")
        if created is not None:
            done += 1
    return done


async def _follow_up(
    rt: Runtime, gh: GitHub, row: StubRow, owner: int, workflow_id: str | None, title: str, body: str, why: str,
) -> int | None:
    """A follow-up ticket for a stub (Backlog on the owner's board, triage skipped) and the stub marked resolved.
    The stub is claimed first (`resolving`), so a second caller gets None and no second ticket. When creating the ticket
    fails the claim is given back; when the mark fails after the ticket exists the stub stays `resolving`."""
    prior = row.status
    if not await asyncio.to_thread(_set_status, rt, row.id, prior, "resolving"):
        return None
    wf = workflow_id or next((m.id for m in rt.active_workflows()), None)
    meta = next((m for m in rt.active_workflows() if m.id == wf), None)
    labels = [*(meta.filter_labels if meta is not None else []), *([claim_label(wf)] if wf else [])]
    from .. import triage as triage_mod

    try:
        created = await asyncio.to_thread(gh.create_issue, title[:200], body, list(dict.fromkeys(labels)))
        triage_mod.mark_mifal_created(rt.engine, created.number)
    except BaseException:
        await asyncio.shield(asyncio.to_thread(_set_status, rt, row.id, "resolving", prior))
        raise
    try:
        await _mark(rt, row, f"follow-up #{created.number}", created.number)
    except Exception:
        log.error("stub %s of #%s: follow-up #%s created but the stub could not be marked; it stays resolving",
                  where(row), row.run_ticket, created.number, exc_info=True)
        raise
    try:
        await asyncio.to_thread(
            gh.create_comment, owner,
            f"<!-- mifal:note -->\nmifal: `{where(row)}` {why}. Follow-up: #{created.number}.",
        )
    except Exception as exc:  # noqa: BLE001 - the comment is best effort; the stub is linked on the row
        log.info("could not link the stub follow-up on #%s: %s", owner, exc)
    return created.number


def _claim_all(rt: Runtime, ids: list[int | None], old: str, new: str) -> bool:
    """`status old -> new` for all the rows in ONE transaction; False (nothing changed) when one is not in `old`."""
    with Session(rt.engine) as s:
        result = s.execute(update(StubRow).where(col(StubRow.id).in_(ids), col(StubRow.status) == old).values(status=new))
        if result.rowcount != len(ids):
            s.rollback()
            return False
        s.commit()
        return True


def _mark_all(rt: Runtime, ids: list[int | None], resolution: str) -> None:
    """All the stubs resolved in ONE transaction (all or none)."""
    with Session(rt.engine) as s:
        for fresh in s.exec(select(StubRow).where(col(StubRow.id).in_(ids))).all():
            fresh.status, fresh.resolution, fresh.resolved_ticket, fresh.resolved_at = "resolved", resolution, None, utcnow()
            s.add(fresh)
        s.commit()


def _set_status(rt: Runtime, stub_id: int | None, old: str, new: str) -> bool:
    """One atomic `status old -> new` update; False when the row is not in `old` (somebody else got there first)."""
    with Session(rt.engine) as s:
        result = s.execute(update(StubRow).where(col(StubRow.id) == stub_id, col(StubRow.status) == old).values(status=new))
        s.commit()
        return result.rowcount == 1


async def _mark(rt: Runtime, row: StubRow, resolution: str, ticket: int | None) -> None:
    def write() -> None:
        with Session(rt.engine) as s:
            fresh = s.get(StubRow, row.id)
            if fresh is not None:
                fresh.status, fresh.resolution, fresh.resolved_ticket, fresh.resolved_at = "resolved", resolution, ticket, utcnow()
                s.add(fresh)
                s.commit()

    await asyncio.to_thread(write)


async def _open_pr(rt: Runtime, gh: GitHub, owner: int) -> int | None:
    """The number of the owner's open pull request (None: merged, closed or never opened)."""
    from .paths import issue_branch

    latest = rt.index.latest_for_issue(owner)
    branch = (latest.branch if latest is not None else None) or issue_branch(owner)
    pr = await asyncio.to_thread(gh.find_pr, branch)
    return pr.number if pr is not None and pr.state == "open" else None


# ---- orphaned stubs (issue #651) -----------------------------------------------------------------------------


def _not_found(exc: BaseException) -> bool:
    """Only an HTTP 404 answer (the transport's `_NotFound`, or the fake's same-worded error) says "does not exist"."""
    return isinstance(exc, _NotFound) or str(exc).startswith("GitHub returned HTTP 404")


def _umbrella_reason(number: int, own: str | int) -> str:
    return f"#{number} is the umbrella of #{own}"


async def _target_problem(rt: Runtime, gh: GitHub, number: int, own: str) -> str | None:
    """Why a stub cannot wait on `number` (None: it can). A GitHub failure other than "not found" is raised."""
    from . import integration

    if str(number) == own:
        return f"#{number} is the stub's own ticket"
    if own.isdigit() and integration.parent_of(rt.engine, int(own)) == number:
        return _umbrella_reason(number, own)
    try:
        detail = await asyncio.to_thread(gh.get_issue, number)
    except Exception as exc:  # noqa: BLE001 - only "not found" is an answer
        if _not_found(exc):
            return f"#{number} does not exist"
        raise
    if detail.state == "closed":
        return f"#{number} is already closed"
    return None


async def _orphan(rt: Runtime, row: StubRow, reason: str) -> bool:
    """`open` -> `orphaned` with the reason (idempotent: only an open stub changes)."""
    def write() -> bool:
        with Session(rt.engine) as s:
            fresh = s.get(StubRow, row.id)
            if fresh is None or fresh.status != "open":
                return False
            fresh.status, fresh.resolution = "orphaned", reason
            s.add(fresh)
            s.commit()
            return True

    done = await asyncio.to_thread(write)
    if done:
        log.info("stub %s of #%s is orphaned: %s", where(row), row.run_ticket, reason)
    return done


async def validate_declared(rt: Runtime, gh: GitHub | None, ticket: str, seq: int) -> int:
    """Right after a Coder step declared its stubs: a number that does not exist, is the run's own ticket or is already
    closed is orphaned at once (the reviewers' brief says so). A GitHub failure leaves the stub open for the sync pass."""
    if gh is None:
        return 0
    orphaned = 0
    for row in await asyncio.to_thread(open_for_run, rt.engine, ticket, seq):
        try:
            problem = await _target_problem(rt, gh, row.waits_on, ticket)
        except Exception as exc:  # noqa: BLE001 - checked again by the sync pass
            log.info("could not check the ticket #%s a stub waits on: %s", row.waits_on, exc)
            continue
        if problem is not None and await _orphan(rt, row, problem):
            orphaned += 1
    return orphaned


async def check_waiting(rt: Runtime, gh: GitHub, merged: set[int]) -> None:
    """Sync pass: an open stub whose ticket is closed without a merged mifal PR. A PR on another branch that closed it
    resolves the stub as merged; otherwise the stub is orphaned. Tickets in `merged` (their mifal PR merged) are left
    to `on_merged`."""
    from . import integration

    with Session(rt.engine) as s:
        open_rows = list(s.exec(select(StubRow).where(StubRow.status == "open")).all())
    for row in open_rows:  # a stand-in cannot wait on its own umbrella, merged or not
        if row.run_ticket.isdigit() and integration.parent_of(rt.engine, int(row.run_ticket)) == row.waits_on:
            await _orphan(rt, row, _umbrella_reason(row.waits_on, row.run_ticket))
    with Session(rt.engine) as s:
        numbers = sorted({r.waits_on for r in s.exec(select(StubRow).where(StubRow.status == "open")).all()} - merged)
    for number in numbers:
        try:
            detail = await asyncio.to_thread(gh.get_issue, number)
        except Exception as exc:  # noqa: BLE001
            if not _not_found(exc):
                log.info("could not read #%s for the stubs waiting on it: %s", number, exc)
                continue
            await _orphan_waiting(rt, number, f"#{number} does not exist")
            continue
        if detail.state != "closed":
            continue
        try:  # a ticket closed as not planned was not done by a PR, whatever merely mentions it
            closing = (await asyncio.to_thread(gh.closing_pr, number)) if detail.state_reason != "not_planned" else None
        except Exception as exc:  # noqa: BLE001 - tried again on the next pass
            log.info("could not read what closed #%s: %s", number, exc)
            continue
        if closing is not None and closing.state == "merged":
            await on_merged(rt, gh, number)
            continue
        how = "as not planned" if detail.state_reason == "not_planned" else "without a merged pull request"
        await _orphan_waiting(rt, number, f"#{number} was closed {how}")


async def _orphan_waiting(rt: Runtime, number: int, reason: str) -> None:
    with Session(rt.engine) as s:
        rows = list(s.exec(select(StubRow).where(StubRow.waits_on == number, StubRow.status == "open")).all())
    for row in rows:
        await _orphan(rt, row, reason)


def _orphaned_row(rt: Runtime, stub_id: int) -> StubRow:
    with Session(rt.engine) as s:
        row = s.get(StubRow, stub_id)
        if row is None:
            raise StubError(f"no stub {stub_id}", missing=True)
        if row.status != "orphaned":
            raise StubError(f"stub {stub_id} is {row.status}, not orphaned")
        s.expunge(row)
        return row


async def act(
    rt: Runtime, gh: GitHub, stub_id: int, action: str, ticket: int | None = None, note: str = "",
) -> StubRow:
    """The owner's decision on an orphaned stub: `ticket` (a follow-up ticket), `repoint` (wait on `ticket`) or `drop`."""
    if action not in ACTIONS:
        raise StubError(f"unknown action {action!r}")
    row = await asyncio.to_thread(_orphaned_row, rt, stub_id)
    note = note.strip()
    if action == "ticket":
        owner = int(row.run_ticket) if row.run_ticket.isdigit() else None
        if owner is None:
            raise StubError(f"the owner of stub {stub_id} is not a ticket")
        with Session(rt.engine) as s:
            issue = s.get(IssueRow, owner)
            run = s.exec(select(RunRow).where(RunRow.ticket == row.run_ticket, RunRow.seq == row.run_seq)).first()
        workflow_id = (issue.workflow_id if issue is not None else None) or (run.workflow_id if run is not None else None)
        body = (
            "<!-- mifal:stub -->\n"
            f"{row.what}.\n\n"
            f"A stand-in is waiting for this: `{where(row)}` (declared by the Coder of #{row.run_ticket}). "
            f"It waited on #{row.waits_on}, which will not merge: {row.resolution}.\n"
            + (f"\nOwner's note: {note}\n" if note else "")
        )
        created = await _follow_up(
            rt, gh, row, owner, workflow_id, row.what, body, f"waited on #{row.waits_on} ({row.resolution})")
        if created is None:
            raise StubError(f"stub {stub_id} is already being resolved")
    elif action == "repoint":
        if ticket is None:
            raise StubError("choose the ticket to wait on")
        try:
            problem = await _target_problem(rt, gh, ticket, row.run_ticket)
        except Exception as exc:  # noqa: BLE001 - the owner can retry
            raise StubError(f"could not check #{ticket}: {exc}") from exc
        if problem is not None:
            raise StubError(problem)

        def repoint() -> bool:
            with Session(rt.engine) as s:
                result = s.execute(update(StubRow).where(
                    col(StubRow.id) == stub_id, col(StubRow.status) == "orphaned",
                ).values(waits_on=ticket, status="open", resolution=""))
                s.commit()
                return result.rowcount == 1

        if not await asyncio.to_thread(repoint):
            raise StubError(f"stub {stub_id} is no longer orphaned")
    else:
        def drop() -> bool:
            with Session(rt.engine) as s:
                result = s.execute(update(StubRow).where(
                    col(StubRow.id) == stub_id, col(StubRow.status) == "orphaned",
                ).values(status="dropped", resolution=note or "dropped by the owner", resolved_at=utcnow()))
                s.commit()
                return result.rowcount == 1

        if not await asyncio.to_thread(drop):
            raise StubError(f"stub {stub_id} is no longer orphaned")
    with Session(rt.engine) as s:
        out = s.get(StubRow, stub_id)
        assert out is not None
        s.expunge(out)
        return out
