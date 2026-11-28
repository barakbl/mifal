"""Reviewer "nice to fix" follow-ups: list the pending ones, close one, or open a ticket from one."""

from __future__ import annotations

import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi import Path as PathParam
from sqlalchemy import update as sa_update
from sqlmodel import Session, col, select

from ..db import FollowUp, IssueRow
from ..runtime.sync import pick_default_workflow
from ..schemas import (
    MAX_NEW_ISSUE_TITLE,
    CreatedIssue,
    CreateFollowUpTicketRequest,
    CreateIssueRequest,
    FollowUpView,
    LinkFollowUpsRequest,
)
from .deps import ctx_of, resolve_ctx
from .workflow_routes import create_ticket

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])

FollowUpParam = Annotated[int, PathParam(ge=1)]


def _iso(row: FollowUp) -> str:
    return row.created_at.strftime("%Y-%m-%dT%H:%M:%SZ")


def _view(row: FollowUp) -> FollowUpView:
    assert row.id is not None
    return FollowUpView(
        id=row.id, summary=row.summary, detail=row.detail, reviewer=row.reviewer, run_ticket=row.run_ticket,
        run_seq=row.run_seq, step_id=row.step_id, status=row.status,  # type: ignore[arg-type]
        ticket_number=row.ticket_number, ticket_url=row.ticket_url, created_at=_iso(row),
        impact=row.impact, effort=row.effort, category=row.category,  # type: ignore[arg-type]
        file=row.file, line=row.line, pr_number=row.pr_number, workflow_id=row.workflow_id,
        ranked_by=row.ranked_by, group_ticket=row.group_ticket,  # type: ignore[arg-type]
    )


def _title(summary: str) -> str:
    title = " ".join(summary.split())
    return title if len(title) <= MAX_NEW_ISSUE_TITLE else title[: MAX_NEW_ISSUE_TITLE - 1] + "…"


def _plain(text: str) -> str:
    """Reviewer text goes into an issue body: no HTML comments, so it cannot pose as a `<!-- mifal:` marker."""
    return text.replace("<!--", "<! --")


def _pr_link(s: Session, row: FollowUp) -> str:
    """`[PR #n](url)` when the repo's URL is known from the source issue, else `PR #n`."""
    n = row.pr_number
    issue = s.get(IssueRow, int(row.run_ticket)) if row.run_ticket.isdigit() else None
    if issue is not None and "/issues/" in issue.url:
        return f"[PR #{n}]({issue.url.rsplit('/issues/', 1)[0]}/pull/{n})"
    return f"PR #{n}"


def _body(row: FollowUp, repo: str = "", pr: str = "") -> str:
    lines = [_plain(" ".join(row.summary.split())), ""]
    if row.detail:
        lines += [_plain(row.detail), ""]
    if row.file:  # older rows keep "Where:" inside `detail`
        lines += [f"Where: {_plain(row.file)}" + (f":{row.line}" if row.line else ""), ""]
    run = f"run {row.run_ticket}/{row.run_seq}"
    if repo:
        run = f"[{run}](/r/{repo}/runs/{row.run_ticket}/{row.run_seq})"
    lines += [
        f"- Created: {_iso(row)}",
        f"- Found by: {row.reviewer or 'reviewer'} in {run}"
        f" (`.mifal/runtime/{row.run_ticket}/runs/{row.run_seq}`)",
    ]
    if row.pr_number:
        lines.append(f"- Pull request: {pr or f'PR #{row.pr_number}'}")
    return "\n".join(lines)


_IMPACT_RANK = {"high": 0, "medium": 1, "low": 2}
_EFFORT_RANK = {"S": 0, "M": 1, "L": 2}


def _rank_key(row: FollowUp) -> tuple[int, int, float, int]:
    """Impact high to low, then effort S to L (unranked last), then newest first."""
    return (
        _IMPACT_RANK.get(row.impact or "", 3), _EFFORT_RANK.get(row.effort or "", 3),
        -row.created_at.timestamp(), -(row.id or 0),
    )


def _pending(s: Session, follow_up_id: int) -> FollowUp:
    row = s.get(FollowUp, follow_up_id)
    if row is None:
        raise HTTPException(404, f"follow-up {follow_up_id} not found")
    if row.status != "pending":
        raise HTTPException(409, f"follow-up {follow_up_id} is already {row.status}")
    return row


@router.get("/follow-ups")
def list_follow_ups(
    request: Request,
    impact: Literal["high", "medium", "low"] | None = None,
    reviewer: str | None = None,
    category: str | None = None,
    sort: Literal["rank", "newest"] = "newest",
) -> list[FollowUpView]:
    """The pending items, optionally filtered; `sort=rank` is impact, then effort, then newest (unranked last)."""
    with Session(ctx_of(request).engine) as s:
        stmt = (
            select(FollowUp).where(FollowUp.status == "pending")
            .order_by(col(FollowUp.created_at).desc(), col(FollowUp.id).desc())
        )
        if impact:
            stmt = stmt.where(FollowUp.impact == impact)
        if reviewer:
            stmt = stmt.where(FollowUp.reviewer == reviewer)
        if category:
            stmt = stmt.where(FollowUp.category == category.strip().lower())
        rows = list(s.exec(stmt).all())
        if sort == "rank":
            rows.sort(key=_rank_key)
        return [_view(r) for r in rows]


@router.post("/follow-ups/link")
def link_follow_ups(body: LinkFollowUpsRequest, request: Request) -> list[FollowUpView]:
    """Marks several pending items as one ticket (an issue that already exists). All or nothing: 404 for an unknown
    id, 409 when any item is not pending."""
    ids = list(dict.fromkeys(body.ids))
    with Session(ctx_of(request).engine) as s:
        rows = {r.id: r for r in s.exec(select(FollowUp).where(col(FollowUp.id).in_(ids))).all()}
        missing = [i for i in ids if i not in rows]
        if missing:
            raise HTTPException(404, f"follow-up {missing[0]} not found")
        busy = [r for r in rows.values() if r.status != "pending"]
        if busy:
            raise HTTPException(409, f"follow-up {busy[0].id} is already {busy[0].status}")
        for r in rows.values():
            r.status, r.ticket_number, r.ticket_url = "ticket", body.issue_number, body.issue_url
            r.group_ticket = body.issue_number
            s.add(r)
        s.commit()
        for r in rows.values():
            s.refresh(r)
        return [_view(rows[i]) for i in ids]


@router.post("/follow-ups/{follow_up_id}/close")
def close_follow_up(follow_up_id: FollowUpParam, request: Request) -> FollowUpView:
    with Session(ctx_of(request).engine) as s:
        row = _pending(s, follow_up_id)
        row.status = "closed"
        s.add(row)
        s.commit()
        s.refresh(row)
        return _view(row)


@router.post("/follow-ups/{follow_up_id}/ticket")
async def ticket_from_follow_up(
    follow_up_id: FollowUpParam, request: Request, options: CreateFollowUpTicketRequest | None = None,
) -> CreatedIssue:
    """Opens an issue prefilled from the item on a workflow's board (Backlog, or Ready with `start`) and marks the
    item `ticket`. The workflow is the request's, else the item's own, else the repo's default. The item is claimed
    first, so a double click opens one issue; a GitHub failure puts it back to pending. `workflow` in the answer is
    the board."""
    ctx = ctx_of(request)
    options = options or CreateFollowUpTicketRequest()
    with Session(ctx.engine) as s:
        row = _pending(s, follow_up_id)
        workflow = options.workflow
        if workflow is None:
            active = ctx.runtime.active_workflows() if ctx.runtime is not None else []
            if row.workflow_id and any(m.id == row.workflow_id for m in active):
                workflow = row.workflow_id
            else:
                workflow = pick_default_workflow(ctx.project, active)
        title, body = _title(row.summary), _body(row, ctx.id, _pr_link(s, row) if row.pr_number else "")
        claim = sa_update(FollowUp).where(col(FollowUp.id) == follow_up_id, col(FollowUp.status) == "pending").values(status="ticket")
        if s.exec(claim).rowcount != 1:  # type: ignore[attr-defined]
            raise HTTPException(409, f"follow-up {follow_up_id} is already taken")
        s.commit()
    try:
        created = await create_ticket(ctx, CreateIssueRequest(title=title, body=body, workflow=workflow, start=options.start))
    except HTTPException as e:
        # create_ticket raises before the issue exists (503 runtime off, 409 no GitHub, 502 GitHub refused): back to
        # pending. After it exists (start failed: "Created issue #N, but ..."), keep the link so a retry cannot open
        # a duplicate. Any other (non-HTTP) late failure keeps the claim too.
        made = re.match(r"Created issue #(\d+)\b", str(e.detail))
        with Session(ctx.engine) as s:
            if made:
                n = int(made.group(1))
                s.exec(sa_update(FollowUp).where(col(FollowUp.id) == follow_up_id).values(ticket_number=n, group_ticket=n))  # type: ignore[call-overload]
            else:
                s.exec(sa_update(FollowUp).where(col(FollowUp.id) == follow_up_id).values(status="pending"))  # type: ignore[call-overload]
            s.commit()
        raise
    with Session(ctx.engine) as s:
        s.exec(sa_update(FollowUp).where(col(FollowUp.id) == follow_up_id).values(ticket_number=created.number, ticket_url=created.url, group_ticket=created.number))  # type: ignore[call-overload]
        s.commit()
    return created
