"""Repo-scoped agent and check endpoints under `/api/repos/{repo}` (docs/multirepo.md §6)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlmodel import Session

from .. import agents, checks
from ..db import Check
from ..schemas import AgentDetail, AgentSummary, CheckDetail, CheckSummary
from .deps import ctx_of, resolve_ctx

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])


def _session(request: Request):
    with Session(ctx_of(request).engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(_session)]


# -- agents --------------------------------------------------------------------------------------


@router.get("/agents")
def list_agents(request: Request) -> list[AgentSummary]:
    return agents.list_agents(ctx_of(request).project)


@router.get("/agents/{file:path}")
def get_agent(file: str, request: Request) -> AgentDetail:
    try:
        detail = agents.get_agent(ctx_of(request).project, file)
    except agents.InvalidAgentFile as exc:
        raise HTTPException(400, str(exc)) from exc
    if detail is None:
        raise HTTPException(404, f"agent {file!r} not found")
    return detail


# -- checks --------------------------------------------------------------------------------------


@router.get("/checks")
def list_checks(request: Request, session: SessionDep) -> list[CheckSummary]:
    return [checks.to_summary(c) for c in checks.scan_checks(ctx_of(request).project, session)]


@router.get("/checks/{check_id}")
def get_check(check_id: int, request: Request, session: SessionDep) -> CheckDetail:
    project = ctx_of(request).project
    checks.scan_checks(project, session)
    row = session.get(Check, check_id)
    if row is None:
        raise HTTPException(404, f"check {check_id} not found")
    return checks.to_detail(project, row)
