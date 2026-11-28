"""Production verify under `/api/repos/{repo}/prod` (docs/prod.md). Deploy and rollback are not exposed here."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import settings as settings_mod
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

