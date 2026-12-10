"""The Deploy manager under `/api/repos/{repo}/deploy` (docs/prod.md "Deploy manager")."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request

from .. import deploy_manager, deployment_agent
from ..run_chat import RunChatError
from ..schemas import (
    DeployAgentRequest, DeployAgentResult, DeployChatRequest, DeployChatResponse, DeployedCommit, DeployJob, DeployManagerView,
    DeployRelease, DeployRollbackRequest, DeployStartRequest,
)
from .deps import ApiError, ctx_of, get_hub, resolve_ctx

router = APIRouter(prefix="/api/repos/{repo}/deploy", dependencies=[Depends(resolve_ctx)])


def _error(exc: deploy_manager.DeployError) -> ApiError:
    return ApiError(exc.status, str(exc), exc.reason)


@router.get("")
async def get_view(request: Request, refresh: bool = False) -> DeployManagerView:
    return await asyncio.to_thread(deploy_manager.view, ctx_of(request), refresh)


@router.get("/release/{sha}")
async def get_release(sha: str, request: Request) -> DeployRelease:
    try:
        return await asyncio.to_thread(deploy_manager.describe, ctx_of(request), sha)
    except deploy_manager.DeployError as exc:
        raise _error(exc) from exc


async def _start(kind: str, body: DeployStartRequest, request: Request) -> DeployJob:
    hub = get_hub(request)
    try:
        return await asyncio.to_thread(
            deploy_manager.start, ctx_of(request), kind, body.sha, hub.chat.notify_text, body.exclude, body.confirm,
            body.sandbox,
        )
    except deploy_manager.DeployError as exc:
        raise _error(exc) from exc


@router.post("/agent")
async def run_agent(body: DeployAgentRequest, request: Request) -> DeployAgentResult:
    """One task of the deployment-agent (read-only analysis; it never deploys)."""
    try:
        return await deployment_agent.run_task(ctx_of(request), body)
    except deploy_manager.DeployError as exc:
        raise _error(exc) from exc
    except RunChatError as exc:
        raise ApiError(502, str(exc), "agent_failed") from exc


@router.post("/chat")
async def chat(body: DeployChatRequest, request: Request) -> DeployChatResponse:
    """The chat with the deployment-agent about one pending deployment."""
    try:
        return await deployment_agent.run_chat(ctx_of(request), body)
    except deploy_manager.DeployError as exc:
        raise _error(exc) from exc
    except RunChatError as exc:
        raise ApiError(502, str(exc), "agent_failed") from exc


@router.post("/verify", status_code=202)
async def start_verify(body: DeployStartRequest, request: Request) -> DeployJob:
    return await _start("verify", body, request)


@router.post("/deploy", status_code=202)
async def start_deploy(body: DeployStartRequest, request: Request) -> DeployJob:
    return await _start("deploy", body, request)


@router.post("/mark")
async def mark_deployed(body: DeployStartRequest, request: Request) -> DeployedCommit:
    """Record a commit as deployed without deploying it (the page asks "Are you sure?" first)."""
    try:
        return await asyncio.to_thread(deploy_manager.mark_deployed, ctx_of(request), body.sha, body.exclude, body.confirm)
    except deploy_manager.DeployError as exc:
        raise _error(exc) from exc


@router.get("/jobs/{job_id}")
async def get_job(job_id: str, request: Request) -> DeployJob:
    job = await asyncio.to_thread(deploy_manager.get_job, ctx_of(request).project, job_id)
    if job is None:
        raise ApiError(404, "no such job", "not_found")
    return job


@router.post("/rollback")
async def rollback(body: DeployRollbackRequest, request: Request) -> DeployJob:
    try:
        return await deploy_manager.rollback(ctx_of(request), body.job, body.confirm)
    except deploy_manager.DeployError as exc:
        raise _error(exc) from exc
