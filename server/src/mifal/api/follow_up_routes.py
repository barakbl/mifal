"""Reviewer "nice to fix" follow-ups: list the pending ones, close one, or open a ticket from one."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi import Path as PathParam
from sqlalchemy import update as sa_update
from sqlmodel import Session, col, select

from ..db import FollowUp
from ..schemas import MAX_NEW_ISSUE_TITLE, CreatedIssue, CreateIssueRequest, FollowUpView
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
    )


def _title(summary: str) -> str:
    title = " ".join(summary.split())
    return title if len(title) <= MAX_NEW_ISSUE_TITLE else title[: MAX_NEW_ISSUE_TITLE - 1] + "…"


def _plain(text: str) -> str:
    """Reviewer text goes into an issue body: no HTML comments, so it cannot pose as a `<!-- mifal:` marker."""
    return text.replace("<!--", "<! --")


def _body(row: FollowUp) -> str:
    lines = [_plain(" ".join(row.summary.split())), ""]
    if row.detail:
        lines += [_plain(row.detail), ""]
    lines += [
        f"- Created: {_iso(row)}",
        f"- Found by: {row.reviewer or 'reviewer'} in run {row.run_ticket}/{row.run_seq}"
        f" (`.mifal/runtime/{row.run_ticket}/runs/{row.run_seq}`)",
    ]
    return "\n".join(lines)


def _pending(s: Session, follow_up_id: int) -> FollowUp:
    row = s.get(FollowUp, follow_up_id)
    if row is None:
        raise HTTPException(404, f"follow-up {follow_up_id} not found")
    if row.status != "pending":
        raise HTTPException(409, f"follow-up {follow_up_id} is already {row.status}")
    return row


@router.get("/follow-ups")
def list_follow_ups(request: Request) -> list[FollowUpView]:
    with Session(ctx_of(request).engine) as s:
        stmt = (
            select(FollowUp).where(FollowUp.status == "pending")
            .order_by(col(FollowUp.created_at).desc(), col(FollowUp.id).desc())
        )
        return [_view(r) for r in s.exec(stmt).all()]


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
async def ticket_from_follow_up(follow_up_id: FollowUpParam, request: Request) -> CreatedIssue:
    """Opens a Backlog issue prefilled from the item and marks it `ticket`. The item is claimed first, so a double
    click opens one issue; a GitHub failure puts it back to pending."""
    ctx = ctx_of(request)
    with Session(ctx.engine) as s:
        row = _pending(s, follow_up_id)
        title, body = _title(row.summary), _body(row)
        claim = sa_update(FollowUp).where(col(FollowUp.id) == follow_up_id, col(FollowUp.status) == "pending").values(status="ticket")
        if s.exec(claim).rowcount != 1:  # type: ignore[attr-defined]
            raise HTTPException(409, f"follow-up {follow_up_id} is already taken")
        s.commit()
    try:
        created = await create_ticket(ctx, CreateIssueRequest(title=title, body=body))
    except HTTPException as e:
        # Every HTTPException create_ticket raises (503 runtime off, 409 no GitHub, 502 GitHub refused) comes before
        # the issue exists, so the item goes back to pending. Any other (non-HTTP) late failure keeps the claim so a
        # retry cannot open a duplicate.
        with Session(ctx.engine) as s:
            s.exec(sa_update(FollowUp).where(col(FollowUp.id) == follow_up_id).values(status="pending"))  # type: ignore[call-overload]
            s.commit()
        raise
    with Session(ctx.engine) as s:
        s.exec(sa_update(FollowUp).where(col(FollowUp.id) == follow_up_id).values(ticket_number=created.number, ticket_url=created.url))  # type: ignore[call-overload]
        s.commit()
    return created
