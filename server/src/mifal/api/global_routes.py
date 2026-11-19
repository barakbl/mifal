"""Global HTTP API: health, repo registry, filesystem helpers, global settings, machine doctor, SSE
(docs/multirepo.md §6)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import StreamingResponse

from .. import __version__, doctor as doctor_mod
from .. import home as home_mod
from .. import hub as hub_mod
from ..schemas import (
    AddRepoRequest,
    AddRepoResult,
    DoctorReport,
    GlobalSettings,
    Health,
    LastRepoRequest,
    PathCompletion,
    PathInspection,
    RepoList,
    RepoSummary,
    UpdateRepoRequest,
)
from .deps import RepoParam, get_hub
from .sse import SSE_HEADERS, event_stream

router = APIRouter(prefix="/api")


@router.get("/health")
def health() -> Health:
    return Health(version=__version__)


# -- registry ------------------------------------------------------------------------------------


@router.get("/repos")
def list_repos(request: Request) -> RepoList:
    return get_hub(request).summaries()


@router.post("/repos", status_code=201)
async def add_repo(body: AddRepoRequest, request: Request) -> AddRepoResult:
    return await get_hub(request).add(body)


@router.get("/repos/{repo}")
def get_repo(repo: RepoParam, request: Request) -> RepoSummary:
    return get_hub(request).summary(repo)


@router.patch("/repos/{repo}")
async def update_repo(repo: RepoParam, body: UpdateRepoRequest, request: Request) -> RepoSummary:
    return await get_hub(request).update(repo, body)


@router.delete("/repos/{repo}", status_code=204)
async def remove_repo(repo: RepoParam, request: Request) -> Response:
    await get_hub(request).remove(repo)
    return Response(status_code=204)


@router.put("/last-repo", status_code=204)
def put_last_repo(body: LastRepoRequest, request: Request) -> Response:
    get_hub(request).set_last_repo(body.id)
    return Response(status_code=204)


# -- filesystem ----------------------------------------------------------------------------------


@router.get("/fs/complete")
def fs_complete(prefix: Annotated[str, Query(max_length=4096)] = "") -> PathCompletion:
    return hub_mod.complete_path(prefix)


@router.get("/fs/inspect")
def fs_inspect(request: Request, path: Annotated[str, Query(min_length=1, max_length=4096)]) -> PathInspection:
    return hub_mod.inspect_path(path, get_hub(request))


# -- settings + doctor ---------------------------------------------------------------------------


@router.get("/settings")
def get_settings(request: Request) -> GlobalSettings:
    return home_mod.load_global_settings(get_hub(request).home)


@router.put("/settings")
async def put_settings(body: GlobalSettings, request: Request) -> GlobalSettings:  # on the loop: notify() wakes asyncio events
    hub = get_hub(request)
    saved = home_mod.save_global_settings(hub.home, body)
    hub.slots.notify()  # a larger global cap lets waiting repos start now, not on their next tick
    for ctx in hub.contexts():
        ctx.bus.runtime()
    hub.bus.repos()
    return saved


@router.get("/doctor")
def get_doctor() -> DoctorReport:
    return doctor_mod.run_machine()


# -- live events ---------------------------------------------------------------------------------


@router.get("/events")
async def events(request: Request) -> StreamingResponse:
    stream = event_stream(get_hub(request).bus, request.is_disconnected, request.app.state.stopping)
    return StreamingResponse(stream, media_type="text/event-stream", headers=SSE_HEADERS)
