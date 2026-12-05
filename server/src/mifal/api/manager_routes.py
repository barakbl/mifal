"""The board manager's problems and activity log, and the owner's choice on a suggestion (docs/manager.md)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Depends, Query, Request

from ..db import ManagerEventRow
from ..runtime.manager import apply, catalog as manager_catalog, store
from ..schemas import ManagerActionResult, ManagerApplyRequest, ManagerCatalogEntry, ManagerEvent, ManagerPauseRequest, ManagerProblem, ManagerStatus
from ..settings import load_manager, load_repo_settings, save_repo_settings
from .deps import ApiError, ctx_of, resolve_ctx

if TYPE_CHECKING:
    from ..hub import RepoContext

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])


global_router = APIRouter(prefix="/api/manager")


@global_router.get("/catalog", response_model=list[ManagerCatalogEntry])
def catalog() -> list[ManagerCatalogEntry]:
    """Every action the manager can take: group, one-line description, undo note, default level, risky or not (the
    settings page). The same for every repo."""
    return manager_catalog.catalog()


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
    return [_event(r) for r in rows]


def _event(row: ManagerEventRow) -> ManagerEvent:
    return ManagerEvent(
        id=row.id or 0, at=row.at, kind=row.kind, problem_key=row.problem_key, ticket=row.ticket, text=row.text,
        link=row.link, data=store.data_of(row),
    )


@router.post("/manager/problems/{key}/apply", response_model=ManagerActionResult)
async def apply_option(key: str, body: ManagerApplyRequest, request: Request) -> ManagerActionResult:
    """Run the manager's option `body.option` of a problem that waits for the owner. 404 unknown problem; 409 when it
    no longer waits, the option does not exist or the run state does not allow the action."""
    try:
        message = await apply.apply_option(ctx_of(request), key, body.option)
    except apply.ApplyError as exc:
        raise ApiError(exc.status, exc.message, "manager_apply") from exc
    return ManagerActionResult(message=message)


@router.post("/manager/problems/{key}/dismiss", response_model=ManagerActionResult)
def dismiss(key: str, request: Request) -> ManagerActionResult:
    """Ignore the problem for this cause: the manager stops suggesting. A new cause has a new key."""
    try:
        message = apply.dismiss(ctx_of(request), key)
    except apply.ApplyError as exc:
        raise ApiError(exc.status, exc.message, "manager_dismiss") from exc
    return ManagerActionResult(message=message)


@router.post("/manager/events/{event_id}/undo", response_model=ManagerActionResult)
async def undo(event_id: int, request: Request) -> ManagerActionResult:
    """Take back an action the manager (or the owner's click) applied. 404 unknown event; 409 when it has no Undo, was
    undone already, or the state no longer allows it."""
    try:
        message = await apply.undo_event(ctx_of(request), event_id)
    except apply.ApplyError as exc:
        raise ApiError(exc.status, exc.message, "manager_undo") from exc
    return ManagerActionResult(message=message)


def _status(ctx: RepoContext) -> ManagerStatus:
    manager = load_manager(ctx.project)
    return ManagerStatus(
        enabled=manager.enabled, paused=manager.paused, waiting=len(store.list_problems(ctx.engine, "waiting_owner")),
    )


@router.get("/manager/status", response_model=ManagerStatus)
def status(request: Request) -> ManagerStatus:
    """What the board toolbar shows: is the manager on (the repo's setting, else the global one), is it paused, and how
    many problems wait for the owner."""
    return _status(ctx_of(request))


@router.put("/manager/pause", response_model=ManagerStatus)
def pause(body: ManagerPauseRequest, request: Request) -> ManagerStatus:
    """Pause (or resume) the manager: while paused it only suggests. Works while it is off. Writes the repo's override."""
    ctx = ctx_of(request)
    settings = load_repo_settings(ctx.project)
    manager = settings.manager.model_copy(update={"paused": body.paused})
    save_repo_settings(ctx.project, settings.model_copy(update={"manager": manager}))
    ctx.bus.board()
    return _status(ctx)
