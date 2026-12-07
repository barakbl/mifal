"""Design studio under `/api` (docs/design-studio.md): state, jobs, budget, and the sandboxed demo files.

Demos are written by agents, so they are untrusted: every served file carries a strict CSP and the web app renders
them only in `<iframe sandbox="allow-scripts">` (never `allow-same-origin`). The CSP itself also has a `sandbox`
directive, so a demo opened in its own tab is still an opaque origin without mifal's cookies or storage."""

from __future__ import annotations

from importlib import resources
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi import Path as PathParam
from fastapi.responses import Response

from ..runtime import design_state
from ..schemas import ApproveBriefRequest, BriefState, RaiseBudgetRequest, SaveBriefRequest, StartStudioJobRequest, StudioJob, StudioState
from ..studio import Studio, StudioBudgetExceeded, StudioError
from .deps import ApiError, ctx_of, resolve_ctx

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])
kit_router = APIRouter(prefix="/api/design-kit")

IssueParam = Annotated[int, PathParam(ge=1)]

#: no `connect-src` (so `default-src 'none'` blocks fetch / XHR / WebSocket), no forms, no framing but by mifal itself
DEMO_CSP = "; ".join([
    "default-src 'none'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    "font-src 'self'",
    "form-action 'none'",
    "base-uri 'none'",
    "frame-ancestors 'self'",
    "sandbox allow-scripts",
])

DEMO_HEADERS = {
    "Content-Security-Policy": DEMO_CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}

#: what a demo (and the kit) may contain: extension → content type. Anything else is a 404.
MEDIA = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".json": "application/json",
    ".woff2": "font/woff2",
}

#: the vendored demo kit (`seeds/design-kit/`): a fixed set, served to demos from one path
KIT_FILES = ("kit.js", "icons.js")


def _studio(request: Request) -> Studio:
    runtime = ctx_of(request).runtime
    if runtime is None:
        raise HTTPException(503, "the runtime is disabled")
    return Studio(ctx_of(request).project, runtime.index, runtime.ports.agents, ctx_of(request).bus, runtime.ports.github)  # type: ignore[arg-type]


def _api_error(exc: StudioError) -> ApiError:
    return ApiError(exc.status, str(exc), exc.reason)


def _file_response(path: Path, ext: str) -> Response:
    return Response(path.read_bytes(), media_type=MEDIA[ext], headers=DEMO_HEADERS)


@router.get("/issues/{number}/design")
def get_design(number: IssueParam, request: Request) -> StudioState:
    try:
        return _studio(request).state(number)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.get("/issues/{number}/design/brief")
def get_brief(number: IssueParam, request: Request) -> BriefState:
    try:
        return _studio(request).get_brief(number)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.put("/issues/{number}/design/brief")
def save_brief(number: IssueParam, body: SaveBriefRequest, request: Request) -> BriefState:
    try:
        return _studio(request).save_brief(number, body)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post("/issues/{number}/design/brief/approve")
def approve_brief(number: IssueParam, body: ApproveBriefRequest, request: Request) -> BriefState:
    """Save the brief in the run and post it on the issue (a marked comment, updated in place later)."""
    try:
        return _studio(request).approve_brief(number, body)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post("/issues/{number}/design/budget")
def raise_budget(number: IssueParam, body: RaiseBudgetRequest, request: Request) -> StudioState:
    try:
        return _studio(request).raise_budget(number, body.budget_usd)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post("/issues/{number}/design/jobs")
async def start_job(number: IssueParam, body: StartStudioJobRequest, request: Request) -> StudioJob:
    """Run one studio job now (outside the run queue) and return its entry. At the run budget: 402 `budget_exhausted`,
    and the studio is paused until the budget is raised."""
    try:
        return await _studio(request).start_job(number, body)
    except StudioBudgetExceeded as exc:
        raise ApiError(exc.status, str(exc), exc.reason, paused=True) from exc
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.get("/issues/{number}/design/demo/{option}/{version}/{rel:path}")
def get_demo_file(number: IssueParam, option: str, version: str, rel: str, request: Request) -> Response:
    """One file of one demo version, under the demo CSP. Unknown names, `..`, symlinks and other types are a 404."""
    ext = Path(rel).suffix.lower()
    if ext not in MEDIA:
        raise HTTPException(404, "not found")
    studio = _studio(request)
    try:
        record = studio.latest(number)
    except StudioError as exc:
        raise HTTPException(404, "not found") from exc
    file = design_state.demo_file(studio.paths.design_dir(record.ticket, record.seq), option, version, rel)
    if file is None:
        raise HTTPException(404, "not found")
    return _file_response(file, ext)


@kit_router.get("/{name}")
def get_kit_file(name: str) -> Response:
    """The vendored demo kit. Public static files: they may be loaded as modules from the sandbox's opaque origin."""
    if name not in KIT_FILES:
        raise HTTPException(404, "not found")
    path = resources.files("mifal") / "seeds" / "design-kit" / name
    return Response(
        path.read_bytes(), media_type=MEDIA[Path(name).suffix],
        headers={**DEMO_HEADERS, "Access-Control-Allow-Origin": "*", "Cache-Control": "public, max-age=3600"},
    )
