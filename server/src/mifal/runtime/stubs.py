"""Stubs (issue #532): stand-ins the Coder declares because they wait on another ticket.

The Coder lists them in its handover (`mifal-handoff`, `stubs`). mifal records them per run (`StubRow`), shows the open
ones in the umbrella body (`## Open stubs`), and when the ticket a stub waits on merges it re-queues the stub's owner
ticket as a small `feedback` run or, when that ticket is closed, opens a follow-up ticket claimed for the same board.
An umbrella with open stubs does not close.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from sqlmodel import Session, col, select

from ..db import IssueRow, RunRow, StubRow, utcnow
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


def where(row: StubRow | Stub) -> str:
    """`file:line` of a stub."""
    return f"{row.file}:{row.line}" if row.line else row.file


def record(rt: Runtime, ticket: str, seq: int, step_id: str, stubs: list[Stub]) -> None:
    """The stubs a Coder step declared. They replace what the run declared before (a later round overrides an earlier
    one); resolved rows stay as the record."""
    with Session(rt.engine) as s:
        for old in s.exec(select(StubRow).where(StubRow.run_ticket == ticket, StubRow.run_seq == seq, StubRow.status == "open")).all():
            s.delete(old)
        for st in stubs:
            s.add(StubRow(
                run_ticket=ticket, run_seq=seq, step_id=step_id, file=st.file, line=st.line, waits_on=st.waits_on,
                what=st.what,
            ))
        s.commit()


def open_for_run(engine, ticket: str, seq: int) -> list[StubRow]:
    with Session(engine) as s:
        return list(s.exec(select(StubRow).where(
            StubRow.run_ticket == ticket, StubRow.run_seq == seq, StubRow.status == "open").order_by(col(StubRow.id))).all())


def open_for_tickets(engine, tickets: set[str]) -> list[StubRow]:
    """Open stubs whose owner is one of `tickets`."""
    if not tickets:
        return []
    with Session(engine) as s:
        return list(s.exec(select(StubRow).where(
            col(StubRow.run_ticket).in_(tickets), StubRow.status == "open").order_by(col(StubRow.id))).all())


def brief_section(rows: list[StubRow]) -> str:
    """The reviewers' `## Declared stubs` section: what the Coder declared, and the rule for the undeclared ones."""
    lines = ["## Declared stubs", ""]
    if rows:
        lines += [f"- `{where(r)}` waits on #{r.waits_on}: {r.what}" for r in rows]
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
    lines += [f"- `{where(r)}` waits on #{r.waits_on} (from #{r.run_ticket}): {r.what}" for r in rows]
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
    """The ticket `number` merged: resolve the open stubs that wait on it. Returns how many were resolved. A stub whose
    owner is open and busy stays open for the next pass; a failure leaves the stub open too."""
    with Session(rt.engine) as s:
        rows = list(s.exec(select(StubRow).where(StubRow.waits_on == number, StubRow.status == "open")).all())
    resolved = 0
    for row in rows:
        try:
            if await _resolve(rt, gh, row):
                resolved += 1
        except Exception:  # noqa: BLE001 - bookkeeping on top of the sync: tried again on the next pass
            log.warning("could not resolve the stub of #%s waiting on #%s", row.run_ticket, number, exc_info=True)
    return resolved


async def _resolve(rt: Runtime, gh: GitHub, row: StubRow) -> bool:
    owner = int(row.run_ticket) if row.run_ticket.isdigit() else None
    if owner is None:
        return False
    detail = await asyncio.to_thread(gh.get_issue, owner)
    with Session(rt.engine) as s:
        issue = s.get(IssueRow, owner)
        run = s.exec(select(RunRow).where(RunRow.ticket == row.run_ticket, RunRow.seq == row.run_seq)).first()
    workflow_id = (issue.workflow_id if issue is not None else None) or (run.workflow_id if run is not None else None)
    if detail.state == "open":
        pr_number = await _open_pr(rt, gh, owner)
        if pr_number is not None and workflow_id is not None and workflow_id in {m.id for m in rt.active_workflows()}:
            feedback = FeedbackRef(
                kind="stub", pr_number=pr_number, review_id=0,
                reviewer="mifal", submitted_at=utcnow().isoformat(), note=_text(row),
            )
            async with rt.issue_guard(owner):
                latest = rt.index.latest_for_issue(owner)
                if (latest is not None and is_active(latest.status)) or rt.index.active_review(owner) is not None \
                        or rt.merge_stage_active(owner):
                    return False  # busy: the stub is picked up when its run ends
                record = rt.create_run("feedback", row.run_ticket, detail, workflow_id=workflow_id, feedback=feedback)
            await _mark(rt, row, f"feedback run #{record.ticket}/{record.seq}", None)
            return True
        if pr_number is not None:
            return False  # its workflow is not active: tried again on the next pass
        # open issue, but no open PR to send the work back on: a follow-up ticket below
    wf = workflow_id or next((m.id for m in rt.active_workflows()), None)
    meta = next((m for m in rt.active_workflows() if m.id == wf), None)
    labels = [*(meta.filter_labels if meta is not None else []), *([claim_label(wf)] if wf else [])]
    from .. import triage as triage_mod

    title = f"{row.what}, now that #{row.waits_on} merged"[:200]
    created = await asyncio.to_thread(gh.create_issue, title, _followup_body(row), list(dict.fromkeys(labels)))
    triage_mod.mark_mifal_created(rt.engine, created.number)
    await _mark(rt, row, f"follow-up #{created.number}", created.number)
    try:
        await asyncio.to_thread(
            gh.create_comment, owner,
            f"<!-- mifal:note -->\nmifal: `{where(row)}` waited on #{row.waits_on}, which merged. Follow-up: #{created.number}.",
        )
    except Exception as exc:  # noqa: BLE001 - the comment is best effort; the stub is linked on the row
        log.info("could not link the stub follow-up on #%s: %s", owner, exc)
    return True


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
