"""Reviewer "nice to fix" follow-ups: list the pending ones, close one, or open a ticket from one."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi import Path as PathParam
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


def _body(row: FollowUp) -> str:
    lines = [" ".join(row.summary.split()), ""]
    if row.detail:
        lines += [row.detail, ""]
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
    """Opens a Backlog issue prefilled from the item, then marks it `ticket`; a GitHub failure leaves it pending."""
    ctx = ctx_of(request)
    with Session(ctx.engine) as s:
        row = _pending(s, follow_up_id)
        title, body = _title(row.summary), _body(row)
    created = await create_ticket(ctx, CreateIssueRequest(title=title, body=body))
    with Session(ctx.engine) as s:
        row = s.get(FollowUp, follow_up_id)
        if row is not None:
            row.status, row.ticket_number, row.ticket_url = "ticket", created.number, created.url
            s.add(row)
            s.commit()
    return created
