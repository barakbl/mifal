"""Production verify under `/api/repos/{repo}/prod` (docs/prod.md). Deploy and rollback are not exposed here."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse

from .. import settings as settings_mod
from .. import smoke_card
from .. import toggles_setup
from ..prod import ProdBusy, ProdError, ProdService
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
    SmokeCardView,
    SmokeRunView,
    TogglesSetupReveal,
    TogglesSetupRevealRequest,
    TogglesSetupView,
)
from .deps import ApiError, ctx_of, resolve_ctx
from .runtime_routes import _runtime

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



# -- Feature toggles card (docs/toggles.md "Adding toggle support to a service") ----------------


def _setup_error(exc: toggles_setup.SetupError) -> ApiError:
    return ApiError(exc.status, str(exc), "toggles_setup")


@router.get("/toggles-setup")
async def get_toggles_setup(request: Request) -> TogglesSetupView:
    return await asyncio.to_thread(toggles_setup.compute_state, toggles_setup.sources_of(ctx_of(request)))


@router.post("/toggles-setup")
async def start_toggles_setup(request: Request) -> TogglesSetupView:
    """The "Add feature toggle support" button: one setup ticket in Ready, tokens in `.env`, names in `prod.yaml`."""
    if _service(request).problems():
        raise ApiError(422, "production is not set up for this repo", "prod")
    try:
        return await toggles_setup.start(ctx_of(request))
    except toggles_setup.SetupError as exc:
        raise _setup_error(exc) from exc


@router.post("/toggles-setup/check")
async def check_toggles_setup(request: Request) -> TogglesSetupView:
    """"Check again": a fresh connection check now."""
    return await asyncio.to_thread(toggles_setup.compute_state, toggles_setup.sources_of(ctx_of(request)), True)


@router.post("/toggles-setup/reveal")
async def reveal_toggles_token(body: TogglesSetupRevealRequest, request: Request, response: Response) -> TogglesSetupReveal:
    """The copy button: the token value, once per click, only until the service is connected."""
    ctx = ctx_of(request)
    view = await asyncio.to_thread(toggles_setup.compute_state, toggles_setup.sources_of(ctx))
    if view.state == "connected":
        raise ApiError(409, "the service is connected: the tokens are no longer shown", "connected")
    try:
        name, value = toggles_setup.reveal(ctx.project, body.which)
    except toggles_setup.SetupError as exc:
        raise _setup_error(exc) from exc
    response.headers["Cache-Control"] = "no-store"
    return TogglesSetupReveal(name=name, value=value)


# -- Smoke tests card (docs/smoke.md "Getting a suite") ------------------------------------------


def _smoke_error(exc: toggles_setup.SetupError) -> ApiError:
    return ApiError(exc.status, str(exc), "smoke_card")


@router.get("/smoke")
async def get_smoke(request: Request) -> SmokeCardView:
    """What the default branch has under `smoke/`, plus the last run. Works while prod is not set up."""
    return await asyncio.to_thread(smoke_card.compute_view, toggles_setup.sources_of(ctx_of(request)))


@router.post("/smoke/setup")
async def start_smoke_setup(request: Request) -> SmokeCardView:
    """"Create smoke tests": one ticket in Ready (a second click while it is open creates nothing)."""
    try:
        return await smoke_card.start(ctx_of(request))
    except toggles_setup.SetupError as exc:
        raise _smoke_error(exc) from exc


@router.post("/smoke/run", status_code=202)
async def run_smoke_now(request: Request) -> SmokeRunView:
    """"Run smoke now": the suite against prod, in the background. Poll `GET smoke/runs/{id}`."""
    try:
        return await asyncio.to_thread(smoke_card.start_run, ctx_of(request))
    except toggles_setup.SetupError as exc:
        raise _smoke_error(exc) from exc


@router.get("/smoke/runs/{run_id}")
def get_smoke_run(run_id: str, request: Request) -> SmokeRunView:
    run = smoke_card.get_run(ctx_of(request).project, run_id)
    if run is None:
        raise HTTPException(404, "smoke run not found")
    return run


@router.get("/smoke/runs/{run_id}/files/{name:path}")
def get_smoke_run_file(run_id: str, name: str, request: Request) -> FileResponse:
    from ..runtime.paths import ARTIFACT_MEDIA

    path = smoke_card.run_file(ctx_of(request).project, run_id, name)
    if path is None:
        raise HTTPException(404, "file not found")
    media = ARTIFACT_MEDIA.get(path.suffix, "application/octet-stream")
    return FileResponse(path, media_type=media, filename=path.name if path.suffix != ".png" else None)
