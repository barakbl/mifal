"""Server logs for the Logs page: `GET /api/repos/{repo}/logs` and the global `GET /api/logs`."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from .. import logs
from .deps import RepoParam, get_hub, resolve_ctx

router = APIRouter(prefix="/api")

ID_PATTERN = r"^[0-9a-f]{12}$"
LevelQuery = Annotated[Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] | None, Query()]


class LogEntry(BaseModel):
    id: str | None = None
    refs: list[str] = []
    ts: str
    level: str
    logger: str
    message: str
    repo: str | None = None
    exc: str | None = None


class LogsView(BaseModel):
    entries: list[LogEntry]
    truncated: bool


def _view(
    request: Request, repo: str | None, level: str | None, q: str | None, limit: int, id: str | None = None
) -> LogsView:
    entries, truncated = logs.read_logs(get_hub(request).home.root, repo, level, q, limit, id)
    return LogsView(entries=[LogEntry.model_validate(e) for e in entries], truncated=truncated)


@router.get("/repos/{repo}/logs", response_model=LogsView, dependencies=[Depends(resolve_ctx)])
def repo_logs(
    request: Request,
    repo: RepoParam,
    level: LevelQuery = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=logs.MAX_LIMIT)] = logs.DEFAULT_LIMIT,
    id: Annotated[str | None, Query(pattern=ID_PATTERN)] = None,
) -> LogsView:
    return _view(request, repo, level, q, limit, id)


@router.get("/logs", response_model=LogsView)
def server_logs(
    request: Request,
    level: LevelQuery = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=logs.MAX_LIMIT)] = logs.DEFAULT_LIMIT,
    id: Annotated[str | None, Query(pattern=ID_PATTERN)] = None,
) -> LogsView:
    return _view(request, None, level, q, limit, id)
