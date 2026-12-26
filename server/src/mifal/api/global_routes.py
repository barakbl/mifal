"""Global HTTP API: health, repo registry, filesystem helpers, global settings, machine doctor, SSE
(docs/multirepo.md §6)."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Iterator

from pydantic import BaseModel
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi import Path as PathParam
from fastapi.responses import StreamingResponse

from .. import __version__
from .. import doctor as doctor_mod
from .. import home as home_mod
from .. import hub as hub_mod
from .. import templates as templates_mod
from .. import brain_stats as brain_stats_mod
from .. import challenger_numbers as challenger_numbers_mod
from .. import dashboard as dashboard_mod
from .. import dashboard_questions as dashboard_questions_mod
from .. import time_report as time_report_mod
from .. import features
from .. import fs_browse as fs_browse_mod
from .. import settings as settings_mod
from .. import skills as skills_mod
from ..runtime.ports import GitHubError
from ..self_update import SelfUpdater
from ..schemas import (
    BrainStats,
    ChallengerNumbers,
    ChallengerOwn,
    TimeReport,
    ApplySkillUpdateRequest,
    CheckSkillUpdatesRequest,
    RollbackSkillRequest,
    SkillUpdatePreview,
    SkillUpdateStatus,
    SkillUsageReport,
    REPO_ID_PATTERN,
    ActiveSkill,
    ApproveSkillRequest,
    PutSkillRulesRequest,
    SkillChatType,
    SkillRuleEntry,
    SKILL_ID_PATTERN,
    TYPE_ID_PATTERN,
    AddRepoRequest,
    AddRepoResult,
    AttentionList,
    ChatStatus,
    CreateWorkflowTypeRequest,
    DashboardResponse,
    DoctorReport,
    GlobalSettings,
    Health,
    LastRepoRequest,
    FolderListing,
    FolderVerdict,
    MkdirRequest,
    MkdirResult,
    PathCompletion,
    PathInspection,
    RepoList,
    RepoSummary,
    SkillDetail,
    SkillHubSearchResponse,
    SkillImportPreview,
    SkillImportRequest,
    SkillImportResult,
    SkillSource,
    SkillView,
    UpdateRepoRequest,
    UpdateSkillRequest,
    UpdateState,
    UpdateWorkflowTypeRequest,
    WorkflowTemplateInfo,
    WorkflowType,
)
from .deps import ApiError, RepoParam, get_hub
from .sse import SSE_HEADERS, event_stream

TypeIdParam = Annotated[str, PathParam(pattern=TYPE_ID_PATTERN)]
SkillIdParam = Annotated[str, PathParam(pattern=SKILL_ID_PATTERN)]

router = APIRouter(prefix="/api")


_CODE_DIR = Path(__file__).resolve().parents[1]


@lru_cache(maxsize=1)
def _code_commit() -> str:
    """HEAD of the checkout that holds this `mifal` package; "" when it is not a git checkout. Read once."""
    from ..tree_env import head_commit

    return head_commit(_CODE_DIR)


@router.get("/health")
def health(request: Request) -> Health:
    from .. import disk
    from .. import brain
    from ..home import home_dir, load_global_settings

    watchdog = getattr(request.app.state, "watchdog", None)
    return Health(
        version=__version__,
        brain_dir=str(brain.brain_dir(load_global_settings(get_hub(request).home).brain_dir)),
        disk_free_gb=round(disk.free_gb(home_dir()), 1),
        loop_lag_max_ms=watchdog.max_lag_ms() if watchdog is not None else 0.0,
        code_dir=str(_CODE_DIR), code_commit=_code_commit() or None,
    )


@router.get("/time-report")
def get_time_report(
    request: Request,
    repo: Annotated[list[str] | None, Query()] = None,
    last: Annotated[int, Query(ge=1, le=time_report_mod.MAX_LAST)] = time_report_mod.DEFAULT_LAST,
) -> TimeReport:
    """Where the time of the last N merged tickets went: phases per ticket, totals, medians, throughput (#351)."""
    return time_report_mod.build(get_hub(request), repo or [], last)


@router.get("/dashboard", response_model_by_alias=True)
def get_dashboard(
    request: Request,
    from_: Annotated[str | None, Query(alias="from")] = None,
    to: str | None = None,
    repo: Annotated[list[str] | None, Query()] = None,
    workflow: Annotated[list[str] | None, Query()] = None,
    status: str | None = None,
    kind: str | None = None,
    q: str | None = None,
    tz: str | None = None,
    limit: int | None = None,
    reason: str | None = None,
) -> DashboardResponse:
    """Runs of every registered repo in one payload: lanes, KPIs (with the previous window), series, breakdowns."""
    try:
        query = dashboard_mod.make_query(from_, to, tz, repo or [], workflow or [], status, kind, q, limit, reason)
    except dashboard_mod.DashboardError as exc:
        raise HTTPException(422, str(exc)) from exc
    return dashboard_mod.build_dashboard(get_hub(request), query)


@router.get("/dashboard/questions")
def get_question_numbers(
    request: Request,
    from_: Annotated[str | None, Query(alias="from")] = None,
    to: str | None = None,
    repo: Annotated[list[str] | None, Query()] = None,
    tz: str | None = None,
) -> dict[str, Any]:
    """#1473: "Are the recommendations good?" and "Are the questions clear?": counted by code from the stored answer rounds;
    every count carries the list of questions behind it. 422 on a bad window or time zone."""
    try:
        query = dashboard_mod.make_query(from_, to, tz, repo or [], [], None, None, None, None)
    except dashboard_mod.DashboardError as exc:
        raise HTTPException(422, str(exc)) from exc
    return dashboard_questions_mod.build(get_hub(request), query, lambda ctx: dashboard_mod._overlapping(ctx, query, query.from_))  # noqa: SLF001


@router.get("/dashboard/brain", response_model_by_alias=True)
def get_brain_stats(
    request: Request,
    from_: Annotated[str | None, Query(alias="from")] = None,
    to: str | None = None,
    repo: Annotated[list[str] | None, Query()] = None,
    tz: str | None = None,
    list_: Annotated[str | None, Query(alias="list")] = None,
) -> BrainStats:
    """What entered and left the brain, what was refused, what waits, whether the notes help and whether the judge is
    right (#1357). With `list=<key>` the rows behind that one number come back in `items`. 422 on a bad window, time
    zone or list key."""
    if list_ is not None and list_ not in brain_stats_mod.KEYS:
        raise HTTPException(422, f"`list` is not one of the numbers: {list_!r}")
    try:
        query = dashboard_mod.make_query(from_, to, tz, repo or [], [], None, None, None, None)
    except dashboard_mod.DashboardError as exc:
        raise HTTPException(422, str(exc)) from exc
    return brain_stats_mod.build(get_hub(request), query, list_)


@router.get("/dashboard/challenger", response_model_by_alias=True)
def get_challenger_numbers(
    request: Request,
    from_: Annotated[str | None, Query(alias="from")] = None,
    to: str | None = None,
    repo: Annotated[list[str] | None, Query()] = None,
    tz: str | None = None,
    bucket: str = "week",
) -> ChallengerNumbers:
    """The five Challenger numbers per repo and for all repos, this period against the previous one (#1214). 404
    `feature_off` while `mifal-1204-challenger` is off; 422 on a bad window, time zone or bucket."""
    hub = get_hub(request)
    if not features.is_on(challenger_numbers_mod.TOGGLE, hub.home):
        raise ApiError(
            404, f"error: the Challenger is off. next: turn on {challenger_numbers_mod.TOGGLE} on the Toggles page",
            "feature_off",
        )
    if bucket not in ("week", "day"):
        raise HTTPException(422, "`bucket` must be week or day")
    try:
        query = dashboard_mod.make_query(from_, to, tz, repo or [], [], None, None, None, None)
    except dashboard_mod.DashboardError as exc:
        raise HTTPException(422, str(exc)) from exc
    return challenger_numbers_mod.build(hub, query, bucket)


@router.get("/dashboard/challenger/own", response_model=ChallengerOwn)
def get_challenger_own(
    request: Request,
    repo: Annotated[list[str] | None, Query()] = None,
    days: Annotated[int, Query(ge=1, le=365)] = 30,
) -> ChallengerOwn:
    """The Challenger's own numbers summed over the selected repos (none = all): counts, the oldest card waiting for the
    owner and the gains, measured and estimated apart (#1203). 404 `feature_off` while the toggle is off."""
    hub = get_hub(request)
    if not features.is_on(challenger_numbers_mod.TOGGLE, hub.home):
        raise ApiError(
            404, f"error: the Challenger is off. next: turn on {challenger_numbers_mod.TOGGLE} on the Toggles page",
            "feature_off",
        )
    return challenger_numbers_mod.own(hub, repo or [], days, datetime.now(timezone.utc))


@router.get("/attention")
async def get_attention(request: Request, repo: str | None = None) -> AttentionList:
    """Everything that waits for the owner, across all repos (docs/attention.md). No GitHub call."""
    hub = get_hub(request)
    if repo is not None:
        hub.state(repo)  # RepoNotFound -> 404 like every repo route
    return await hub.attention_shared(repo)


# -- registry ------------------------------------------------------------------------------------


@router.get("/repos")
async def list_repos(request: Request) -> RepoList:
    return await get_hub(request).summaries_shared()


@router.post("/repos", status_code=201)
async def add_repo(body: AddRepoRequest, request: Request) -> AddRepoResult:
    return await get_hub(request).add(body)


@router.get("/repos/{repo}")
def get_repo(repo: RepoParam, request: Request) -> RepoSummary:
    return get_hub(request).summary(repo)


@router.patch("/repos/{repo}")
async def update_repo(repo: RepoParam, body: UpdateRepoRequest, request: Request) -> RepoSummary:
    return await get_hub(request).update(repo, body)


@router.delete("/repos/{repo}", status_code=204)
async def remove_repo(repo: RepoParam, request: Request) -> Response:
    await get_hub(request).remove(repo)
    return Response(status_code=204)


@router.put("/last-repo", status_code=204)
def put_last_repo(body: LastRepoRequest, request: Request) -> Response:
    get_hub(request).set_last_repo(body.id)
    return Response(status_code=204)


# -- workflow types (docs/workflows.md §3) ----------------------------------------------------------


def _types_changed(request: Request) -> None:
    get_hub(request).bus.publish({"type": "types"})


@router.get("/workflow-types")
def list_workflow_types(request: Request) -> list[WorkflowType]:
    return home_mod.list_types(get_hub(request).home)


@router.get("/workflow-templates")
def list_workflow_templates(
    type: Annotated[str | None, Query(pattern=TYPE_ID_PATTERN)] = None,
) -> list[WorkflowTemplateInfo]:
    return templates_mod.list_templates(type)


@router.post("/workflow-types", status_code=201)
def create_workflow_type(body: CreateWorkflowTypeRequest, request: Request) -> WorkflowType:
    try:
        created = home_mod.create_type(get_hub(request).home, body)
    except home_mod.TypeExists as exc:
        raise ApiError(409, str(exc), "type_exists") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    _types_changed(request)
    return created


@router.patch("/workflow-types/{type_id}")
def update_workflow_type(type_id: TypeIdParam, body: UpdateWorkflowTypeRequest, request: Request) -> WorkflowType:
    try:
        updated = home_mod.update_type(get_hub(request).home, type_id, body)
    except home_mod.TypeNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    _types_changed(request)
    return updated


@router.delete("/workflow-types/{type_id}", status_code=204)
def delete_workflow_type(type_id: TypeIdParam, request: Request) -> Response:
    hub = get_hub(request)
    try:
        current = home_mod.get_type(hub.home, type_id)
    except home_mod.TypeNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    if current.builtin:
        raise ApiError(409, str(home_mod.TypeBuiltin(type_id)), "type_builtin")
    used_by = hub_mod.type_usage(hub, type_id)
    if used_by:
        raise ApiError(
            409, f"workflow type {type_id!r} is used by {len(used_by)} workflow(s)", "type_in_use",
            used_by=[u.model_dump() for u in used_by],
        )
    try:
        home_mod.delete_type(hub.home, type_id)
    except home_mod.TypeNotFound as exc:
        raise HTTPException(404, str(exc)) from exc
    _types_changed(request)
    return Response(status_code=204)


# -- skills library (docs/skills.md) ---------------------------------------------------------------


@contextmanager
def _skill_errors() -> Iterator[None]:
    """SkillError carries its status; a failed GitHub call is a bad gateway (404 when the repo or ref is missing)."""
    try:
        yield
    except skills_mod.SkillError as exc:
        raise ApiError(exc.status, str(exc), exc.reason) from exc
    except GitHubError as exc:
        raise ApiError(404 if "HTTP 404" in str(exc) else 502, str(exc), "github_error") from exc


@router.get("/skills")
def list_skills(request: Request) -> list[SkillView]:
    return skills_mod.list_skills(get_hub(request).home)


@router.get("/skills/hub/search")
async def search_hub_skills(q: Annotated[str, Query(max_length=100)] = "") -> SkillHubSearchResponse:
    """Type-ahead search of skills-hub.ai. A hub failure is a 400 with a readable message; nothing is stored."""
    from .. import skill_hub

    with _skill_errors():
        return await asyncio.to_thread(skill_hub.search, q)


@router.post("/skills/import/preview")
async def preview_skill_import(body: SkillSource, request: Request) -> SkillImportPreview:
    """What a source contains: every folder with a SKILL.md, with its frontmatter name and description."""
    with _skill_errors():
        return await asyncio.to_thread(skills_mod.preview_import, get_hub(request).home, body)


@router.post("/skills/import")
async def import_skills(body: SkillImportRequest, request: Request) -> SkillImportResult:
    with _skill_errors():
        return await skills_mod.import_skills(get_hub(request).home, body.source, body.picks)


@router.get("/skills/rules")
def list_skill_rules(request: Request) -> list[SkillRuleEntry]:
    return skills_mod.list_rules(get_hub(request).home)


@router.get("/skills/active")
def active_skills(
    request: Request,
    repo: Annotated[str, Query(min_length=1, max_length=200, pattern=REPO_ID_PATTERN)],
    chat: SkillChatType,
) -> list[ActiveSkill]:
    """The skills that are on for one repo and chat type (chats and Telegram call `skills.active_for`)."""
    home = get_hub(request).home
    with _skill_errors():
        if not features.is_on("mifal-139-skill-buttons", home):  # the toggle is Off: the old path
            return skills_mod.grill_only(home, chat)
        return [a for a in skills_mod.active_for(home, repo, chat) if a.skill.id not in skills_mod.MODE_SKILL_IDS]


@router.post("/skills/updates/check")
async def check_skill_updates(body: CheckSkillUpdatesRequest, request: Request) -> list[SkillUpdateStatus]:
    """The person asked: compare all skills (or `ids`) with their sources. Nothing is stored."""
    home = get_hub(request).home
    with _skill_errors():
        skills_mod.require_updates_on(home)  # toggle mifal-141-skill-updates
        return await asyncio.to_thread(skills_mod.check_updates, home, body.ids)


@router.get("/skills/usage")
def skill_usage(request: Request, days: int = 30) -> SkillUsageReport:
    home = get_hub(request).home
    with _skill_errors():
        skills_mod.require_updates_on(home)
        return skills_mod.usage_report(home, days)


@router.post("/skills/{skill_id}/update/preview")
async def preview_skill_update(skill_id: SkillIdParam, request: Request) -> SkillUpdatePreview:
    home = get_hub(request).home
    with _skill_errors():
        skills_mod.require_updates_on(home)
        return await skills_mod.preview_update(home, skill_id)


@router.post("/skills/{skill_id}/update")
async def apply_skill_update(skill_id: SkillIdParam, body: ApplySkillUpdateRequest, request: Request) -> SkillView:
    home = get_hub(request).home
    with _skill_errors():
        skills_mod.require_updates_on(home)
        return await skills_mod.apply_update(home, skill_id, body)


@router.post("/skills/{skill_id}/rollback")
async def rollback_skill(skill_id: SkillIdParam, body: RollbackSkillRequest, request: Request) -> SkillView:
    home = get_hub(request).home
    with _skill_errors():
        skills_mod.require_updates_on(home)
        return await skills_mod.rollback_skill(home, skill_id, body.version)


@router.put("/skills/{skill_id}/rules")
def put_skill_rules(skill_id: SkillIdParam, body: PutSkillRulesRequest, request: Request) -> list[SkillRuleEntry]:
    with _skill_errors():
        return skills_mod.put_rules(get_hub(request).home, skill_id, body.rules)


@router.post("/skills/{skill_id}/approve")
def approve_skill(skill_id: SkillIdParam, body: ApproveSkillRequest, request: Request) -> SkillView:
    with _skill_errors():
        return skills_mod.approve_skill(get_hub(request).home, skill_id, body)


@router.get("/skills/{skill_id}")
def get_skill(skill_id: SkillIdParam, request: Request) -> SkillDetail:
    with _skill_errors():
        return skills_mod.get_skill(get_hub(request).home, skill_id)


@router.patch("/skills/{skill_id}")
def update_skill(skill_id: SkillIdParam, body: UpdateSkillRequest, request: Request) -> SkillView:
    with _skill_errors():
        return skills_mod.update_skill(get_hub(request).home, skill_id, body)


@router.delete("/skills/{skill_id}", status_code=204)
def delete_skill(skill_id: SkillIdParam, request: Request) -> Response:
    with _skill_errors():
        skills_mod.delete_skill(get_hub(request).home, skill_id)
    return Response(status_code=204)


# -- filesystem ----------------------------------------------------------------------------------


@router.get("/fs/complete")
def fs_complete(prefix: Annotated[str, Query(max_length=4096)] = "") -> PathCompletion:
    return hub_mod.complete_path(prefix)


@router.get("/fs/inspect")
def fs_inspect(request: Request, path: Annotated[str, Query(min_length=1, max_length=4096)]) -> PathInspection:
    return hub_mod.inspect_path(path, get_hub(request))


@contextmanager
def _fs_errors() -> Iterator[None]:
    try:
        yield
    except fs_browse_mod.FsError as exc:
        raise ApiError(exc.status, exc.message, exc.reason) from None


@router.get("/fs/browse")
def fs_browse(
    request: Request, path: Annotated[str, Query(max_length=4096)] = "", show_hidden: bool = False
) -> FolderListing:
    hub = get_hub(request)
    with _fs_errors():
        return fs_browse_mod.browse(hub.home, hub._all_rows(), path, show_hidden)


@router.post("/fs/mkdir", status_code=201)
def fs_mkdir(body: MkdirRequest) -> MkdirResult:
    with _fs_errors():
        return fs_browse_mod.mkdir(body.parent, body.name)


@router.get("/fs/verdict")
def fs_verdict(request: Request, path: Annotated[str, Query(min_length=1, max_length=4096)]) -> FolderVerdict:
    with _fs_errors():
        return fs_browse_mod.verdict(get_hub(request)._all_rows(), path)


# -- settings + doctor ---------------------------------------------------------------------------


@router.get("/settings")
def get_settings(request: Request) -> GlobalSettings:
    return home_mod.load_global_settings(get_hub(request).home)


@router.put("/settings")
async def put_settings(body: GlobalSettings, request: Request) -> GlobalSettings:  # on the loop: notify() wakes asyncio events
    hub = get_hub(request)
    merged = settings_mod.keep_unsent(home_mod.load_global_settings(hub.home), body)  # a field the page did not send keeps its value
    conflict = settings_mod.tip_conflict(merged.tip_effort, merged.tip_model)  # #1350: one comparison at a time
    if conflict:
        raise HTTPException(409, conflict)
    saved = home_mod.save_global_settings(hub.home, merged)
    hub.slots.notify()  # a larger global cap lets waiting repos start now, not on their next tick
    for ctx in hub.contexts():
        ctx.bus.runtime()
        ctx.bus.board()  # the paused banner
        if ctx.runtime is not None:
            ctx.runtime.wake()  # clearing "Pause all deploys" releases the verify runs it held
    hub.bus.repos()
    await hub.chat.reload()  # the Telegram toggle takes effect now
    return saved


@router.get("/chat/status")
def chat_status(request: Request) -> ChatStatus:
    return get_hub(request).chat.status()


@router.post("/chat/reload")
async def chat_reload(request: Request) -> ChatStatus:
    """Re-read `~/.mifal/.env`, restart the chat services and test them (getMe), without touching any setting."""
    return await get_hub(request).chat.reload_and_check()


class ApplyUpdateRequest(BaseModel):
    #: "Update now": restart even though runs are running (interrupted runs are recovered on start)
    force: bool = False
    #: "Update & restart now": fetch, pull and rebuild when there is something new, stop running runs gracefully
    #: and always restart (they resume on start)
    restart: bool = False


@router.get("/update")
def get_update(request: Request) -> UpdateState:
    return get_hub(request).updater.state()


@router.post("/update/apply", status_code=202)
async def apply_update(body: ApplyUpdateRequest, request: Request) -> UpdateState:
    updater = get_hub(request).updater
    try:
        await updater.apply(force=body.force, restart=body.restart)
    except SelfUpdater.NotApplicable as exc:
        raise ApiError(409, str(exc), "no_update") from exc
    return updater.state()


@router.get("/doctor")
def get_doctor() -> DoctorReport:
    return doctor_mod.run_machine()


# -- live events ---------------------------------------------------------------------------------


@router.get("/events")
async def events(request: Request) -> StreamingResponse:
    stream = event_stream(get_hub(request).bus, request.is_disconnected, request.app.state.stopping)
    return StreamingResponse(stream, media_type="text/event-stream", headers=SSE_HEADERS)
