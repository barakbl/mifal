"""Safety net under `/api` (docs/safety-net.md): start, state, survey retry and approval."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi import Path as PathParam

from ..net_service import NetError, NetService
from ..schemas import ApproveNetRequest, NetView, StartNetRequest
from .deps import ApiError, ctx_of, resolve_ctx

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])

IssueParam = Annotated[int, PathParam(ge=1)]


def _service(request: Request) -> NetService:
    runtime = ctx_of(request).runtime
    if runtime is None:
        raise HTTPException(503, "the runtime is disabled")
    github = runtime.ports.github
    if github is None:
        raise HTTPException(503, "no GitHub repo is resolved")
    return NetService(ctx_of(request).project, github)


def _error(exc: NetError) -> ApiError:
    return ApiError(exc.status, exc.detail, exc.reason, **exc.extra)


@router.post("/net")
def start_net(body: StartNetRequest, request: Request) -> NetView:
    try:
        return _service(request).start(body)
    except NetError as exc:
        raise _error(exc) from exc


@router.get("/net")
def list_nets(request: Request) -> list[NetView]:
    try:
        return _service(request).list()
    except NetError as exc:
        raise _error(exc) from exc


@router.get("/net/{issue}")
def get_net(issue: IssueParam, request: Request) -> NetView:
    try:
        return _service(request).get(issue)
    except NetError as exc:
        raise _error(exc) from exc


@router.post("/net/{issue}/survey/retry")
def retry_survey(issue: IssueParam, request: Request) -> NetView:
    try:
        return _service(request).retry(issue)
    except NetError as exc:
        raise _error(exc) from exc


@router.post("/net/{issue}/approve")
def approve_net(issue: IssueParam, body: ApproveNetRequest, request: Request) -> NetView:
    try:
        return _service(request).approve(issue, body)
    except NetError as exc:
        raise _error(exc) from exc


@router.post("/net/{issue}/close")
def close_net(issue: IssueParam, request: Request) -> NetView:
    try:
        return _service(request).close(issue)
    except NetError as exc:
        raise _error(exc) from exc
