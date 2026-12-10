"""Sandboxes under `/api/repos/{repo}/sandboxes` (docs/sandbox.md)."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request

from .. import deploy_manager, sandbox
from ..schemas import SandboxDefaultBody, SandboxTestResult, SandboxView
from .deps import ApiError, ctx_of, resolve_ctx

router = APIRouter(prefix="/api/repos/{repo}/sandboxes", dependencies=[Depends(resolve_ctx)])


def _views(request: Request) -> list[SandboxView]:
    ctx = ctx_of(request)
    sandbox.ensure_excluded(ctx.project)
    return deploy_manager.sandbox_views(ctx)


def _error(exc: sandbox.SandboxError) -> ApiError:
    if isinstance(exc, sandbox.SandboxNotFound):
        return ApiError(404, "no such sandbox", "not_found")
    if isinstance(exc, sandbox.SandboxBusy):
        return ApiError(409, str(exc), "busy")
    return ApiError(422, str(exc), "invalid")


@router.get("")
async def list_sandboxes(request: Request) -> list[SandboxView]:
    return await asyncio.to_thread(_views, request)


@router.put("/default")
async def put_default(body: SandboxDefaultBody, request: Request) -> list[SandboxView]:
    ctx = ctx_of(request)
    try:
        await asyncio.to_thread(sandbox.set_default, ctx.project, ctx.engine, body.name)
    except sandbox.SandboxError as exc:
        raise _error(exc) from exc
    return await asyncio.to_thread(_views, request)


@router.get("/{name}")
async def get_sandbox(name: str, request: Request) -> SandboxView:
    found = next((v for v in await asyncio.to_thread(_views, request) if v.name == name), None)
    if found is None:
        raise ApiError(404, "no such sandbox", "not_found")
    return found


@router.delete("/{name}")
async def delete_sandbox(name: str, request: Request) -> dict[str, str]:
    ctx = ctx_of(request)
    try:
        await asyncio.to_thread(
            sandbox.delete, ctx.project, name, lambda: deploy_manager.sandbox_user(ctx.project, name),
        )
    except sandbox.SandboxError as exc:
        raise _error(exc) from exc
    return {"deleted": name}


@router.post("/{name}/test")
async def test_sandbox(name: str, request: Request) -> SandboxTestResult:
    """Up on the default branch head, wait for ready, down. 409 while another job holds the sandbox."""
    ctx = ctx_of(request)
    if name not in sandbox.names(ctx.project):
        raise ApiError(404, "no such sandbox", "not_found")
    try:
        return await asyncio.to_thread(sandbox.test, ctx, name)
    except sandbox.SandboxError as exc:
        raise _error(exc) from exc
