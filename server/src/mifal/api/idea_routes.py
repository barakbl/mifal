"""Ideas of a repo: list and search, capture one, add a note, change maturity, status and tags. Stored in the repo's
own database; nothing goes to GitHub."""

from __future__ import annotations

import base64
import binascii
import json
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi import Path as PathParam
from fastapi.responses import FileResponse
from sqlmodel import Session, col, select

from .. import ideas
from ..db import IdeaBriefVersionRow, IdeaFileRow, IdeaLinkRow, IdeaNoteRow, IdeaRow, utcnow
from ..schemas import (
    AddNote, BriefSave, BriefVersion, BriefVersions, CloseIdea, IdeaCreated, IdeaFile, IdeaLink, IdeaList, IdeaNote, IdeaPatch,
    IdeaView, LinkIn, NewIdea, SketchOps, SketchSave, SketchView,
)
from .deps import ApiError, ctx_of, resolve_ctx

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])

IdeaParam = Annotated[int, PathParam(ge=1)]


def _iso(dt) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _file_view(f: IdeaFileRow) -> IdeaFile:
    return IdeaFile(id=f.id or 0, name=f.name, mime=f.mime, size=f.size, is_image=f.mime in ideas.IMAGE_MIMES, created_at=_iso(f.created_at))


def _detail(s: Session, row: IdeaRow, versions: int | None = None) -> IdeaView:
    """The idea with everything the detail page shows: notes, files, links, ticket state and cost."""
    assert row.id is not None
    notes = ideas.notes_of(s, row.id)
    view = _view(row, notes, ideas.brief_versions_of(s, row.id) if versions is None else versions)
    view.ticket_state = ideas.ticket_state(s, row.ticket_number)  # type: ignore[assignment]
    view.ticket_closed_unmerged = row.maturity == "in_work" and view.ticket_state == "closed"
    view.files = [_file_view(f) for f in ideas.files_of(s, row.id)]
    view.links = [IdeaLink(id=ln.id or 0, kind=ln.kind, target=ln.target, label=ln.label) for ln in ideas.links_of(s, row.id)]  # type: ignore[arg-type]
    return view


def _view(row: IdeaRow, notes: list[IdeaNoteRow], versions: int = 0) -> IdeaView:
    assert row.id is not None
    return IdeaView(
        id=row.id, title=row.title, maturity=row.maturity, status=row.status,  # type: ignore[arg-type]
        tags=ideas.tags_of(row), source_kind=row.source_kind, source_detail=row.source_detail,  # type: ignore[arg-type]
        brief=row.brief, brief_versions=versions, ticket_number=row.ticket_number, closed_reason=row.closed_reason,
        ready_suggested=ideas.suggests_ready(row, len(notes)), ticket_numbers=ideas.ticket_numbers_of(row),
        total_cost_usd=round(row.cost_usd, 4), has_sketch=bool(row.sketch_json), created_at=_iso(row.created_at), updated_at=_iso(row.updated_at),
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
        return _detail(s, _get(s, idea_id))


@router.post("/ideas/{idea_id}/notes", status_code=201, response_model=IdeaView)
def add_note(idea_id: IdeaParam, body: AddNote, request: Request) -> IdeaView:
    if not body.text.strip():
        raise ApiError(422, "write something first: a note needs at least one word", "blank_text")
    with Session(ctx_of(request).engine) as s:
        row = _get(s, idea_id)
        ideas.add_note(s, row, body.text, body.via)
        return _detail(s, row)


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
        return _detail(s, row)


@router.delete("/ideas/{idea_id}", status_code=204)
def delete_idea(idea_id: IdeaParam, request: Request) -> Response:
    """Permanent: the idea, its notes and its brief versions go. The short undo lives in the page, which waits before it calls this."""
    with Session(ctx_of(request).engine) as s:
        row = _get(s, idea_id)
        for n in ideas.notes_of(s, idea_id):
            s.delete(n)
        for v in s.exec(select(IdeaBriefVersionRow).where(IdeaBriefVersionRow.idea_id == idea_id)):
            s.delete(v)
        for f in ideas.files_of(s, idea_id):
            s.delete(f)
        for ln in ideas.links_of(s, idea_id):
            s.delete(ln)
        s.delete(row)
        s.commit()
    ideas.drop_idea_files(ctx_of(request).project, idea_id)
    ideas.drop_ops(ctx_of(request).project, idea_id)
    return Response(status_code=204)


# -- the brief ------------------------------------------------------------------------------------


@router.get("/ideas/{idea_id}/brief/versions", response_model=BriefVersions)
def brief_versions(idea_id: IdeaParam, request: Request) -> BriefVersions:
    with Session(ctx_of(request).engine) as s:
        _get(s, idea_id)
        return BriefVersions(versions=[BriefVersion(version=v.version, text=v.text, by=v.by, created_at=_iso(v.created_at)) for v in ideas.brief_versions(s, idea_id)])


@router.put("/ideas/{idea_id}/brief", response_model=IdeaView)
def put_brief(idea_id: IdeaParam, body: BriefSave, request: Request) -> IdeaView:
    """Save the brief as a new version. The same text again makes no version."""
    with Session(ctx_of(request).engine) as s:
        row = _get(s, idea_id)
        ideas.save_brief(s, row, body.text, body.by)
        return _detail(s, row)


@router.post("/ideas/{idea_id}/brief/restore/{version}", response_model=IdeaView)
def restore_brief(idea_id: IdeaParam, version: Annotated[int, PathParam(ge=1)], request: Request) -> IdeaView:
    with Session(ctx_of(request).engine) as s:
        row = _get(s, idea_id)
        try:
            ideas.restore_version(s, row, version)
        except KeyError:
            raise ApiError(404, f"idea #{idea_id} has no brief version {version}", "not_found") from None
        return _detail(s, row)


# -- close, reopen --------------------------------------------------------------------------------


@router.post("/ideas/{idea_id}/close", response_model=IdeaView)
def close_idea(idea_id: IdeaParam, body: CloseIdea, request: Request) -> IdeaView:
    with Session(ctx_of(request).engine) as s:
        row = _get(s, idea_id)
        ideas.close_idea(s, row, body.reason)
        return _detail(s, row)


@router.post("/ideas/{idea_id}/reopen", response_model=IdeaView)
def reopen_idea(idea_id: IdeaParam, request: Request) -> IdeaView:
    with Session(ctx_of(request).engine) as s:
        row = _get(s, idea_id)
        # Only a Closed idea reopens; the one other case is an In work idea whose ticket was closed without a merge.
        if row.maturity != "closed" and not (row.maturity == "in_work" and ideas.ticket_state(s, row.ticket_number) == "closed"):
            raise ApiError(409, f"idea #{idea_id} is not closed. next: mifal idea close {idea_id} first, or leave it as it is", "not_closed")
        ideas.reopen_idea(s, row)
        return _detail(s, row)


# -- files ----------------------------------------------------------------------------------------


@router.post("/ideas/{idea_id}/files", status_code=201, response_model=IdeaFile)
async def upload_file(idea_id: IdeaParam, request: Request, name: str = Query(min_length=1, max_length=300)) -> IdeaFile:
    """The raw bytes are the body (the file name in `name`, the type in Content-Type). Over the limit: 413."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > ideas.MAX_FILE_BYTES:
        raise ApiError(413, ideas.too_large_message(int(declared)), "file_too_large")
    data = b""
    async for chunk in request.stream():
        data += chunk
        if len(data) > ideas.MAX_FILE_BYTES:
            raise ApiError(413, ideas.too_large_message(len(data)), "file_too_large")
    if not data:
        raise ApiError(422, "the file is empty. next: pick another file", "empty_file")
    ctx = ctx_of(request)
    with Session(ctx.engine) as s:
        row = _get(s, idea_id)
        rec = ideas.save_file(ctx.project, s, row, name, request.headers.get("content-type", ""), data)
        return _file_view(rec)


def _file_of(s: Session, idea_id: int, file_id: int) -> IdeaFileRow:
    rec = s.get(IdeaFileRow, file_id)
    if rec is None or rec.idea_id != idea_id:
        raise ApiError(404, f"idea #{idea_id} has no file {file_id}", "not_found")
    return rec


@router.get("/ideas/{idea_id}/files/{file_id}")
def get_file(idea_id: IdeaParam, file_id: Annotated[int, PathParam(ge=1)], request: Request) -> FileResponse:
    """An image is shown inline; everything else downloads. `nosniff` either way, so a file never runs as a page."""
    ctx = ctx_of(request)
    with Session(ctx.engine) as s:
        _get(s, idea_id)
        rec = _file_of(s, idea_id, file_id)
        path = ideas.file_path(ctx.project, rec)
        if not path.is_file():
            raise ApiError(404, f"the file {rec.name} is missing on disk", "not_found")
        inline = rec.mime in ideas.IMAGE_MIMES
        return FileResponse(
            path, media_type=rec.mime if inline else "application/octet-stream",
            filename=None if inline else rec.name,
            headers={"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox"},
        )


@router.delete("/ideas/{idea_id}/files/{file_id}", status_code=204)
def delete_file(idea_id: IdeaParam, file_id: Annotated[int, PathParam(ge=1)], request: Request) -> Response:
    ctx = ctx_of(request)
    with Session(ctx.engine) as s:
        _get(s, idea_id)
        ideas.remove_file(ctx.project, s, _file_of(s, idea_id, file_id))
    return Response(status_code=204)


# -- links ----------------------------------------------------------------------------------------


@router.post("/ideas/{idea_id}/links", status_code=201, response_model=IdeaView)
def add_link(idea_id: IdeaParam, body: LinkIn, request: Request) -> IdeaView:
    with Session(ctx_of(request).engine) as s:
        row = _get(s, idea_id)
        try:
            target = ideas.check_link(s, body.kind, body.target)
        except ValueError as e:
            raise ApiError(422, f"{e}. next: check the link and try again", "bad_link") from None
        if body.kind == "idea" and int(target) == idea_id:
            raise ApiError(422, "an idea cannot link to itself. next: pick another idea", "bad_link")
        if any(ln.kind == body.kind and ln.target == target for ln in ideas.links_of(s, idea_id)):
            return _detail(s, row)
        s.add(IdeaLinkRow(idea_id=idea_id, kind=body.kind, target=target, label=body.label.strip()))
        row.updated_at = utcnow()
        s.add(row)
        s.commit()
        return _detail(s, row)


@router.delete("/ideas/{idea_id}/links/{link_id}", status_code=204)
def delete_link(idea_id: IdeaParam, link_id: Annotated[int, PathParam(ge=1)], request: Request) -> Response:
    with Session(ctx_of(request).engine) as s:
        _get(s, idea_id)
        ln = s.get(IdeaLinkRow, link_id)
        if ln is None or ln.idea_id != idea_id:
            raise ApiError(404, f"idea #{idea_id} has no link {link_id}", "not_found")
        s.delete(ln)
        s.commit()
    return Response(status_code=204)


# -- the sketch -----------------------------------------------------------------------------------


def _sketch(row: IdeaRow, ctx) -> SketchView:
    assert row.id is not None
    try:
        scene = json.loads(row.sketch_json or "[]")
    except json.JSONDecodeError:
        scene = []
    ops = ideas.current_ops(ctx.project, row.id)
    return SketchView(
        scene=scene if isinstance(scene, list) else [], has_png=ideas.sketch_png_path(ctx.project, row.id).is_file(),
        drawing=ops["drawing"], ops_id=ops["id"], ops=ops["ops"],
    )


@router.get("/ideas/{idea_id}/sketch", response_model=SketchView)
def get_sketch(idea_id: IdeaParam, request: Request) -> SketchView:
    ctx = ctx_of(request)
    with Session(ctx.engine) as s:
        return _sketch(_get(s, idea_id), ctx)


@router.put("/ideas/{idea_id}/sketch", response_model=SketchView)
def put_sketch(idea_id: IdeaParam, body: SketchSave, request: Request) -> SketchView:
    """The scene (Excalidraw elements) and, when given, a PNG thumbnail. An empty scene removes the sketch."""
    ctx = ctx_of(request)
    with Session(ctx.engine) as s:
        row = _get(s, idea_id)
        png = ideas.sketch_png_path(ctx.project, idea_id)
        row.sketch_json = json.dumps(body.scene) if body.scene else ""
        if not body.scene:
            png.unlink(missing_ok=True)
        elif body.png_b64:
            try:
                data = base64.b64decode(body.png_b64, validate=True)
            except (binascii.Error, ValueError):
                raise ApiError(422, "the sketch picture is not valid base64. next: draw again", "bad_png") from None
            png.parent.mkdir(parents=True, exist_ok=True)
            png.write_bytes(data)
        row.updated_at = utcnow()
        s.add(row)
        s.commit()
        return _sketch(row, ctx)


@router.get("/ideas/{idea_id}/sketch.png")
def get_sketch_png(idea_id: IdeaParam, request: Request) -> FileResponse:
    ctx = ctx_of(request)
    with Session(ctx.engine) as s:
        _get(s, idea_id)
    path = ideas.sketch_png_path(ctx.project, idea_id)
    if not path.is_file():
        raise ApiError(404, f"idea #{idea_id} has no sketch picture", "not_found")
    return FileResponse(path, media_type="image/png", headers={"X-Content-Type-Options": "nosniff"})


@router.post("/ideas/{idea_id}/sketch/ops", response_model=SketchView)
def post_sketch_ops(idea_id: IdeaParam, body: SketchOps, request: Request) -> SketchView:
    """Queue shapes for the whiteboard to draw (the next batch gets the next `ops_id`). The model call that makes
    them is the chat's (#1145); `drawing=false` with no ops stops the "is drawing" state."""
    ctx = ctx_of(request)
    with Session(ctx.engine) as s:
        row = _get(s, idea_id)
        ideas.queue_ops(ctx.project, idea_id, [o.model_dump(by_alias=True, exclude_none=True) for o in body.ops], body.drawing)
        return _sketch(row, ctx)
