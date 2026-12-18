"""The publish workflow under `/api/repos/{repo}` (docs/publish.md): publish, list, settings and ZIP."""

from __future__ import annotations

import asyncio
import base64
import binascii
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from .. import publish as pub
from ..publish_guard import MAX_FILE_BYTES, MAX_TOTAL_BYTES
from .. import report_html, shots_page
from ..hub import RepoContext
from ..repo_base import base_branch_of
from ..schemas import (
    PublishCreated, PublishList, PublishFilesRequest, PublishReportRequest, PublishSettings, PublishSettingsView, PublishUploadRequest,
    PublishZipRequest, ShotsInfo, check_relative_path,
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


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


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
    return await _create(ctx_of(request), body.target, body.title, body.remove, body.files_from)


def _decode(body: PublishUploadRequest) -> list[tuple[str, bytes]]:
    """The uploaded files, checked like the guard checks the change: plain relative paths, no duplicates, the size caps."""
    seen: set[str] = set()
    out: list[tuple[str, bytes]] = []
    total = 0
    for f in body.files:
        try:
            check_relative_path(f.path)
        except ValueError as exc:
            raise HTTPException(422, f"{f.path}: {exc}") from exc
        if f.path in seen:
            raise HTTPException(422, f"{f.path}: listed twice")
        seen.add(f.path)
        try:
            data = base64.b64decode(f.data_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(422, f"{f.path}: data_b64 is not base64") from exc
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(422, f"{f.path}: {len(data) / 1048576:.1f} MB is over the {MAX_FILE_BYTES // 1048576} MB file limit")
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise HTTPException(422, f"the files are over the {MAX_TOTAL_BYTES // 1048576} MB limit")
        out.append((f.path, data))
    return out


def _write(folder: Path, files: list[tuple[str, bytes]]) -> None:
    for rel, data in files:
        dest = folder / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)


@router.post("/publish/upload", status_code=201)
async def upload_publish(body: PublishUploadRequest, request: Request) -> PublishCreated:
    """`POST /publish` with the files in the body (the CLI has no folder on the server's disk). Staged in the runtime folder."""
    ctx = ctx_of(request)
    files = _decode(body)
    folder = ctx.project.mifal_dir / "runtime" / "publish-upload" / uuid.uuid4().hex
    try:
        try:
            await asyncio.to_thread(_write, folder, files)
        except OSError as exc:
            raise HTTPException(500, f"Could not save the files: {exc}") from exc
        return await _create(ctx, body.target, body.title, False, str(folder))
    finally:  # `pub.reserve` copied the files into the record
        await asyncio.to_thread(shutil.rmtree, folder, True)


async def _create(ctx: RepoContext, target: str, title: str | None, remove: bool, files_from: str | None) -> PublishCreated:
    if ctx.runtime is None:
        raise HTTPException(503, "the runtime is disabled")
    settings = await _settings(ctx)
    base = await asyncio.to_thread(_base, ctx)
    mode, reason = await asyncio.to_thread(pub.effective_mode, ctx.project, settings, base)
    if mode != "site":
        raise HTTPException(409, f"Publishing to a site is not available: {reason} Use /publish/zip to download the files.")
    source = None if remove else _source(ctx, files_from or "")
    return await _start_publish(ctx, settings, base, target, source, title, remove)


async def _start_publish(ctx: RepoContext, settings: PublishSettings, base: str, target: str, source: Path | None,
                         title: str | None, remove: bool) -> PublishCreated:
    """Reserve the record, open the issue on the publish board and start it."""
    return await launch(ctx, settings, base, target, source, remove=remove, title=title)


async def launch(ctx: RepoContext, settings: PublishSettings, base: str, target: str, source: Path | None, *,
                 remove: bool = False, title: str | None = None, merge: bool = False) -> PublishCreated:
    """Reserve the record, make the publish issue and start it (the mode is checked by the caller)."""
    assert ctx.runtime is not None
    rec = pub.PublishRecord(
        id=pub.new_id(), target=target, dir=settings.dir, base=base,
        title=title or f"{'Unpublish' if remove else 'Publish'} {target}",
        remove=remove, merge=merge, created_at=iso(datetime.now(timezone.utc)))
    try:
        await asyncio.to_thread(pub.reserve, ctx, rec, source)
    except pub.AlreadyActive as exc:
        raise HTTPException(409, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(500, f"Could not stage the files: {exc}") from exc
    await pub.ensure_board(ctx)
    marker = pub.MARKER.format(id=rec.id)
    what = "Remove" if remove else "Publish"
    text = (f"{marker}\n\n{what} `{settings.dir}/{target}/` on `{base}`. mifal stages the files, checks that the change "
            "touches nothing else and merges it with no AI review.")
    issue, workflow = await _open_issue(ctx, f"{'Unpublish' if remove else 'Publish'} {target}", text,
                                        pub.BOARD_ID, True, "auto", 3)
    rec.issue = issue.number
    pub.save(ctx.project, rec)  # before it is started: the stage looks the record up by issue number
    await ctx.runtime.sync_now()
    assert workflow is not None
    await _start_issue(ctx, issue.number, issue.url, workflow)
    return PublishCreated(id=rec.id, issue=issue.number, target=rec.target, url=pub.url_for(settings, rec.target))


@router.post("/publish/report")
async def publish_report(body: PublishReportRequest, request: Request) -> Response:
    """A chat message as one `index.html`: returned as a download, or published as `reports/<date>-<slug>/`."""
    ctx = ctx_of(request)
    today = _today()
    if not body.publish:
        page = report_html.render_page(body.title, body.markdown, today)
        return Response(page, status_code=200, media_type="text/html; charset=utf-8", headers={
            "Content-Disposition": f'attachment; filename="{report_html.slugify(body.title)}.html"'})
    if ctx.runtime is None:
        raise HTTPException(503, "the runtime is disabled")
    settings = await _settings(ctx)
    base = await asyncio.to_thread(_base, ctx)
    mode, reason = await asyncio.to_thread(pub.effective_mode, ctx.project, settings, base)
    if mode != "site":
        raise HTTPException(409, f"Publishing to a site is not available: {reason} Use Download HTML instead.")
    target = await asyncio.to_thread(pub.report_target, ctx, settings, base, body.title, today)
    source = await asyncio.to_thread(pub.write_report, ctx.project, body.title, body.markdown, today)
    created = await _start_publish(ctx, settings, base, target, source, f"Publish report: {body.title}"[:200], False)
    return JSONResponse(created.model_dump(), status_code=201)


@router.post("/publish/zip")
async def publish_zip(body: PublishZipRequest, request: Request) -> Response:
    """The same files as a ZIP (relative paths). No issue, no PR; works in either mode."""
    ctx = ctx_of(request)
    source = _source(ctx, body.files_from)
    data = await asyncio.to_thread(pub.make_zip, source)
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{body.name}.zip"'})


# ---- a ticket's built shots as a page (docs/publish.md, "Built-shot pages") -------------------------------------


def _shots_target(n: int) -> str:
    return f"tickets/{n}/shots"


def _shots_found(ctx: RepoContext, n: int) -> tuple[Path | None, int]:
    try:
        return shots_page.count(ctx.project, n)
    except shots_page.ShotsUnavailable:
        return None, 0


async def _shots_package(ctx: RepoContext, n: int) -> Path:
    """Builds the package in its staging folder; 404 when there are no built shots, 422 when the guard would refuse it."""
    try:
        dest = shots_page.staging(ctx.project, n)
        return await asyncio.to_thread(shots_page.build_package, ctx.project, n, dest)
    except shots_page.ShotsUnavailable as exc:
        raise HTTPException(404, str(exc)) from exc
    except shots_page.ShotsTooBig as exc:
        raise HTTPException(422, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(500, f"Could not build the shots page: {exc}") from exc


@router.get("/issues/{n}/shots")
async def ticket_shots(n: int, request: Request) -> ShotsInfo:
    ctx = ctx_of(request)
    folder, found = await asyncio.to_thread(_shots_found, ctx, n)
    rel = folder.relative_to(folder.parents[2]).as_posix() + "/built" if folder is not None else None
    return ShotsInfo(available=found > 0, count=found, folder=rel, target=_shots_target(n))


@router.post("/issues/{n}/shots/publish", status_code=201)
async def publish_ticket_shots(n: int, request: Request) -> PublishCreated:
    ctx = ctx_of(request)
    settings = await _settings(ctx)
    if ctx.runtime is not None:
        base = await asyncio.to_thread(_base, ctx)
        mode, reason = await asyncio.to_thread(pub.effective_mode, ctx.project, settings, base)
        if mode != "site":  # before the build: a download-mode repo gets the same answer as /publish
            raise HTTPException(409, f"Publishing to a site is not available: {reason} Download the ZIP instead.")
    package = await _shots_package(ctx, n)
    return await _create(ctx, _shots_target(n), f"Publish shots #{n}", False, str(package))


@router.post("/issues/{n}/shots/zip")
async def ticket_shots_zip(n: int, request: Request) -> Response:
    ctx = ctx_of(request)
    package = await _shots_package(ctx, n)
    data = await asyncio.to_thread(pub.make_zip, package)
    return Response(data, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="shots-{n}.zip"'})
