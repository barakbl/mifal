"""The owner's decision on an orphaned stub (issue #651): turn it into a ticket, re-point it, or drop it."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from fastapi import Path as PathParam
from pydantic import BaseModel, Field

from ..runtime import stubs as stubs_mod
from ..schemas import ManagerActionResult
from .deps import ApiError, resolve_ctx
from .runtime_routes import _runtime

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])


class StubResolveRequest(BaseModel):
    action: Literal["ticket", "repoint", "drop"]
    #: `repoint`: the ticket to wait on
    ticket: int | None = Field(default=None, ge=1)
    #: `drop`: why the stand-in is acceptable; `ticket`: added to the follow-up's body
    note: str = Field(default="", max_length=2000)


@router.post("/stubs/{stub_id}/resolve", response_model=ManagerActionResult)
async def resolve_stub(request: Request, stub_id: Annotated[int, PathParam(ge=1)], body: StubResolveRequest) -> ManagerActionResult:
    runtime = _runtime(request)
    gh = runtime.ports.github
    if gh is None:
        raise ApiError(503, "GitHub is not connected")
    try:
        row = await stubs_mod.act(runtime, gh, stub_id, body.action, body.ticket, body.note)  # type: ignore[arg-type]
    except stubs_mod.StubError as exc:
        raise ApiError(404 if exc.missing else 400, str(exc)) from exc
    where = stubs_mod.where(row)
    if body.action == "ticket":
        return ManagerActionResult(message=f"`{where}`: {row.resolution}")
    if body.action == "repoint":
        return ManagerActionResult(message=f"`{where}` now waits on #{row.waits_on}")
    return ManagerActionResult(message=f"`{where}` dropped")
