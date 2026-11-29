"""Production verify under `/api/repos/{repo}/prod` (docs/prod.md). Deploy and rollback are not exposed here."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from fastapi.responses import FileResponse

from .. import settings as settings_mod
from .. import smoke_card
from ..home import load_global_settings
from ..prod import ProdBusy, ProdError, ProdService, _locks
from ..repo_base import base_branch_of
from ..prod_setup import ProdSetupError, ProdSetupExists, apply_setup, run_prod_setup_chat
from ..schemas import (
    ProdActionResult,
    ProdDryRunRequest,
    ProdRelease,
    ProdRestoreRequest,
    ProdSetupApplyRequest,
    ProdSetupApplyResult,
    ProdSetupChatRequest,
    ProdSetupChatResponse,
    ProdStatus,
    CreateIssueRequest,
    SmokeRunStarted,
    SmokeRunState,
    SmokeSetupResult,
    SmokeStatus,
)
from .deps import ApiError, ctx_of, get_hub, resolve_ctx
from .runtime_routes import _runtime
from .workflow_routes import create_ticket

router = APIRouter(prefix="/api/repos/{repo}/prod", dependencies=[Depends(resolve_ctx)])


def _service(request: Request) -> ProdService:
    return ProdService(ctx_of(request).project)


def _error(exc: ProdError) -> ApiError:
    return ApiError(409 if isinstance(exc, ProdBusy) else 422, str(exc), "busy" if isinstance(exc, ProdBusy) else "prod")


@router.get("")
async def get_prod(request: Request) -> ProdStatus:
    return await _service(request).status()


@router.get("/history")
def get_history(request: Request) -> list[ProdRelease]:
    return _service(request).history()


@router.post("/setup/chat")
async def setup_chat(body: ProdSetupChatRequest, request: Request) -> ProdSetupChatResponse:
    """The setup wizard's chat: explores the repo and explains each setting. Nothing is saved."""
    ctx = ctx_of(request)
    runtime = _runtime(request)
    settings = settings_mod.load_settings(ctx.project)
    try:
        return await run_prod_setup_chat(ctx.project, settings, runtime.ports.agents, body)
    except ProdSetupError as exc:
        raise HTTPException(502, f"The wizard could not answer: {exc}") from exc


@router.post("/setup/apply")
def setup_apply(body: ProdSetupApplyRequest, request: Request) -> ProdSetupApplyResult:
    """Write the confirmed settings as the production setup (the server writes, never the agent)."""
    try:
        return apply_setup(ctx_of(request).project, body)
    except ProdSetupExists as exc:
        raise ApiError(409, str(exc), "exists") from exc
    except ProdError as exc:
        raise _error(exc) from exc


@router.post("/dry-run")
async def dry_run(body: ProdDryRunRequest, request: Request) -> ProdActionResult:
    svc = _service(request)
    try:
        entry, result = await svc.deploy(body.sha, dry_run=True)
    except ProdError as exc:
        raise _error(exc) from exc
    return ProdActionResult(result=result, entry=entry)


@router.post("/restore")
async def restore(body: ProdRestoreRequest, request: Request) -> ProdActionResult:
    if body.confirm != body.release:
        raise ApiError(422, "type the release name to confirm the restore", "confirm")
    svc = _service(request)
    try:
        entry, result = await svc.restore_backup(body.release)
    except ProdError as exc:
        raise _error(exc) from exc
    return ProdActionResult(result=result, entry=entry)



# -- Smoke tests card (docs/smoke.md, "Getting a suite"; feature toggle `mifal-181-smoke-card`) ----------------

RunIdParam = Annotated[str, Path(pattern=r"^[0-9]{8}-[0-9]{6}(-[0-9a-f]{4})?$")]
_setup_locks: dict[str, asyncio.Lock] = {}


def _smoke_on(request: Request) -> None:
    if not load_global_settings(get_hub(request).home).smoke_card:
        raise HTTPException(404, "the smoke tests card is turned off (the smoke_card setting)")


def _branch(request: Request) -> str:
    runtime = _runtime(request)
    return base_branch_of(ctx_of(request).project, runtime.ports.github)


@router.get("/smoke")
def get_smoke(request: Request) -> SmokeStatus:
    _smoke_on(request)
    runtime = _runtime(request)
    return smoke_card.smoke_status(ctx_of(request).project, runtime, _branch(request), runtime.ports.github)


@router.post("/smoke/setup")
async def smoke_setup(request: Request) -> SmokeSetupResult:
    """Opens the "write the smoke suite" ticket in Ready (toggle `no`), unless one is already open."""
    _smoke_on(request)
    ctx = ctx_of(request)
    runtime = _runtime(request)
    async with _setup_locks.setdefault(str(ctx.project.root), asyncio.Lock()):
        existing = await asyncio.to_thread(smoke_card.open_setup_ticket, runtime.ports.github)
        if existing is not None:
            return SmokeSetupResult(number=existing[0], url=existing[1], created=False)
        made = await create_ticket(
            ctx, CreateIssueRequest(title=smoke_card.SETUP_TITLE, body=smoke_card.SETUP_BODY, start=True, toggle="no"),
        )
    return SmokeSetupResult(number=made.number, url=made.url, created=True)


@router.post("/smoke/run", status_code=202)
async def smoke_run(request: Request) -> SmokeRunStarted:
    """Runs the suite against prod once, in the background (no toggle). One run at a time, never during a deploy."""
    _smoke_on(request)
    ctx = ctx_of(request)
    lock = _locks.get(str(ctx.project.root))
    try:
        run_id = smoke_card.start_run(
            ctx.project, _runtime(request), _branch(request), ctx.id, deploying=lock is not None and lock.locked(),
        )
    except smoke_card.SmokeBusy as exc:
        raise ApiError(409, str(exc), "busy") from exc
    except smoke_card.SmokeNotReady as exc:
        raise ApiError(422, str(exc), "not_ready") from exc
    return SmokeRunStarted(id=run_id)


@router.get("/smoke/runs/{run_id}")
def get_smoke_run(run_id: RunIdParam, request: Request) -> SmokeRunState:
    _smoke_on(request)
    state = smoke_card.read_run(ctx_of(request).project, run_id)
    if state is None:
        raise HTTPException(404, f"no smoke run {run_id}")
    return state


@router.get("/smoke/runs/{run_id}/files/{name:path}")
def get_smoke_run_file(run_id: RunIdParam, name: str, request: Request) -> FileResponse:
    """`smoke.json` and the artifacts (screenshot, trace, HAR) of a manual run."""
    from ..runtime.paths import ARTIFACT_MEDIA

    _smoke_on(request)
    path = smoke_card.run_file(ctx_of(request).project, run_id, name)
    if path is None:
        raise HTTPException(404, f"file {name!r} not found")
    return FileResponse(path, media_type=ARTIFACT_MEDIA.get(path.suffix, "application/json"), filename=path.name if path.suffix != ".png" else None)
