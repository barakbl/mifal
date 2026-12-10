"""Sandboxes under `/api/repos/{repo}/sandboxes` (docs/sandbox.md)."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import deploy_manager, sandbox, sandbox_setup, sandbox_ssh
from .. import settings as settings_mod
from ..schemas import (
    SandboxApplyRequest, SandboxApplyResult, SandboxDefaultBody, SandboxProofJob, SandboxProofRequest,
    SandboxSetupChatRequest, SandboxSetupChatResponse, SandboxTestResult, SandboxView, SshAccessResult, SshConfigBlock,
    SshConfigWriteBody, SshPrereqResult, SshSpec,
)
from .deps import ApiError, ctx_of, resolve_ctx
from .runtime_routes import _runtime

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
    if isinstance(exc, sandbox_setup.SandboxExists):
        return ApiError(409, str(exc), "exists")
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


def _ssh_error(exc: sandbox_ssh.SshError) -> ApiError:
    if isinstance(exc, sandbox_ssh.SshExists):
        return ApiError(409, str(exc), "exists")
    return ApiError(422, str(exc), "invalid")


# Remote sandboxes (#638): the wizard checks a host before the sandbox exists, so these take the ssh spec, not a name.
# They never install or change anything on the host; the config block is written only with `confirm: true`.


@router.post("/ssh/access")
async def ssh_access(body: SshSpec, request: Request) -> SshAccessResult:
    red = sandbox.redactor(ctx_of(request).project)
    return await asyncio.to_thread(sandbox_ssh.check_access, body, red)


@router.post("/ssh/prerequisites")
async def ssh_prerequisites(body: SshSpec, request: Request) -> SshPrereqResult:
    red = sandbox.redactor(ctx_of(request).project)
    try:
        return await asyncio.to_thread(sandbox_ssh.check_prerequisites, body, red)
    except sandbox_ssh.SshError as exc:
        raise _ssh_error(exc) from exc


@router.post("/ssh/config-block")
async def ssh_config_block(body: SshSpec) -> SshConfigBlock:
    """The `Host` block that would be added to `~/.ssh/config`; nothing is written."""
    try:
        return await asyncio.to_thread(sandbox_ssh.preview_config_block, body)
    except sandbox_ssh.SshError as exc:
        raise _ssh_error(exc) from exc


@router.post("/ssh/config-block/write")
async def ssh_config_block_write(body: SshConfigWriteBody) -> SshConfigBlock:
    """Append the block to `~/.ssh/config`: 422 without `confirm: true`, 409 `exists` when the alias is there."""
    try:
        return await asyncio.to_thread(sandbox_ssh.write_config_block, body, body.confirm)
    except sandbox_ssh.SshError as exc:
        raise _ssh_error(exc) from exc


# the setup wizard: registered before `/{name}` so "setup" is not taken for a sandbox name


@router.post("/setup/chat")
async def setup_chat(body: SandboxSetupChatRequest, request: Request) -> SandboxSetupChatResponse:
    """The wizard's chat: explores the repo and (re)drafts the whole sandbox. Nothing is saved."""
    ctx = ctx_of(request)
    settings = settings_mod.load_settings(ctx.project)
    try:
        return await sandbox_setup.run_sandbox_setup_chat(ctx.project, settings, _runtime(request).ports.agents, body)
    except sandbox_setup.SandboxSetupError as exc:
        raise HTTPException(502, f"The wizard could not answer: {exc}") from exc


@router.post("/setup/proof")
async def setup_proof(body: SandboxProofRequest, request: Request) -> SandboxProofJob:
    """Start the proof of a draft (up, wait for the URL, smoke, down) in a temporary folder; poll the job."""
    ctx = ctx_of(request)
    try:
        return await asyncio.to_thread(sandbox_setup.start_proof, ctx, body.draft)
    except sandbox.SandboxError as exc:
        raise _error(exc) from exc


@router.get("/setup/proof/{job_id}")
async def get_setup_proof(job_id: str, request: Request) -> SandboxProofJob:
    job = await asyncio.to_thread(sandbox_setup.get_proof, ctx_of(request).project, job_id)
    if job is None:
        raise ApiError(404, "no such job", "not_found")
    return job


@router.post("/setup/apply")
async def setup_apply(body: SandboxApplyRequest, request: Request) -> SandboxApplyResult:
    """Write the confirmed draft as the sandbox (the server writes, never the agent)."""
    ctx = ctx_of(request)
    try:
        return await asyncio.to_thread(
            sandbox_setup.apply_setup, ctx.project, ctx.engine, body,
            lambda name: deploy_manager.sandbox_user(ctx.project, name),
        )
    except sandbox.SandboxError as exc:
        raise _error(exc) from exc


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
