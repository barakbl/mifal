"""Triage of new tickets (docs/triage.md): list, triage one, apply suggestions, undo one or a batch."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi import Path as PathParam

from .. import triage
from ..runtime.engine import MoveRefused
from ..schemas import (
    BulkApplyRequest, BulkApplyResult, CloseRequest, RepoLabels, TriageList, TriageRequest, TriageResult, UndoBatchRequest, UndoBatchResult,
)
from .deps import ApiError, ctx_of, get_hub, resolve_ctx
from .runtime_routes import _runtime

router = APIRouter(prefix="/api/repos/{repo}/triage", dependencies=[Depends(resolve_ctx)])
global_router = APIRouter(prefix="/api/triage")

NumberParam = Annotated[int, PathParam(ge=1)]


def _refused(exc: triage.TriageError) -> ApiError:
    return ApiError(exc.status, exc.detail, exc.reason)


@router.get("")
async def list_repo(
    request: Request, min_age_days: Annotated[float | None, Query(ge=0)] = None,
    max_age_days: Annotated[float | None, Query(ge=0)] = None,
) -> TriageList:
    ctx = ctx_of(request)
    rt = _runtime(request)
    return await asyncio.to_thread(
        triage.list_tickets, rt, ctx.id, min_age_days=min_age_days, max_age_days=max_age_days,
    )


# the fixed paths come before `/{number}`
@router.post("/apply")
async def apply(body: BulkApplyRequest, request: Request) -> BulkApplyResult:
    try:
        return await triage.apply_suggestions(_runtime(request), body.numbers, body.autonomy, body.ready, body.ok_texts)
    except MoveRefused as exc:  # another author's ticket needs the owner's OK first (409 author_confirm)
        raise ApiError(409, str(exc), exc.code, code=exc.code, **exc.extra) from exc


@router.get("/labels")
async def repo_labels(request: Request) -> RepoLabels:
    """The repo's GitHub labels (name, colour) for the label picker; never the `mifal:` ones."""
    try:
        return await triage.repo_labels(_runtime(request))
    except Exception as exc:  # noqa: BLE001 - the picker falls back to free text
        raise ApiError(502, f"Could not read the repo's labels: {exc}", "github_failed") from exc


@router.post("/undo-batch")
async def undo_batch(body: UndoBatchRequest, request: Request) -> UndoBatchResult:
    try:
        return await triage.undo_batch(_runtime(request), body.batch)
    except triage.TriageError as exc:
        raise _refused(exc) from exc


@router.post("/{number}")
async def triage_ticket(number: NumberParam, body: TriageRequest, request: Request) -> TriageResult:
    try:
        return await triage.triage_one(
            _runtime(request), number, body.board, body.priority, body.labels, autonomy=body.autonomy, ready=body.ready,
            ok_texts=body.ok_texts,
        )
    except triage.TriageError as exc:
        raise _refused(exc) from exc
    except MoveRefused as exc:  # another author's ticket needs the owner's OK first (409 author_confirm)
        raise ApiError(409, str(exc), exc.code, code=exc.code, **exc.extra) from exc


@router.post("/{number}/undo")
async def undo_ticket(number: NumberParam, request: Request) -> TriageResult:
    try:
        return await triage.undo_one(_runtime(request), number)
    except triage.TriageError as exc:
        raise _refused(exc) from exc


@router.post("/{number}/close")
async def close_ticket(number: NumberParam, body: CloseRequest, request: Request) -> TriageResult:
    try:
        return await triage.close_one(_runtime(request), number, body.reason, body.comment, body.duplicate_of)
    except triage.TriageError as exc:
        raise _refused(exc) from exc


@global_router.get("")
async def list_all(
    request: Request, repo: str | None = None, min_age_days: Annotated[float | None, Query(ge=0)] = None,
    max_age_days: Annotated[float | None, Query(ge=0)] = None,
) -> TriageList:
    """The tickets of every open repo (or of `repo`) in one list: counts add up, items oldest first, recent newest first."""
    hub = get_hub(request)
    if repo is not None:
        hub.get(repo)  # unknown repo -> 404 like every repo route
    out = TriageList(untriaged_count=0)
    now = None
    for ctx in hub.contexts():
        if ctx.runtime is None or (repo is not None and ctx.id != repo):
            continue
        now = ctx.runtime.triage_clock()
        one = await asyncio.to_thread(
            triage.list_tickets, ctx.runtime, ctx.id, min_age_days=min_age_days, max_age_days=max_age_days,
        )
        out.untriaged_count += one.untriaged_count
        out.items += one.items
        out.recent += one.recent
    out.items.sort(key=lambda t: (t.arrived_at, t.repo, t.number))
    if now is not None:
        out.recent = triage.keep_recent(out.recent, now)  # each repo sent its last ones: keep the last of them all
    return out
