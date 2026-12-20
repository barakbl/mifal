"""Ideas of a repo: list and search, capture one, add a note, change maturity, status and tags. Stored in the repo's
own database; nothing goes to GitHub."""

from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi import Path as PathParam
from sqlmodel import Session, col, select

from .. import ideas
from ..db import IdeaBriefVersionRow, IdeaNoteRow, IdeaRow, utcnow
from ..schemas import AddNote, IdeaCreated, IdeaList, IdeaNote, IdeaPatch, IdeaView, NewIdea
from .deps import ApiError, ctx_of, resolve_ctx

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])

IdeaParam = Annotated[int, PathParam(ge=1)]


def _iso(dt) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _view(row: IdeaRow, notes: list[IdeaNoteRow], versions: int = 0) -> IdeaView:
    assert row.id is not None
    return IdeaView(
        id=row.id, title=row.title, maturity=row.maturity, status=row.status,  # type: ignore[arg-type]
        tags=ideas.tags_of(row), source_kind=row.source_kind, source_detail=row.source_detail,  # type: ignore[arg-type]
        brief=row.brief, brief_versions=versions, ticket_number=row.ticket_number, closed_reason=row.closed_reason,
        ready_suggested=ideas.suggests_ready(row, len(notes)), created_at=_iso(row.created_at), updated_at=_iso(row.updated_at),
        notes=[IdeaNote(id=n.id or 0, text=n.text, via=n.via, created_at=_iso(n.created_at)) for n in notes],
    )


def _get(s: Session, idea_id: int) -> IdeaRow:
    row = s.get(IdeaRow, idea_id)
    if row is None:
        raise ApiError(404, f"no idea #{idea_id}", "not_found")
    return row


@router.get("/ideas", response_model=IdeaList)
def list_ideas(
    request: Request,
    q: str = "",
    maturity: str | None = None,
    status: str | None = None,
    tag: Annotated[list[str] | None, Query()] = None,
    include_closed: bool = False,
) -> IdeaList:
    """Newest first. `q`: every word must occur in the title, notes, brief or tags (case-insensitive)."""
    with Session(ctx_of(request).engine) as s:
        rows = list(s.exec(select(IdeaRow).order_by(col(IdeaRow.id).desc())))
        notes_by: dict[int, list[IdeaNoteRow]] = {}
        for n in s.exec(select(IdeaNoteRow).order_by(col(IdeaNoteRow.id))):
            notes_by.setdefault(n.idea_id, []).append(n)
        wanted = ideas.normalize_tags(tag)
        out: list[IdeaView] = []
        for r in rows:
            assert r.id is not None
            if r.maturity == "closed" and not include_closed and maturity != "closed":
                continue
            if maturity and r.maturity != maturity:
                continue
            if status and r.status != status:
                continue
            if wanted and not set(wanted) <= set(ideas.tags_of(r)):
                continue
            notes = notes_by.get(r.id, [])
            if q.strip() and not ideas.matches(ideas.haystack(r, [n.text for n in notes]), q):
                continue
            out.append(_view(r, notes))
        return IdeaList(ideas=out, starter_tags=ideas.STARTER_TAGS)


@router.post("/ideas", status_code=201, response_model=IdeaCreated)
def create_idea(body: NewIdea, request: Request) -> IdeaCreated:
    if not body.text.strip():
        raise ApiError(422, "write something first: an idea needs at least one word", "blank_text")
    with Session(ctx_of(request).engine) as s:
        # tags given by the caller are kept as they are; without any, the suggestions are stored (and shown, to toggle)
        suggested = ideas.suggest_tags(body.text) if body.tags is None else []
        row = ideas.create_idea(s, body.text, body.tags if body.tags is not None else suggested, body.source_kind, body.source_detail)
        return IdeaCreated(idea=_view(row, ideas.notes_of(s, row.id or 0)), suggested_tags=suggested)


@router.get("/ideas/{idea_id}", response_model=IdeaView)
def get_idea(idea_id: IdeaParam, request: Request) -> IdeaView:
    with Session(ctx_of(request).engine) as s:
        row = _get(s, idea_id)
        return _view(row, ideas.notes_of(s, idea_id), ideas.brief_versions_of(s, idea_id))


@router.post("/ideas/{idea_id}/notes", status_code=201, response_model=IdeaView)
def add_note(idea_id: IdeaParam, body: AddNote, request: Request) -> IdeaView:
    if not body.text.strip():
        raise ApiError(422, "write something first: a note needs at least one word", "blank_text")
    with Session(ctx_of(request).engine) as s:
        row = _get(s, idea_id)
        ideas.add_note(s, row, body.text, body.via)
        return _view(row, ideas.notes_of(s, idea_id), ideas.brief_versions_of(s, idea_id))


@router.patch("/ideas/{idea_id}", response_model=IdeaView)
def patch_idea(idea_id: IdeaParam, body: IdeaPatch, request: Request) -> IdeaView:
    with Session(ctx_of(request).engine) as s:
        row = _get(s, idea_id)
        if body.maturity is not None:
            row.maturity = body.maturity
            if body.maturity != "closed":
                row.closed_reason = None  # a reopened idea is no longer closed
        if body.status is not None:
            row.status = body.status
        if body.tags is not None:
            row.tags_json = json.dumps(ideas.normalize_tags(body.tags))
        if body.title is not None:
            if not body.title.strip():
                raise ApiError(422, "a title cannot be blank", "blank_title")
            row.title = body.title.strip()
        if "ticket_number" in body.model_fields_set:
            row.ticket_number = body.ticket_number
        row.updated_at = utcnow()
        s.add(row)
        s.commit()
        s.refresh(row)
        return _view(row, ideas.notes_of(s, idea_id), ideas.brief_versions_of(s, idea_id))


@router.delete("/ideas/{idea_id}", status_code=204)
def delete_idea(idea_id: IdeaParam, request: Request) -> Response:
    """Permanent: the idea, its notes and its brief versions go. The short undo lives in the page, which waits before it calls this."""
    with Session(ctx_of(request).engine) as s:
        row = _get(s, idea_id)
        for n in ideas.notes_of(s, idea_id):
            s.delete(n)
        for v in s.exec(select(IdeaBriefVersionRow).where(IdeaBriefVersionRow.idea_id == idea_id)):
            s.delete(v)
        s.delete(row)
        s.commit()
    return Response(status_code=204)
