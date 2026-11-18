"""Shared dependencies for the repo-scoped routes (`/api/repos/{repo}/…`)."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request
from fastapi import Path as PathParam

from ..hub import Hub, RepoContext
from ..schemas import REPO_ID_PATTERN

RepoParam = Annotated[str, PathParam(pattern=REPO_ID_PATTERN)]


def get_hub(request: Request) -> Hub:
    return request.app.state.hub


def resolve_ctx(request: Request, repo: RepoParam) -> RepoContext:
    """Router-level dependency: the open repo context (404 unknown, 409 missing), also kept on `request.state`."""
    ctx = get_hub(request).get(repo)
    request.state.ctx = ctx
    return ctx


def ctx_of(request: Request) -> RepoContext:
    return request.state.ctx


RepoDep = Depends(resolve_ctx)
