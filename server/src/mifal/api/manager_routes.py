"""The board manager's problems and activity log (docs/manager.md). Read-only."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from ..runtime.manager import store
from ..schemas import ManagerEvent, ManagerProblem
from .deps import ctx_of, resolve_ctx

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])


@router.get("/manager/problems", response_model=list[ManagerProblem])
def problems(request: Request, state: str | None = None) -> list[ManagerProblem]:
    """Every recorded problem, newest first; `?state=open` narrows to one state. Works while the manager is off."""
    rows = store.list_problems(ctx_of(request).engine, state)
    return [ManagerProblem.model_validate(r, from_attributes=True) for r in rows]


@router.get("/manager/events", response_model=list[ManagerEvent])
def events(
    request: Request, limit: Annotated[int, Query(ge=1, le=store.MAX_EVENTS)] = store.DEFAULT_EVENTS,
) -> list[ManagerEvent]:
    """The activity log, newest first."""
    rows = store.list_events(ctx_of(request).engine, limit)
    return [ManagerEvent.model_validate(r, from_attributes=True) for r in rows]
