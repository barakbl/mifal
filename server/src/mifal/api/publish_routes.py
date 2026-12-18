"""The publish workflow under `/api/repos/{repo}` (docs/publish.md): publish, list, settings and ZIP."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from .. import publish as pub
from ..hub import RepoContext
from ..repo_base import base_branch_of
from ..schemas import (
    PublishCreated, PublishList, PublishFilesRequest, PublishSettings, PublishSettingsView, PublishZipRequest,
)
from ..settings import load_repo_settings
from ..util import iso
from .deps import ctx_of, resolve_ctx
from .workflow_routes import _open_issue, _start_issue

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])


async def _settings(ctx: RepoContext) -> PublishSettings:
    """The repo's publish settings; an empty `base_url` is filled from GitHub Pages when the repo has it."""
    settings = load_repo_settings(ctx.project).publish
    if settings.base_url is None and ctx.runtime is not None:
        pages = getattr(ctx.runtime.ports.github, "pages_url", None)
        if callable(pages):
            try:
                found = await asyncio.to_thread(pages)
            except Exception:  # noqa: BLE001 - no Pages, or GitHub is unreachable: the URL stays unknown
                found = None
            if isinstance(found, str) and found.startswith(("http://", "https://")):
                settings = settings.model_copy(update={"base_url": found})
    return settings


def _base(ctx: RepoContext) -> str:
    assert ctx.runtime is not None
    return base_branch_of(ctx.project, ctx.runtime.ports.github)


def _source(ctx: RepoContext, raw: str) -> Path:
    try:
        return pub.source_folder(ctx.project, raw)
    except pub.BadSource as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/publish/settings")
async def publish_settings(request: Request) -> PublishSettingsView:
    ctx = ctx_of(request)
    settings = await _settings(ctx)
    base = await asyncio.to_thread(_base, ctx) if ctx.runtime is not None else "main"
    mode, reason = await asyncio.to_thread(pub.effective_mode, ctx.project, settings, base)
    return PublishSettingsView(settings=settings, effective_mode=mode, reason=reason)


@router.get("/publish")
async def list_publishes(request: Request) -> PublishList:
    ctx = ctx_of(request)
    settings = await _settings(ctx)
    return PublishList(publishes=await asyncio.to_thread(pub.items, ctx, settings))


@router.post("/publish", status_code=201)
async def create_publish(body: PublishFilesRequest, request: Request) -> PublishCreated:
    """The request is the approval: the issue is made for the publish board and goes straight to Ready."""
    ctx = ctx_of(request)
    if ctx.runtime is None:
        raise HTTPException(503, "the runtime is disabled")
    settings = await _settings(ctx)
    base = await asyncio.to_thread(_base, ctx)
    mode, reason = await asyncio.to_thread(pub.effective_mode, ctx.project, settings, base)
    if mode != "site":
        raise HTTPException(409, f"Publishing to a site is not available: {reason} Use /publish/zip to download the files.")
    source = _source(ctx, body.files_from)
    rec = pub.PublishRecord(
        id=pub.new_id(), target=body.target, dir=settings.dir, base=base,
        title=body.title or f"{'Unpublish' if body.remove else 'Publish'} {body.target}",
        remove=body.remove, created_at=iso(datetime.now(timezone.utc)))
    try:
        await asyncio.to_thread(pub.reserve, ctx, rec, None if body.remove else source)
    except pub.AlreadyActive as exc:
        raise HTTPException(409, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(500, f"Could not stage the files: {exc}") from exc
    await pub.ensure_board(ctx)
    marker = pub.MARKER.format(id=rec.id)
    what = "Remove" if body.remove else "Publish"
    text = (f"{marker}\n\n{what} `{settings.dir}/{body.target}/` on `{base}`. mifal stages the files, checks that the change "
            "touches nothing else and merges it with no AI review.")
    issue, workflow = await _open_issue(ctx, f"{'Unpublish' if body.remove else 'Publish'} {body.target}", text,
                                        pub.BOARD_ID, True, "auto", 3)
    rec.issue = issue.number
    pub.save(ctx.project, rec)  # before it is started: the stage looks the record up by issue number
    await ctx.runtime.sync_now()
    assert workflow is not None
    await _start_issue(ctx, issue.number, issue.url, workflow)
    return PublishCreated(id=rec.id, issue=issue.number, target=rec.target, url=pub.url_for(settings, rec.target))


@router.post("/publish/zip")
async def publish_zip(body: PublishZipRequest, request: Request) -> Response:
    """The same files as a ZIP (relative paths). No issue, no PR; works in either mode."""
    ctx = ctx_of(request)
    source = _source(ctx, body.files_from)
    data = await asyncio.to_thread(pub.make_zip, source)
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{body.name}.zip"'})
