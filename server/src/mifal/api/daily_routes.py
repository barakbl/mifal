"""The daily stand-up of a repo (docs/daily.md): preview, start, join, post, end, list, get, the resumable event
stream, the summary retry and the one-tap action items."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi import Path as PathParam
from fastapi.responses import StreamingResponse
from pydantic import ValidationError

from ..runtime import daily_facts, daily_store
from ..runtime.daily import DailyError, DailyService
from ..runtime.engine import Runtime
from ..schemas import (
    CreateIssueRequest, DailyEntry, DailyItem, DailyItemRequest, DailyList, DailyMessageRequest, DailyPreview, DailyState,
    DailyUserRequest, DailyView, StartDailyRequest,
)
from ..util import iso
from .deps import ApiError, ctx_of, resolve_ctx
from .sse import SSE_HEADERS, TICK_S, _server_exiting
from .workflow_routes import create_ticket

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])

DailyId = Annotated[int, PathParam(ge=1)]
#: the stream's own heartbeat (seconds) while a daily is quiet
HEARTBEAT_S = 15.0


def _svc(request: Request) -> DailyService:
    runtime = ctx_of(request).runtime
    if not isinstance(runtime, Runtime):
        raise ApiError(503, "the runtime is disabled")
    return runtime.daily


def _error(exc: DailyError) -> ApiError:
    return ApiError(exc.status, exc.detail, exc.reason, **exc.extra)


def _view(svc: DailyService, daily_id: int) -> DailyView:
    view = svc.view(daily_id)
    if view is None:
        raise ApiError(404, f"No daily {daily_id}", "not_found")
    return view


@router.get("/dailies/preview", response_model=DailyPreview)
async def preview(request: Request) -> DailyPreview:
    svc = _svc(request)
    row = svc.running()
    running = daily_store.summary_of(row) if row is not None else None
    recap = await asyncio.to_thread(svc.recap_at, iso(svc.clock.now()))
    participants = daily_facts.participants(svc.rt, recap)
    blocked = (
        "daily_running" if running is not None else "usage_limit" if svc.rt.usage_limit.active()
        else None if participants or recap.happened() else "no_participants"
    )
    return DailyPreview(participants=participants, running=running, blocked=blocked, recap=recap)


@router.post("/dailies", response_model=DailyView, status_code=201)
async def start(request: Request, body: StartDailyRequest) -> DailyView:
    svc = _svc(request)
    try:
        daily_id = svc.start(body.user_id, body.name)
    except DailyError as exc:
        raise _error(exc) from exc
    return _view(svc, daily_id)


@router.get("/dailies", response_model=DailyList)
async def history(request: Request, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)) -> DailyList:
    rows, total = daily_store.list_page(_svc(request).rt.engine, limit, offset)
    return DailyList(items=[daily_store.summary_of(r) for r in rows], total=total, limit=limit, offset=offset)


@router.get("/dailies/{daily_id}", response_model=DailyView)
async def get_daily(request: Request, daily_id: DailyId) -> DailyView:
    return _view(_svc(request), daily_id)


def _frame(event: dict[str, object], entry_id: int | None = None) -> str:
    head = f"id: {entry_id}\n" if entry_id is not None else ""
    return f"{head}data: {json.dumps(event, separators=(',', ':'))}\n\n"


def _state_frame(state: DailyState) -> str:
    return _frame({"type": "state", **state.model_dump(mode="json")})


async def _events(
    request: Request, svc: DailyService, daily_id: int, after: int, user_id: str | None,
) -> AsyncIterator[str]:
    """Replay the entries after the cursor, then follow the daily live; close after its final state."""
    stopping: asyncio.Event = request.app.state.stopping
    svc.stream_opened(daily_id, user_id)
    cursor = after
    last_state: str | None = None
    loop = asyncio.get_running_loop()
    last_sent = loop.time()
    try:
        yield ": connected\n\n"
        while not stopping.is_set() and not _server_exiting.is_set():
            live = svc.live(daily_id)
            woken = live.changed if live is not None else None  # taken before the reads: a change after them is not lost
            state = svc.state(daily_id)  # read before the entries: a final status has all its entries
            if state is None:
                return
            entries: list[DailyEntry] = daily_store.entries_after(svc.rt.engine, daily_id, cursor)
            for entry in entries:
                cursor = entry.id
                last_sent = loop.time()
                yield _frame({"type": "entry", "entry": entry.model_dump(mode="json")}, entry.id)
            frame = _state_frame(state)
            if frame != last_state:
                last_state, last_sent = frame, loop.time()
                yield frame
            if state.status in ("summary_failed", "done", "interrupted"):
                return
            try:
                if woken is not None:
                    await asyncio.wait_for(woken.wait(), timeout=TICK_S)
                else:
                    await asyncio.wait_for(stopping.wait(), timeout=TICK_S)
            except asyncio.TimeoutError:
                if await request.is_disconnected():
                    return
                if loop.time() - last_sent >= HEARTBEAT_S:
                    last_sent = loop.time()
                    yield ": ping\n\n"
    finally:
        svc.stream_closed(daily_id, user_id)


@router.get("/dailies/{daily_id}/events")
async def events(
    request: Request, daily_id: DailyId, after: int | None = Query(None, ge=0),
    user_id: str | None = Query(None, max_length=80), last_event_id: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    svc = _svc(request)
    if svc.state(daily_id) is None:
        raise ApiError(404, f"No daily {daily_id}", "not_found")
    cursor = after if after is not None else int(last_event_id) if last_event_id and last_event_id.isdigit() else 0
    return StreamingResponse(_events(request, svc, daily_id, cursor, user_id), media_type="text/event-stream", headers=SSE_HEADERS)


@router.post("/dailies/{daily_id}/join", response_model=DailyView)
async def join(request: Request, daily_id: DailyId, body: DailyUserRequest) -> DailyView:
    svc = _svc(request)
    try:
        svc.join(daily_id, body.user_id, body.name)
    except DailyError as exc:
        raise _error(exc) from exc
    return _view(svc, daily_id)


@router.post("/dailies/{daily_id}/leave", response_model=DailyView)
async def leave(request: Request, daily_id: DailyId, body: DailyUserRequest) -> DailyView:
    svc = _svc(request)
    try:
        svc.leave(daily_id, body.user_id)
    except DailyError as exc:
        raise _error(exc) from exc
    return _view(svc, daily_id)


@router.post("/dailies/{daily_id}/messages", response_model=DailyEntry, status_code=201)
async def post_message(request: Request, daily_id: DailyId, body: DailyMessageRequest) -> DailyEntry:
    try:
        return _svc(request).post_message(daily_id, body.user_id, body.name, body.text)
    except DailyError as exc:
        raise _error(exc) from exc


@router.post("/dailies/{daily_id}/end", response_model=DailyView)
async def end(request: Request, daily_id: DailyId, body: DailyUserRequest) -> DailyView:
    svc = _svc(request)
    try:
        svc.end(daily_id, body.user_id)
    except DailyError as exc:
        raise _error(exc) from exc
    return _view(svc, daily_id)


@router.post("/dailies/{daily_id}/summary", response_model=DailyView, status_code=202)
async def retry_summary(request: Request, daily_id: DailyId) -> DailyView:
    svc = _svc(request)
    try:
        svc.retry_summary(daily_id)
    except DailyError as exc:
        raise _error(exc) from exc
    return _view(svc, daily_id)


_DECIDED = {"ticket": "ticket", "watch": "watch", "drop": "dropped"}


@router.post("/dailies/{daily_id}/items/{item_id}", response_model=DailyItem)
async def decide_item(request: Request, daily_id: DailyId, item_id: str, body: DailyItemRequest) -> DailyItem:
    """One tap per action item: create a ticket (on a board), keep it as a watch item, or drop it. The same tap again
    changes nothing (no second ticket); another action on a decided item is refused."""
    svc = _svc(request)
    async with svc.item_lock(daily_id):
        row = daily_store.get(svc.rt.engine, daily_id)
        if row is None:
            raise ApiError(404, f"No daily {daily_id}", "not_found")
        item = next((i for i in daily_store.items_of(row) if i.id == item_id), None)
        if item is None:
            raise ApiError(404, f"No action item {item_id}", "no_item")
        if item.status != "proposed":
            if item.status == _DECIDED[body.action]:
                return item
            raise ApiError(409, f"This action item is already decided ({item.status})", "already_decided", item_status=item.status)
        try:
            if body.action == "ticket":
                text = (body.body if body.body is not None else item.body).strip()
                footer = f"_Proposed by the daily of {row.started_at[:10]} (#{daily_id})._"
                req = CreateIssueRequest(
                    title=(body.title or item.title).strip(), body=f"{text}\n\n{footer}".strip(), workflow=body.board, start=False,
                )
                created = await create_ticket(ctx_of(request), req)
                return svc.decide_item(daily_id, item_id, status="ticket", ticket=created.number, board=created.workflow, url=created.url)
        except ValidationError as exc:
            raise ApiError(422, str(exc.errors()[0].get("msg", "invalid request")), "invalid") from exc
        return svc.decide_item(daily_id, item_id, status=_DECIDED[body.action])
