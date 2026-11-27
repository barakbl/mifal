"""Production verify under `/api/repos/{repo}/prod` (docs/prod.md). Deploy and rollback are not exposed here."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..prod import ProdBusy, ProdError, ProdService
from ..schemas import ProdActionResult, ProdDryRunRequest, ProdRelease, ProdRestoreRequest, ProdStatus
from .deps import ApiError, ctx_of, resolve_ctx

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

