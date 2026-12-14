"""Shared dependencies for the repo-scoped routes (`/api/repos/{repo}/…`)."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi import Path as PathParam

from .. import logs
from ..hub import Hub, RepoContext
from ..schemas import REPO_ID_PATTERN

RepoParam = Annotated[str, PathParam(pattern=REPO_ID_PATTERN)]


def get_hub(request: Request) -> Hub:
    return request.app.state.hub


async def resolve_ctx(request: Request, repo: RepoParam) -> RepoContext:
    """Router-level dependency: the open repo context (404 unknown, 409 missing), also kept on `request.state`.
    Async so the repo it binds for logging (see `logs.current_repo`) reaches the endpoint's own task / thread."""
    ctx = get_hub(request).get(repo)
    request.state.ctx = ctx
    if request.method not in ("GET", "HEAD", "OPTIONS") and ctx.runtime is not None:
        ctx.runtime.note_activity("api")  # an API write: the repo goes back to the normal pace
    logs.current_repo.set(repo)
    return ctx


def ctx_of(request: Request) -> RepoContext:
    return request.state.ctx


RepoDep = Depends(resolve_ctx)


class ApiError(Exception):
    """An HTTP error with a machine-readable body: `{"detail", "reason", **extra}` (app.py renders it)."""

    def __init__(self, status: int, detail: str, reason: str | None = None, **extra: object) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.body: dict[str, object] = {"detail": detail, **({"reason": reason} if reason else {}), **extra}


class CreatedNotPlaced(HTTPException):
    """The issue was created on GitHub but placing or starting it failed. The body says so
    (`reason: "created_not_placed"`, number, url, board), so a client never creates it a second time."""

    def __init__(self, status: int, detail: str, number: int, url: str, board: str | None, stage: str = "assign") -> None:
        super().__init__(status, detail)
        self.number = number
        self.body: dict[str, object] = {
            "detail": detail, "reason": "created_not_placed", "number": number, "url": url, "board": board,
            "stage": stage,  # "assign": placing failed (retry assign can work); "start": it is placed, starting failed
        }
