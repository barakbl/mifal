"""Design studio under `/api` (docs/design-studio.md): state, jobs, budget, and the sandboxed demo files.

Demos are written by agents, so they are untrusted: every served file carries a strict CSP and the web app renders
them only in `<iframe sandbox="allow-scripts">` (never `allow-same-origin`). The CSP itself also has a `sandbox`
directive, so a demo opened in its own tab is still an opaque origin without mifal's cookies or storage."""

from __future__ import annotations

import asyncio
import json
import logging
from importlib import resources
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi import Path as PathParam
from fastapi.responses import Response

from ..design_build import DesignBuilder
from ..design_feedback import MAX_BODY_BYTES, DesignFeedback, ReviewRefused
from ..design_jobtrace import page as job_trace_page
from ..design_finish import DesignFinisher, GithubFailed
from ..design_profile import MAX_SHOT_BYTES, DesignProfileStore, ProfileError
from ..design_review import DesignReview
from ..design_theme import THEMES, themed_css
from ..runtime import design_state
from ..schemas import (
    AddPinRequest, ApplyRequest, ApproveBriefRequest, BriefState, BulkDecisionRequest, BulkDecisionResult, ChatState, CreateBatchOptions, DecisionRequest,
    DesignOptionState, DesignProfileState, DesignVersion, FinishGate, FinishRequest, FinishResult, NewTask,
    PatchPinRequest, Pin, ProfileScreenshot, RaiseBudgetRequest, RestoreRequest, ReviewInfo, ScreenRequest, ScreensState, ShotOverrideRequest, ReviewState,
    SaveAnswersRequest, SaveBriefRequest, SendChatRequest, ShotsState, SplitProposal, StartStudioJobRequest, StudioJob, StudioState,
    FeedbackRefineRequest, ReviewImport,
    DirectionsProposal, DirectionsRequest, JobTracePage, OptionsPlan, StartOptionsRequest, DesignSettings, DesignSettingsPatch,
)
from ..design_auto_review import read_settings, write_settings
from ..studio import Studio, StudioBudgetExceeded, StudioError
from .deps import ApiError, ctx_of, resolve_ctx

log = logging.getLogger(__name__)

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
KIT_FILES = ("kit.js", "icons.js", "pin.js")

#: added to every served demo page: the studio drops comment pins through it (postMessage; docs/design-studio.md)
PIN_SCRIPT = b'<script src="/api/design-kit/pin.js"></script>'


def _studio(request: Request) -> Studio:
    runtime = ctx_of(request).runtime
    if runtime is None:
        raise HTTPException(503, "the runtime is disabled")
    return Studio(ctx_of(request).project, runtime.index, runtime.ports.agents, ctx_of(request).bus, runtime.ports.github)  # type: ignore[arg-type]


def _api_error(exc: StudioError) -> ApiError:
    return ApiError(exc.status, str(exc), exc.reason)


def _builder(request: Request) -> DesignBuilder:
    return DesignBuilder(_studio(request))


def _feedback(request: Request) -> DesignFeedback:
    return DesignFeedback(_builder(request))


def _reviewer(request: Request) -> DesignReview:
    return DesignReview(_builder(request))


def _with_pin_script(html: bytes) -> bytes:
    """The pin script goes in at serve time (not into the files), so restored and older versions have it too."""
    i = html.lower().rfind(b"</body>")
    return html + PIN_SCRIPT if i < 0 else html[:i] + PIN_SCRIPT + html[i:]


def _file_response(path: Path, ext: str, theme: str = "") -> Response:
    body = path.read_bytes()
    if ext == ".css" and theme in THEMES:  # the focus view's theme switch (design_theme.py)
        body = themed_css(body.decode("utf-8", errors="replace"), theme).encode("utf-8")
    return Response(_with_pin_script(body) if ext == ".html" else body, media_type=MEDIA[ext], headers=DEMO_HEADERS)


@router.get("/issues/{number}/design")
def get_design(number: IssueParam, request: Request) -> StudioState:
    try:
        return _studio(request).state(number)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.get("/issues/{number}/design/jobs/{job_id}/trace")
def get_job_trace(
    number: IssueParam, request: Request,
    job_id: Annotated[str, PathParam(pattern=r"^j[0-9]{1,6}$")],
    offset: Annotated[int, Query(ge=0)] = 0, limit: Annotated[int, Query(ge=1, le=500)] = 100,
    tail: Annotated[int | None, Query(ge=1, le=500)] = None,
) -> JobTracePage:
    """The steps a studio job took (#663): tool and file names only, the self-check's after the main trace."""
    studio = _studio(request)
    try:
        record = studio.latest(number)
    except StudioError as exc:
        raise _api_error(exc) from exc
    job = next((j for j in record.studio_jobs if j.id == job_id), None)
    if job is None:
        raise HTTPException(404, f"no job {job_id}")
    finished = job.status != "running" and job.phase in ("done", "failed")
    return job_trace_page(design_state.job_dir(studio.paths.design_dir(record.ticket, record.seq), job_id), offset, limit, finished, tail)


@router.get("/issues/{number}/design/settings")
def get_settings(number: IssueParam, request: Request) -> DesignSettings:
    try:
        builder = _builder(request)
        return read_settings(builder._design(builder._record(number)))
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.put("/issues/{number}/design/settings")
def put_settings(number: IssueParam, body: DesignSettingsPatch, request: Request) -> DesignSettings:
    """The automatic review after each Apply (default on). Finish never needs a review either way."""
    try:
        builder = _builder(request)
        record = builder._record(number)
        design = builder._design(record)
        settings = read_settings(design)
        if body.auto_review is not None:
            settings = settings.model_copy(update={"auto_review": body.auto_review})
        write_settings(design, settings)
        builder.studio.bus.run(record.ticket, record.seq)
        return settings
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.get("/issues/{number}/design/brief")
def get_brief(number: IssueParam, request: Request) -> BriefState:
    try:
        return _studio(request).get_brief(number)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.put("/issues/{number}/design/answers")
def save_answers(number: IssueParam, body: SaveAnswersRequest, request: Request) -> BriefState:
    """Answer open questions of the brief (or set them to "Coder decides"): they land under `## Answers`."""
    try:
        return _studio(request).save_answers(number, body.answers)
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
    return _file_response(file, ext, request.query_params.get("mifal-theme", ""))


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


# -- demos: build, change requests, versions, pins and chat (design_build.py) ---------------------------------

# async on purpose: they touch the run files the background jobs write, and the event loop is the only writer
OptionParam = Annotated[str, PathParam(max_length=32)]
VersionParam = Annotated[str, PathParam(max_length=8)]
_OPT = "/issues/{number}/design/options/{option}"


def _paused(exc: StudioBudgetExceeded) -> ApiError:
    return ApiError(exc.status, str(exc), exc.reason, paused=True)


@router.get("/issues/{number}/design/options")
async def get_options_plan(number: IssueParam, request: Request) -> OptionsPlan:
    """The rounds of options (the last is active) and the picked option."""
    try:
        return _builder(request).plan_state(number)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post("/issues/{number}/design/directions")
async def propose_directions(number: IssueParam, body: DirectionsRequest, request: Request) -> DirectionsProposal:
    """A short job proposes a distinct direction for each of the options the person wants (editable before building)."""
    try:
        return await _builder(request).propose_directions(number, body.count)
    except StudioBudgetExceeded as exc:
        raise _paused(exc) from exc
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post("/issues/{number}/design/options", status_code=202)
async def start_options(number: IssueParam, body: StartOptionsRequest, request: Request) -> list[StudioJob]:
    """Build 1 to 3 options in parallel, one job each, with the direction of each in its brief."""
    try:
        return _builder(request).start_options(number, body.options, rebuild=False)
    except StudioBudgetExceeded as exc:
        raise _paused(exc) from exc
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post("/issues/{number}/design/options/rebuild", status_code=202)
async def rebuild_options(number: IssueParam, body: StartOptionsRequest, request: Request) -> list[StudioJob]:
    """A fresh round of options from the (changed) brief. Earlier options and versions stay in history."""
    try:
        return _builder(request).start_options(number, body.options, rebuild=True)
    except StudioBudgetExceeded as exc:
        raise _paused(exc) from exc
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post(_OPT + "/pick")
async def pick_option(number: IssueParam, option: OptionParam, request: Request) -> OptionsPlan:
    """Choose the option the changes (apply, pins, restore) go to."""
    try:
        return _builder(request).pick(number, option)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.get(_OPT)
async def get_option(number: IssueParam, option: OptionParam, request: Request) -> DesignOptionState:
    try:
        return _builder(request).state(number, option)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post(_OPT + "/build", status_code=202)
async def build_option(number: IssueParam, option: OptionParam, request: Request) -> StudioJob:
    """Start building the option from the approved brief. The job runs in the background; poll the option state."""
    try:
        return _builder(request).build(number, option)
    except StudioBudgetExceeded as exc:
        raise _paused(exc) from exc
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post(_OPT + "/apply", status_code=202)
async def apply_changes(number: IssueParam, option: OptionParam, body: ApplyRequest, request: Request) -> StudioJob:
    """Open pins + chat messages (+ a brief edit) become one change request: a job writes the next version."""
    try:
        return _builder(request).apply(number, option, body)
    except StudioBudgetExceeded as exc:
        raise _paused(exc) from exc
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post(_OPT + "/restore")
async def restore_version(number: IssueParam, option: OptionParam, body: RestoreRequest, request: Request) -> DesignVersion:
    try:
        return _builder(request).restore(number, option, body.version)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.get(_OPT + "/versions/{version}/pins")
async def list_pins(number: IssueParam, option: OptionParam, version: VersionParam, request: Request) -> list[Pin]:
    try:
        return _builder(request).list_pins(number, option, version)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post(_OPT + "/versions/{version}/pins", status_code=201)
async def add_pin(number: IssueParam, option: OptionParam, version: VersionParam, body: AddPinRequest, request: Request) -> Pin:
    try:
        return _builder(request).add_pin(number, option, version, body)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.patch(_OPT + "/versions/{version}/pins/{pin_id}")
async def patch_pin(
    number: IssueParam, option: OptionParam, version: VersionParam, pin_id: Annotated[str, PathParam(max_length=16)],
    body: PatchPinRequest, request: Request,
) -> Pin:
    try:
        return _builder(request).patch_pin(number, option, version, pin_id, body)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post(_OPT + "/versions/{version}/screenshots", status_code=202)
async def take_screenshots(number: IssueParam, option: OptionParam, version: VersionParam, request: Request) -> ShotsState:
    """Take (or retake) the screenshots of a version in the background; poll the GET."""
    try:
        return _reviewer(request).take_shots(number, option, version)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.get(_OPT + "/versions/{version}/screenshots")
async def get_screenshots(number: IssueParam, option: OptionParam, version: VersionParam, request: Request) -> ShotsState:
    try:
        return _reviewer(request).shots_state(number, option, version)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.get(_OPT + "/versions/{version}/screenshots/{viewport}/{theme}/{name}")
def get_screenshot_file(
    number: IssueParam, option: OptionParam, version: VersionParam, viewport: Annotated[str, PathParam(max_length=16)],
    theme: Annotated[str, PathParam(max_length=16)], name: Annotated[str, PathParam(max_length=100)], request: Request,
) -> Response:
    """One screenshot (PNG). Anything that is not a plain `.png` file of that version's shots is a 404."""
    studio = _studio(request)
    try:
        record = studio.latest(number)
    except StudioError as exc:
        raise HTTPException(404, "not found") from exc
    file = design_state.shot_file(studio.paths.design_dir(record.ticket, record.seq), option, version, viewport, theme, name)
    if file is None:
        raise HTTPException(404, "not found")
    return Response(file.read_bytes(), media_type=MEDIA[".png"], headers=DEMO_HEADERS)


@router.post(_OPT + "/versions/{version}/review", status_code=202)
async def start_review(number: IssueParam, option: OptionParam, version: VersionParam, request: Request) -> ReviewInfo:
    """Start the UI and UX reviewers on the latest version. At the run budget: 402 `budget_exhausted`."""
    try:
        return _reviewer(request).start(number, option, version)
    except StudioBudgetExceeded as exc:
        raise _paused(exc) from exc
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.get(_OPT + "/versions/{version}/review")
async def get_review(number: IssueParam, option: OptionParam, version: VersionParam, request: Request) -> ReviewState:
    try:
        return _reviewer(request).review_state(number, option, version)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post(_OPT + "/versions/{version}/pins/{pin_id}/decision")
async def decide_finding(
    number: IssueParam, option: OptionParam, version: VersionParam, pin_id: Annotated[str, PathParam(max_length=16)],
    body: DecisionRequest, request: Request,
) -> Pin:
    """Accept a review finding (it joins the next change request), dismiss it with a one-line reason, or defer it
    (carried into the dev tickets)."""
    try:
        return _reviewer(request).decide(number, option, version, pin_id, body)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post(_OPT + "/versions/{version}/review/decisions")
async def decide_findings(
    number: IssueParam, option: OptionParam, version: VersionParam, body: BulkDecisionRequest, request: Request,
) -> BulkDecisionResult:
    """Accept, dismiss (one reason for all) or carry several findings in one request; those that cannot be decided
    come back in `skipped`."""
    try:
        return _reviewer(request).decide_many(number, option, version, body)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.get(_OPT + "/finish-gate")
async def get_finish_gate(number: IssueParam, option: OptionParam, request: Request) -> FinishGate:
    """Whether "Finish design" is enabled for the option, and what blocks it."""
    try:
        return _reviewer(request).finish_gate(number, option)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.put(_OPT + "/shot-overrides")
async def put_shot_override(number: IssueParam, option: OptionParam, req: ShotOverrideRequest, request: Request) -> FinishGate:
    """The owner says a state needs no screenshot (the reason goes into the ticket); returns the gate."""
    try:
        return _reviewer(request).set_shot_override(number, option, req.screen, req.state, req.reason)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post(_OPT + "/shot-overrides/clear")
async def clear_shot_override(number: IssueParam, option: OptionParam, req: ShotOverrideRequest, request: Request) -> FinishGate:
    """Take an override back (a body on DELETE is not portable, so this is a POST); returns the gate."""
    try:
        return _reviewer(request).clear_shot_override(number, option, req.screen, req.state)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.get(_OPT + "/screens")
async def get_screens(number: IssueParam, option: OptionParam, request: Request) -> ScreensState:
    """Each screen of the brief: not reviewed, has open items, approved or not needed (#612)."""
    try:
        return _reviewer(request).screens(number, option)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post(_OPT + "/screens/approve")
async def approve_screen(number: IssueParam, option: OptionParam, req: ScreenRequest, request: Request) -> ScreensState:
    """Approve every state of a screen: it is frozen until it is reopened or a screenshot diff reopens it."""
    try:
        return _reviewer(request).approve_screen(number, option, req)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post(_OPT + "/screens/reopen")
async def reopen_screen(number: IssueParam, option: OptionParam, req: ScreenRequest, request: Request) -> ScreensState:
    try:
        return _reviewer(request).reopen_screen(number, option, req)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.get(_OPT + "/versions/{version}/chat")
async def get_chat(number: IssueParam, option: OptionParam, version: VersionParam, request: Request) -> ChatState:
    try:
        return _builder(request).get_chat(number, option, version)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post(_OPT + "/versions/{version}/chat")
async def send_chat(
    number: IssueParam, option: OptionParam, version: VersionParam, body: SendChatRequest, request: Request,
) -> ChatState:
    """Store the message and answer it. At the budget cap the message is kept and `paused` is true."""
    try:
        return await _builder(request).send_chat(number, option, version, body.text, body.bring_from, body.element)
    except StudioError as exc:
        raise _api_error(exc) from exc


# -- a tester's review loaded into Refine (design_feedback.py) ---------------------------------------------------

ImportParam = Annotated[str, PathParam(pattern=r"^r[0-9]{1,6}$")]


@router.post("/issues/{number}/design/reviews/import")
async def import_review(number: IssueParam, request: Request) -> ReviewImport:
    """The review file (JSON body, at most 1 MB): checked, saved, and turned into proposed changes by the feedback agent.
    A refused file is a `422` that says which rule it breaks. At the run budget the file is kept and `paused` is true."""
    body = await request.body()
    if len(body) > MAX_BODY_BYTES:
        raise ApiError(422, "the review file is over 1 MB", ReviewRefused.reason)
    try:
        raw = json.loads(body)
    except ValueError as exc:
        raise ApiError(422, "the review file is not valid JSON", ReviewRefused.reason) from exc
    try:
        return await _feedback(request).import_review(number, raw)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.get("/issues/{number}/design/reviews/imports")
async def list_review_imports(number: IssueParam, request: Request) -> list[ReviewImport]:
    try:
        return _feedback(request).list_imports(number)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post("/issues/{number}/design/reviews/imports/{import_id}/changes/{pin_id}/refine")
async def refine_review_change(
    number: IssueParam, import_id: ImportParam, pin_id: Annotated[str, PathParam(max_length=16)], body: FeedbackRefineRequest, request: Request,
) -> Pin:
    """The person's reply: the agent rewrites that one change. At the run budget: 402 `budget_exhausted`."""
    try:
        return await _feedback(request).refine(number, import_id, pin_id, body.text)
    except StudioBudgetExceeded as exc:
        raise _paused(exc) from exc
    except StudioError as exc:
        raise _api_error(exc) from exc


# -- the repo's design profile (design_profile.py) ---------------------------------------------------------------

_SHOT_MEDIA = {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}
ShotParam = Annotated[str, PathParam(max_length=32)]


def _store(request: Request) -> DesignProfileStore:
    return DesignProfileStore(ctx_of(request).project)


def _profile_error(exc: ProfileError) -> ApiError:
    return ApiError(exc.status, str(exc), exc.reason)


@router.get("/design/profile")
async def get_profile(request: Request) -> DesignProfileState:
    return DesignProfileState(**await asyncio.to_thread(_store(request).status))  # a repo walk: off the event loop


@router.post("/design/profile/refresh", status_code=202)
async def refresh_profile(request: Request) -> DesignProfileState:
    """Make (or remake) the profile in the background; a repo without recognisable styling gets the neutral one at once."""
    runtime = ctx_of(request).runtime
    if runtime is None:
        raise HTTPException(503, "the runtime is disabled")
    try:
        return DesignProfileState(**_store(request).refresh(runtime.ports.agents))
    except ProfileError as exc:
        raise _profile_error(exc) from exc


@router.post("/design/profile/screenshots", status_code=201)
async def upload_screenshot(request: Request, name: str = "") -> ProfileScreenshot:
    """One image of the real app, as the raw request body (`Content-Type` image/png, image/jpeg or image/webp)."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_SHOT_BYTES:
        raise ApiError(413, "a screenshot can be at most 5 MB", "screenshot_too_big")
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_SHOT_BYTES:
            raise ApiError(413, "a screenshot can be at most 5 MB", "screenshot_too_big")
    try:
        return ProfileScreenshot(**_store(request).add_screenshot(name, bytes(data), request.headers.get("content-type", "")))
    except ProfileError as exc:
        raise _profile_error(exc) from exc


@router.get("/design/profile/screenshots/{shot}")
async def get_screenshot(shot: ShotParam, request: Request) -> Response:
    try:
        path = _store(request).screenshot_path(shot)
    except ProfileError as exc:
        raise HTTPException(404, "not found") from exc
    return Response(
        path.read_bytes(), media_type=_SHOT_MEDIA[path.suffix[1:]],
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
    )


@router.delete("/design/profile/screenshots/{shot}", status_code=204)
async def delete_screenshot(shot: ShotParam, request: Request) -> Response:
    try:
        _store(request).remove_screenshot(shot)
    except ProfileError as exc:
        raise _profile_error(exc) from exc
    return Response(status_code=204)


# -- finish: split proposal, docs PR, tickets (design_finish.py) ---------------------------------------------------


def _finisher(request: Request) -> DesignFinisher:
    runtime = ctx_of(request).runtime
    assert runtime is not None  # _studio already refused a disabled runtime
    metas = runtime.active_workflows()
    devs = [m for m in metas if m.type == "dev"] or metas  # tickets are built by a dev workflow, not the designer
    default = devs[0].id if devs else None
    from ..profile import workflows_without_spec_review

    ids = [m.id for m in devs]
    return DesignFinisher(
        _reviewer(request), git=runtime.ports.git, workflows=ids, default_workflow=default,
        no_spec_review=workflows_without_spec_review(ctx_of(request).workflows, ids),
    )


@router.post("/design/workflows/{workflow_id}/spec-review")
async def add_spec_review_step(workflow_id: str, request: Request) -> dict[str, object]:
    """Add the Spec review step to the workflow as a new version (#940). Idempotent: `changed` is false when it is there."""
    from ..profile import add_spec_review
    from ..workflows import WorkflowNotFound

    ctx = ctx_of(request)
    try:
        version, changed = await asyncio.to_thread(add_spec_review, ctx.project, ctx.workflows, workflow_id)
    except WorkflowNotFound as exc:
        raise ApiError(404, str(exc), "workflow_not_found") from exc
    except ValueError as exc:
        raise ApiError(409, str(exc), "workflow_not_standard") from exc
    return {"version": version, "changed": changed}


@router.post("/issues/{number}/design/split/propose")
async def propose_split(number: IssueParam, request: Request, option: str = "a", version: str | None = None) -> SplitProposal:
    """One ticket or several, drafted from the brief and the demo. A failed or paused draft is the one-ticket fallback."""
    try:
        return await _finisher(request).propose(number, option, version)
    except StudioError as exc:
        raise _api_error(exc) from exc


@router.post("/issues/{number}/design/finish")
async def finish_design(number: IssueParam, body: FinishRequest, request: Request) -> FinishResult:
    """Docs PR, tickets (blocked by the design issue; two or more under an umbrella), brain notes, then the run ends.
    A part that fails is reported and the run stays parked: send the same request again to do what is missing."""
    from ..runtime import librarian
    from ..runtime.redact import project_redactor
    from .workflow_routes import create_batch

    ctx = ctx_of(request)
    runtime = ctx.runtime
    assert runtime is not None

    async def create(tasks: list[NewTask], opts: CreateBatchOptions, existing: list[tuple[int, str]], umbrella: int | None):
        try:
            return await create_batch(ctx, tasks, opts, existing=existing, umbrella=umbrella)
        except HTTPException as exc:
            raise GithubFailed(str(exc.detail)) from exc

    async def relink(ticket: int, blockers: list[int]) -> list[int]:
        remote = runtime.ports.github
        if remote is None:
            return blockers
        left: list[int] = []
        for other in blockers:
            try:
                await asyncio.to_thread(remote.add_blocked_by, ticket, other)
            except Exception as exc:  # noqa: BLE001 - reported as still unlinked, the run stays parked
                log.warning("could not mark #%s as blocked by #%s: %s", ticket, other, exc)
                left.append(other)
        await runtime.sync_now()
        return left

    def notes(items: list[tuple[str, str]]) -> int:
        env = runtime._exec_env()  # type: ignore[attr-defined]  # noqa: SLF001
        repo = librarian.repo_name(env)
        if repo is None:
            return 0
        vault, red = librarian.vault_of(env), project_redactor(ctx.project)
        for title, text in items:
            vault.write_raw("inbox", title[:120], text, repo=repo, redactor=red)
        env.bus.brain()
        librarian.schedule(env, repo)
        return len(items)

    try:
        return await _finisher(request).finish(
            number, body, create_tickets=create, end_run=runtime.finish_design, write_notes=notes, relink=relink,  # type: ignore[arg-type]
        )
    except StudioError as exc:
        raise _api_error(exc) from exc
