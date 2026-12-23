"""Per-repo workflow endpoints under `/api/repos/{repo}` (docs/workflows.md §6): CRUD, versions, activation, drafts,
per-workflow boards, issue move + claim."""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi import Path as PathParam
from fastapi.responses import JSONResponse
from sqlmodel import Session, col, select

from .. import autonomy as autonomy_mod
from .. import model_override as model_mod
from .. import board as board_mod
from .. import triage as triage_mod
from .. import checks, graph, templates
from .. import home as home_mod
from ..db import IssueRow, RunRow
from .. import base_health, merge_manager, merge_tests_default, prod_verify, risk_preview
from .. import settings as settings_mod
from .. import premortem
from ..draft_chat import DraftChatError, run_draft_chat
from ..grill import GrillError, run_finish, run_questions, run_research
from ..hub import RepoContext
from ..skill_runner import SkillRefused
from ..runtime.design_state import design_marker
from ..runtime.toggle_plan import toggle_label
from ..importer import import_workflow
from ..runtime.coder_tip import family as model_family
from ..runtime import origin
from ..runtime.paths import RuntimePaths
from ..tailscale import LOGIN_HEADER
from ..runtime.runindex import append_event
from ..runtime.sync import seed_issue
from ..runtime.engine import ActivationFailed, WorkflowInactive
from ..runtime.ports import GitHubError
from ..runtime.status_comment import UMBRELLA_MARKER
from ..schemas import (
    AutonomySettings,
    IssueAutonomy,
    IssueAutonomyBody,
    IssueModel,
    IssueModelBody,
    Effort,
    ModelEffort,
    ModelEstimate,
    ModelFamily,
    RiskPreview,
    RiskPreviewRequest,
    RiskRules,
    BaseHealthOverride,
    MAX_NEW_ISSUE_TITLE,
    WORKFLOW_ID_PATTERN,
    ActivationError,
    BatchItem,
    Board,
    ClaimIssueRequest,
    CreatedIssue,
    CreatedIssues,
    CreateIssueRequest,
    SuggestBoardRequest,
    SuggestBoardResponse,
    CreateBatchOptions,
    CreateIssuesRequest,
    NewTask,
    ToggleMode,
    UpdateIssueRequest,
    CreateWorkflowCopy,
    CreateWorkflowEmpty,
    CreateWorkflowImport,
    CreateWorkflowRequest,
    CreateWorkflowTemplate,
    DraftChatRequest,
    DraftChatResponse,
    DraftSaved,
    GrillFinishRequest,
    GrillFinishResponse,
    GrillQuestionsRequest,
    GrillQuestionsResponse,
    GrillResearchRequest,
    GrillResearchResponse,
    MergeRequest,
    MergeCheckNames,
    MergeRules,
    ProdVerifyModeBody,
    ProdVerifySettings,
    MergeRunResult,
    MoveIssueRequest,
    ReviewedRequest,
    PublishRequest,
    SetActiveVersionRequest,
    UpdateWorkflowRequest,
    ValidationIssue,
    WorkflowChatRequest,
    WorkflowChatResponse,
    WorkflowCounts,
    WorkflowDetail,
    WorkflowGraph,
    WorkflowMeta,
    WorkflowSummary,
    WorkflowVersion,
)
from ..util import utc_now_iso
from ..workflow_chat import WorkflowChatError, run_workflow_chat
from ..workflows import (
    VersionNotFound,
    WorkflowExists,
    WorkflowNotFound,
    WorkflowStore,
)
from .deps import ApiError, CreatedNotPlaced, ctx_of, get_hub, resolve_ctx
from .runtime_routes import _runtime, issue_error_response, refuse_stale

WorkflowParam = Annotated[str, PathParam(pattern=WORKFLOW_ID_PATTERN)]
VersionParam = Annotated[int, PathParam(ge=1)]
IssueParam = Annotated[int, PathParam(ge=1)]

log = logging.getLogger("mifal.api")

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])

MAX_ERRORS_IN_DETAIL = 3


# -- helpers -----------------------------------------------------------------------------------


def _store(request: Request) -> WorkflowStore:
    return ctx_of(request).workflows


def _publish_workflows(ctx: RepoContext) -> None:
    ctx.bus.workflows()
    ctx.bus.board()  # workflow=None: every board of the repo
    ctx.bus.parent.repos()  # overview cards carry per-workflow counts


def _activation_error(label: str, issues: list[ValidationIssue]) -> JSONResponse:
    errors = [i for i in issues if i.severity == "error"]
    shown = "; ".join(i.message for i in errors[:MAX_ERRORS_IN_DETAIL])
    more = len(errors) - MAX_ERRORS_IN_DETAIL
    if more > 0:
        shown += f"; and {more} more"
    s = "" if len(errors) == 1 else "s"
    body = ActivationError(detail=f"Workflow {label!r} has {len(errors)} error{s}: {shown}", issues=issues)
    return JSONResponse(status_code=422, content=body.model_dump(mode="json"))


class _Invalid(Exception):
    def __init__(self, response: JSONResponse) -> None:
        self.response = response


def _validate(ctx: RepoContext, label: str, graph_: WorkflowGraph) -> list[ValidationIssue]:
    return graph.validate_for_activation(ctx.project, ctx.engine, graph_)


def _require_known_type(type_id: str, request: Request) -> None:
    if not any(t.id == type_id for t in home_mod.list_types(get_hub(request).home)):
        raise HTTPException(422, f"unknown workflow type {type_id!r}")


def _claimed_count(ctx: RepoContext, workflow_id: str) -> int:
    with Session(ctx.engine) as session:
        rows = session.exec(select(IssueRow).where(IssueRow.workflow_id == workflow_id)).all()
    return sum(1 for r in rows if r.state == "open")


def _counts_by_id(request_hub, ctx: RepoContext) -> dict[str, WorkflowCounts]:
    return {c.workflow: c for c in request_hub._counts(ctx)[1]}


def summarize(
    ctx: RepoContext, meta: WorkflowMeta, counts: dict[str, WorkflowCounts]
) -> WorkflowSummary:
    store = ctx.workflows
    versions = store.versions(meta.id)
    draft = store.draft(meta.id)
    latest = store.latest(meta.id)
    issues: list[ValidationIssue] = []
    active = store.active(meta.id)
    if active is not None:
        issues = [i for i in _validate(ctx, meta.name, active.graph)]
    if latest is not None:
        node_count = len(latest.graph.nodes)
    elif draft is not None:
        node_count = len(draft[0].nodes)
    else:
        node_count = 0
    return WorkflowSummary(
        meta=meta,
        latest_version=versions[-1].version if versions else None,
        has_draft=draft is not None,
        draft_updated_at=draft[1] if draft else None,
        node_count=node_count,
        counts=counts.get(meta.id) or WorkflowCounts(
            workflow=meta.id, name=meta.name, type=meta.type, active_version=meta.active_version
        ),
        issues=issues,
    )


def detail_of(
    request: Request, workflow_id: str, *, skipped: list[str] | None = None
) -> WorkflowDetail:
    ctx = ctx_of(request)
    store = ctx.workflows
    meta = store.meta(workflow_id)
    summary = summarize(ctx, meta, _counts_by_id(get_hub(request), ctx))
    draft = store.draft(workflow_id)
    latest = store.latest(workflow_id)
    return WorkflowDetail(
        **summary.model_dump(),
        versions=store.versions(workflow_id),
        draft=draft[0] if draft else None,
        latest=latest.graph if latest else None,
        import_skipped=skipped or [],
    )


# -- list / create / get / patch / delete ------------------------------------------------------


@router.get("/workflows")
def list_workflows(request: Request) -> list[WorkflowSummary]:
    ctx = ctx_of(request)
    store = ctx.workflows
    counts = _counts_by_id(get_hub(request), ctx)
    out: list[WorkflowSummary] = []
    for m in store.list():
        try:
            out.append(summarize(ctx, m, counts))
        except WorkflowNotFound:  # deleted while we listed
            continue
    out.sort(key=lambda s: (s.meta.active_version is None, s.meta.name.lower()))
    return out


@router.post("/workflows", status_code=201)
def create_workflow(body: CreateWorkflowRequest, request: Request) -> WorkflowDetail:
    ctx = ctx_of(request)
    store = ctx.workflows
    _require_known_type(body.type, request)
    if store.exists(body.id):
        raise ApiError(409, f"workflow {body.id!r} already exists", "workflow_exists")
    skipped: list[str] = []
    graph_: WorkflowGraph | None = None
    if isinstance(body, CreateWorkflowEmpty):
        graph_ = None
    elif isinstance(body, CreateWorkflowTemplate):
        with Session(ctx.engine) as session:
            ids = {c.path: c.id for c in checks.scan_checks(ctx.project, session) if c.id}
        try:
            graph_ = templates.load_template(body.type, ids, body.template)
        except templates.UnknownTemplate as exc:
            raise ApiError(422, str(exc), "unknown_template") from exc
        if graph_ is None:
            raise HTTPException(422, f"workflow type {body.type!r} has no template")
    elif isinstance(body, CreateWorkflowCopy):
        if not store.exists(body.copy_from):
            raise HTTPException(404, f"workflow {body.copy_from!r} not found")
        source = store.latest(body.copy_from)
        graph_ = source.graph if source else None
        if graph_ is None:
            draft = store.draft(body.copy_from)
            graph_ = draft[0] if draft else None
    elif isinstance(body, CreateWorkflowImport):
        try:  # RepoNotFound 404 / RepoUnavailable 409 are mapped by the app
            _, skipped = import_workflow(get_hub(request), ctx, body)
        except (WorkflowNotFound, VersionNotFound) as exc:
            raise HTTPException(
                404, f"workflow {body.from_workflow!r} not found in repo {body.from_repo!r}"
            ) from exc
        except WorkflowExists as exc:
            raise ApiError(409, f"workflow {body.id!r} already exists", "workflow_exists") from exc
        _publish_workflows(ctx)
        return detail_of(request, body.id, skipped=skipped)
    else:
        graph_ = body.graph  # CreateWorkflowContent
    meta = WorkflowMeta(
        id=body.id, name=body.name, description=body.description, type=body.type, created_at=utc_now_iso(),
        active_version=None,
    )
    try:
        store.create(meta, graph_)
    except WorkflowExists as exc:  # lost a race
        raise ApiError(409, f"workflow {body.id!r} already exists", "workflow_exists") from exc
    if isinstance(body, CreateWorkflowTemplate) and graph_ is not None:
        templates.ensure_template_files(ctx.project, graph_)  # seed agent files a pre-phase-5 repo lacks
    _publish_workflows(ctx)
    return detail_of(request, body.id, skipped=skipped)


@router.get("/workflows/{workflow_id}")
def get_workflow(workflow_id: WorkflowParam, request: Request) -> WorkflowDetail:
    return detail_of(request, workflow_id)


@router.patch("/workflows/{workflow_id}")
def patch_workflow(workflow_id: WorkflowParam, body: UpdateWorkflowRequest, request: Request) -> WorkflowDetail:
    ctx = ctx_of(request)
    if body.type is not None:
        _require_known_type(body.type, request)
    _store(request).update_meta(
        workflow_id, name=body.name, description=body.description, type=body.type, filter_labels=body.filter_labels,
        backlog=body.backlog,
    )
    _publish_workflows(ctx)
    return detail_of(request, workflow_id)


@router.delete("/workflows/{workflow_id}", status_code=204)
def delete_workflow(workflow_id: WorkflowParam, request: Request) -> Response:
    ctx = ctx_of(request)
    store = ctx.workflows
    meta = store.meta(workflow_id)
    if meta.active_version is not None:
        raise ApiError(409, f"workflow {workflow_id!r} is active: deactivate it first", "workflow_active")
    claimed = _claimed_count(ctx, workflow_id)
    if claimed:
        raise ApiError(
            409, f"workflow {workflow_id!r} still has {claimed} claimed issue(s): move them first", "workflow_claimed"
        )
    store.delete(workflow_id)
    _publish_workflows(ctx)
    return Response(status_code=204)


# -- versions ----------------------------------------------------------------------------------


@router.get("/workflows/{workflow_id}/versions/{n}")
def get_version(workflow_id: WorkflowParam, n: VersionParam, request: Request) -> WorkflowVersion:
    return _store(request).version(workflow_id, n)


async def _activate(ctx: RepoContext, workflow_id: str, version: int | None) -> None:
    """Sets the active version through the engine (drain on None); without an engine, straight in the store."""
    runtime = ctx.runtime
    if runtime is not None:
        try:
            await runtime.set_active_version(workflow_id, version)
        except ActivationFailed as exc:  # validated by the caller already; a race with a file change
            raise _Invalid(_activation_error(workflow_id, exc.issues)) from exc
    else:
        ctx.workflows.set_active(workflow_id, version)


@router.post("/workflows/{workflow_id}/versions", status_code=201, response_model=WorkflowDetail)
async def publish_version(workflow_id: WorkflowParam, body: PublishRequest, request: Request) -> Response | WorkflowDetail:
    ctx = ctx_of(request)
    store = ctx.workflows
    meta = store.meta(workflow_id)
    if body.activate:
        issues = await asyncio.to_thread(_validate, ctx, meta.name, body.graph)
        if any(i.severity == "error" for i in issues):
            return _activation_error(meta.name, issues)  # type: ignore[return-value]
    version = store.publish(workflow_id, body.graph, body.note)
    if body.activate:
        await _activate(ctx, workflow_id, version.version)
    _publish_workflows(ctx)
    return detail_of(request, workflow_id)


@router.post("/workflows/{workflow_id}/versions/{n}/restore")
def restore_version(workflow_id: WorkflowParam, n: VersionParam, request: Request) -> WorkflowDetail:
    ctx = ctx_of(request)
    _store(request).restore(workflow_id, n)
    ctx.bus.workflows()
    return detail_of(request, workflow_id)


@router.put("/workflows/{workflow_id}/active", response_model=WorkflowDetail)
async def set_active(workflow_id: WorkflowParam, body: SetActiveVersionRequest, request: Request) -> Response | WorkflowDetail:
    ctx = ctx_of(request)
    store = ctx.workflows
    meta = store.meta(workflow_id)
    if body.version is not None:
        version = store.version(workflow_id, body.version)
        issues = await asyncio.to_thread(_validate, ctx, meta.name, version.graph)
        if any(i.severity == "error" for i in issues):
            return _activation_error(meta.name, issues)  # type: ignore[return-value]
    await _activate(ctx, workflow_id, body.version)
    _publish_workflows(ctx)
    return detail_of(request, workflow_id)


# -- draft -------------------------------------------------------------------------------------


@router.put("/workflows/{workflow_id}/draft")
def put_draft(workflow_id: WorkflowParam, body: WorkflowGraph, request: Request) -> DraftSaved:
    ctx = ctx_of(request)
    saved = DraftSaved(draft_updated_at=_store(request).put_draft(workflow_id, body))
    ctx.bus.workflows()
    return saved


@router.delete("/workflows/{workflow_id}/draft", status_code=204)
def delete_draft(workflow_id: WorkflowParam, request: Request) -> Response:
    ctx = ctx_of(request)
    _store(request).delete_draft(workflow_id)
    ctx.bus.workflows()
    return Response(status_code=204)


@router.post("/workflows/{workflow_id}/chat")
async def workflow_chat(workflow_id: WorkflowParam, body: WorkflowChatRequest, request: Request) -> WorkflowChatResponse:
    """The editor's chat: tips and an optional edit proposal for the graph the client sends. Nothing is saved."""
    ctx = ctx_of(request)
    ctx.workflows.meta(workflow_id)  # 404
    runtime = _runtime(request)
    settings = settings_mod.load_settings(ctx.project)
    try:
        return await run_workflow_chat(
            ctx.project, settings, runtime.ports.agents, body, ctx.engine, home=get_hub(request).home, repo_id=ctx.id,
        )
    except SkillRefused as exc:
        raise ApiError(exc.status, str(exc), exc.reason) from exc
    except WorkflowChatError as exc:
        raise HTTPException(502, f"The planner could not answer: {exc}") from exc


# -- board + issues ----------------------------------------------------------------------------


@router.get("/workflows/{workflow_id}/board")
async def get_workflow_board(workflow_id: WorkflowParam, request: Request) -> Board:
    ctx = ctx_of(request)
    runtime = _runtime(request)
    ctx.workflows.meta(workflow_id)  # 404
    runtime.note_activity("board")  # opening the board: the repo goes back to the normal pace
    try:
        return await asyncio.to_thread(board_mod.build_board, ctx.project, ctx.engine, runtime, workflow_id)
    except WorkflowInactive as exc:
        raise _inactive(exc) from exc


@router.get("/workflows/{workflow_id}/merge-rules")
def get_merge_rules(workflow_id: WorkflowParam, request: Request) -> MergeRules:
    ctx = ctx_of(request)
    ctx.workflows.meta(workflow_id)  # 404
    gh = ctx.runtime.ports.github if ctx.runtime is not None else None
    return merge_manager.get_rules(ctx.engine, workflow_id, merge_manager.viewer_login(gh), merge_manager.global_defaults(ctx.project))


@router.get("/workflows/{workflow_id}/merge-rules/check-names")
def get_merge_check_names(workflow_id: WorkflowParam, request: Request) -> MergeCheckNames:
    """Check names on the base branch head, to suggest as `required_checks`. Empty when GitHub can't be asked."""
    ctx = ctx_of(request)
    ctx.workflows.meta(workflow_id)  # 404
    port = ctx.runtime.ports.github if ctx.runtime is not None else None
    if port is None:
        return MergeCheckNames()
    try:
        found = merge_manager.counted(port.list_checks(port.get_ref_sha(port.default_branch())))
    except GitHubError:
        log.warning("could not list the base branch checks", exc_info=True)
        return MergeCheckNames()
    return MergeCheckNames(names=sorted({c.name for c in found})[:30])


@router.put("/workflows/{workflow_id}/merge-rules")
def put_merge_rules(workflow_id: WorkflowParam, body: MergeRules, request: Request) -> MergeRules:
    ctx = ctx_of(request)
    ctx.workflows.meta(workflow_id)  # 404
    merge_manager.set_rules(ctx.engine, workflow_id, body, merge_manager.global_defaults(ctx.project))
    merge_tests_default.refresh(ctx.project, ctx.engine)  # required checks make the default "In GitHub CI only"
    gh = ctx.runtime.ports.github if ctx.runtime is not None else None
    return merge_manager.get_rules(ctx.engine, workflow_id, merge_manager.viewer_login(gh), merge_manager.global_defaults(ctx.project))


@router.get("/risk-rules")
def get_risk_rules(request: Request) -> RiskRules:
    return merge_manager.get_risk_rules(ctx_of(request).engine)


@router.put("/risk-rules")
def put_risk_rules(body: RiskRules, request: Request) -> RiskRules:
    return merge_manager.set_risk_rules(ctx_of(request).engine, body)


@router.post("/risk-rules/preview")
async def preview_risk_rules(body: RiskPreviewRequest, request: Request) -> RiskPreview:
    """What the rules (saved or not) would have done to the merged PRs of the last 30 days."""
    ctx = ctx_of(request)
    adapter = ctx.runtime.ports.github if ctx.runtime is not None else None
    return await asyncio.to_thread(risk_preview.build, ctx.project, ctx.engine, adapter, body.rules, body.refresh)


def _prod_verify_settings(ctx: RepoContext, workflow_id: str) -> ProdVerifySettings:
    try:
        graph = ctx.workflows.active(workflow_id)
    except WorkflowNotFound:
        graph = None
    has_node = prod_verify.verify_node(graph.graph if graph is not None else None) is not None
    return ProdVerifySettings(
        mode=prod_verify.get_mode(ctx.engine, workflow_id),
        available=has_node and prod_verify.prod_ready(ctx.project),
        paused=prod_verify.deploys_paused(ctx.project),
    )


@router.get("/workflows/{workflow_id}/prod-verify")
def get_prod_verify(workflow_id: WorkflowParam, request: Request) -> ProdVerifySettings:
    """The board's Prod verify autonomy (Off / Ask before deploy / Auto), docs/prod.md."""
    ctx = ctx_of(request)
    ctx.workflows.meta(workflow_id)  # 404
    return _prod_verify_settings(ctx, workflow_id)


@router.put("/workflows/{workflow_id}/prod-verify")
def put_prod_verify(workflow_id: WorkflowParam, body: ProdVerifyModeBody, request: Request) -> ProdVerifySettings:
    ctx = ctx_of(request)
    ctx.workflows.meta(workflow_id)  # 404
    prod_verify.set_mode(ctx.engine, workflow_id, body.mode)
    ctx.bus.board(workflow_id)
    return _prod_verify_settings(ctx, workflow_id)


@router.get("/workflows/{workflow_id}/autonomy")
def get_autonomy(workflow_id: WorkflowParam, request: Request) -> AutonomySettings:
    """The board's default autonomy level for its tickets (issue #622, docs/autonomy.md)."""
    ctx = ctx_of(request)
    ctx.workflows.meta(workflow_id)  # 404
    return AutonomySettings(level=autonomy_mod.get_default(ctx.engine, workflow_id))


@router.put("/workflows/{workflow_id}/autonomy")
def put_autonomy(workflow_id: WorkflowParam, body: AutonomySettings, request: Request) -> AutonomySettings:
    ctx = ctx_of(request)
    ctx.workflows.meta(workflow_id)  # 404
    level = autonomy_mod.set_default(ctx.engine, workflow_id, body.level)
    ctx.bus.board(workflow_id)
    return AutonomySettings(level=level)


@router.get("/issues/{number}/autonomy")
def get_issue_autonomy(number: IssueParam, request: Request) -> IssueAutonomy:
    ctx = ctx_of(request)
    own = autonomy_mod.get_ticket(ctx.engine, number)
    return IssueAutonomy(level=own, effective=autonomy_mod.effective(ctx.engine, number))


@router.put("/issues/{number}/autonomy")
def put_issue_autonomy(number: IssueParam, body: IssueAutonomyBody, request: Request) -> IssueAutonomy:
    """Set the ticket's own level (null = the board default). It applies from the next Planner step."""
    ctx = ctx_of(request)
    if not autonomy_mod.set_ticket(ctx.engine, number, body.level):
        raise HTTPException(404, f"issue #{number} not found")
    ctx.bus.board()
    return IssueAutonomy(level=body.level, effective=autonomy_mod.effective(ctx.engine, number))


def _issue_model(ctx: RepoContext, number: int) -> IssueModel:
    with Session(ctx.engine) as s:
        row = s.get(IssueRow, number)
    if row is None:
        raise HTTPException(404, f"issue #{number} not found")
    settings = settings_mod.load_settings(ctx.project)
    tip = model_mod.tip_of_ticket(ctx.engine, ctx.project, number) if (settings.tip_effort != "off" or settings.tip_model != "off") else None
    d_model, d_effort = model_mod.default_for(ctx.project, row.workflow_id, ctx.workflows, settings, tip, number)
    fam, effort = model_mod.get_ticket(ctx.engine, number)
    return IssueModel(
        model=fam, effort=effort,  # type: ignore[arg-type]
        effective_model=fam or model_family(d_model) or d_model, effective_effort=effort or d_effort,
        default_model=model_family(d_model) or d_model, default_effort=d_effort,
    )


@router.get("/issues/{number}/model")
def get_issue_model(number: IssueParam, request: Request) -> IssueModel:
    """The ticket's Coder model and effort override and what Default resolves to (issue #832)."""
    return _issue_model(ctx_of(request), number)


@router.put("/issues/{number}/model")
def put_issue_model(number: IssueParam, body: IssueModelBody, request: Request) -> IssueModel:
    """Set the ticket's Coder model and effort (null = Default). The step running now finishes on its model; the next
    Coder step uses the new one and records the change in the run."""
    ctx = ctx_of(request)
    before = _issue_model(ctx, number)  # 404
    if (before.model, before.effort) == (body.model, body.effort):
        return before
    model_mod.set_ticket(ctx.engine, number, body.model, body.effort)
    after = _issue_model(ctx, number)
    change = model_mod.add_pending(
        ctx.engine, number, ModelEffort(model=before.effective_model, effort=before.effective_effort),
        ModelEffort(model=after.effective_model, effort=after.effective_effort),
    )
    with Session(ctx.engine) as session:  # the index row only: the event needs no run.json
        latest = session.exec(select(RunRow).where(RunRow.ticket == str(number)).order_by(col(RunRow.seq).desc())).first()
    if latest is not None:
        append_event(
            RuntimePaths(ctx.project), latest.ticket, latest.seq, "model.changed",
            f"Coder {change.from_.model} · {change.from_.effort or 'default'} → {change.to.model} · "
            f"{change.to.effort or 'default'} (applies at the next Coder step)",
            by=change.by, **{"from": change.from_.model_dump(), "to": change.to.model_dump()},
        )
        ctx.bus.run(latest.ticket, latest.seq)
    ctx.bus.board()
    return after


@router.get("/issues/{number}/model/estimate")
def get_issue_model_estimate(
    number: IssueParam, request: Request, model: ModelFamily | None = None, effort: Effort | None = None,
) -> ModelEstimate:
    """Coder price per round, now against the given model and effort (omitted = Default), from this repo's history."""
    ctx = ctx_of(request)
    now = _issue_model(ctx, number)
    to_model = model_mod.model_id(model) or model_mod.model_id(now.default_model) or now.default_model
    return model_mod.estimate(
        RuntimePaths(ctx.project),
        (model_mod.model_id(now.effective_model) or now.effective_model, now.effective_effort),
        (to_model, effort or now.default_effort),
    )


@router.post("/issues/{number}/reviewed")
async def set_issue_reviewed(number: IssueParam, body: ReviewedRequest, request: Request) -> Board:
    """Mark (or unmark) a task as reviewed by a person: the merge manager merges review-rule PRs only then."""
    ctx = ctx_of(request)
    runtime = _runtime(request)
    with Session(ctx.engine) as session:
        issue = session.get(IssueRow, number)
    if issue is None or issue.workflow_id is None:
        raise HTTPException(404, f"issue #{number} is not on a board")
    if not merge_manager.enabled(ctx.project):
        raise ApiError(409, merge_manager.OFF_MESSAGE, "merge_off")
    try:
        await asyncio.to_thread(merge_manager.mark_reviewed, ctx.engine, runtime.ports.github, number,
                                issue.workflow_id, body.reviewed)
    except merge_manager.NothingToReview as exc:
        raise ApiError(409, str(exc), "no_pr") from exc
    except merge_manager.MergeUnavailable as exc:
        raise ApiError(409, str(exc), "no_repo") from exc
    except GitHubError as exc:
        raise HTTPException(502, f"GitHub could not read the PR: {exc}") from exc
    ctx.bus.board()
    try:
        return await asyncio.to_thread(board_mod.build_board, ctx.project, ctx.engine, runtime, issue.workflow_id)
    except WorkflowInactive as exc:
        raise _inactive(exc) from exc


@router.post("/issues/{number}/mark-ready")
async def mark_issue_ready(number: IssueParam, request: Request) -> Board:
    """Take the task's draft PR out of draft (retrying a GitHub error), then return the board."""
    ctx = ctx_of(request)
    runtime = _runtime(request)
    with Session(ctx.engine) as session:
        issue = session.get(IssueRow, number)
    if issue is None or issue.workflow_id is None:
        raise HTTPException(404, f"issue #{number} is not on a board")
    if not merge_manager.enabled(ctx.project):
        raise ApiError(409, merge_manager.OFF_MESSAGE, "merge_off")
    try:
        await asyncio.to_thread(merge_manager.mark_ready, ctx.engine, runtime.ports.github, number, issue.workflow_id)
    except merge_manager.NothingToReview as exc:
        raise ApiError(409, str(exc), "no_pr") from exc
    except merge_manager.MergeUnavailable as exc:
        raise ApiError(409, str(exc), "no_repo") from exc
    except GitHubError as exc:
        raise HTTPException(502, f"GitHub could not mark the PR ready: {exc}") from exc
    ctx.bus.board()
    try:
        return await asyncio.to_thread(board_mod.build_board, ctx.project, ctx.engine, runtime, issue.workflow_id)
    except WorkflowInactive as exc:
        raise _inactive(exc) from exc


async def run_merge_manager(ctx: RepoContext, workflow_id: str, only: int | None = None) -> MergeRunResult:
    """Shared by the HTTP route and the chat command. Raises ApiError / HTTPException."""
    runtime = ctx.runtime
    if runtime is None:
        raise HTTPException(503, "the runtime is disabled")
    ctx.workflows.meta(workflow_id)  # 404
    try:
        result = await asyncio.to_thread(merge_manager.run, ctx.project, ctx.engine, runtime, workflow_id, only,
                                        ctx.bus, True, merge_manager.LOCK_WAIT_S)
    except merge_manager.MergeOff as exc:
        raise ApiError(409, str(exc), "merge_off") from exc
    except merge_manager.MergeBusy as exc:
        log.warning("merge refused: merge_busy, run lock still held after %.1f s (limit %.1f s), workflow=%s, only=%s",
                    exc.waited_s, merge_manager.LOCK_WAIT_S, workflow_id, only)
        raise ApiError(409, str(exc), "merge_busy") from exc
    except merge_manager.MergeUnavailable as exc:
        raise ApiError(409, str(exc), "no_repo") from exc
    except WorkflowInactive as exc:
        raise _inactive(exc) from exc
    if result.outcomes:
        ctx.bus.board()
    return result


@router.post("/workflows/{workflow_id}/merge")
async def merge_workflow(workflow_id: WorkflowParam, body: MergeRequest, request: Request) -> MergeRunResult:
    return await run_merge_manager(ctx_of(request), workflow_id, body.number)


@router.post("/workflows/{workflow_id}/base-health/override")
async def override_base_health(workflow_id: WorkflowParam, body: BaseHealthOverride, request: Request) -> Board:
    """"Merge anyway": lift the red-main pause for one base commit (docs/merge-stage.md). Returns the board."""
    ctx = ctx_of(request)
    runtime = _runtime(request)
    ctx.workflows.meta(workflow_id)  # 404
    if not merge_manager.enabled(ctx.project):
        raise ApiError(409, merge_manager.OFF_MESSAGE, "merge_off")
    try:
        await asyncio.to_thread(base_health.override, ctx.engine, body.sha)
    except base_health.NotRed as exc:
        raise ApiError(409, str(exc), "base_not_red") from exc
    logging.getLogger("mifal.merge").info("merge: a person lifted the pause for main at %s", body.sha[:7])
    ctx.bus.board()
    try:
        return await asyncio.to_thread(board_mod.build_board, ctx.project, ctx.engine, runtime, workflow_id)
    except WorkflowInactive as exc:
        raise _inactive(exc) from exc


@router.post("/workflows/{workflow_id}/base-health/rerun")
async def rerun_base_health(workflow_id: WorkflowParam, request: Request) -> Board:
    """"Re-run failed jobs" on a red base commit, past the automatic limit (docs/merge-stage.md). Returns the board."""
    ctx = ctx_of(request)
    runtime = _runtime(request)
    ctx.workflows.meta(workflow_id)  # 404
    if not merge_manager.enabled(ctx.project):
        raise ApiError(409, merge_manager.OFF_MESSAGE, "merge_off")
    github = runtime.ports.github
    if github is None:
        raise ApiError(409, "this repo is not connected to GitHub", "no_repo")
    try:
        await asyncio.to_thread(base_health.rerun_now, github, ctx.engine)
    except base_health.NotRed as exc:
        raise ApiError(409, str(exc), "base_not_red") from exc
    except GitHubError as exc:
        raise ApiError(502, f"GitHub refused the rerun: {exc}", "github_error") from exc
    ctx.bus.board()
    try:
        return await asyncio.to_thread(board_mod.build_board, ctx.project, ctx.engine, runtime, workflow_id)
    except WorkflowInactive as exc:
        raise _inactive(exc) from exc


def _inactive(exc: Exception) -> ApiError:
    return ApiError(409, str(exc), "workflow_inactive")


@router.post("/issues/{number}/move")
async def move_issue(number: IssueParam, body: MoveIssueRequest, request: Request) -> Board:
    ctx = ctx_of(request)
    runtime = _runtime(request)
    if body.to in ("ready", "merge") and not body.workflow:
        raise HTTPException(422, f"moving to {body.to} needs a workflow")
    if body.workflow is not None and not ctx.workflows.exists(body.workflow):
        raise HTTPException(404, f"workflow {body.workflow!r} not found")
    if body.expect is not None and body.workflow is not None and body.to in ("ready", "merge"):
        await refuse_stale(ctx, runtime, number, body.workflow, body.expect, in_line=body.to == "merge")
    try:
        with origin.acting("owner", request.headers.get(LOGIN_HEADER, "").strip().lower() or "owner"):
            board_wf = await runtime.move_issue(number, body)
    except Exception as exc:  # noqa: BLE001 - mapped below, re-raised when unknown
        resp = issue_error_response(exc, number)
        if resp is None:
            raise
        raise resp from exc
    wf = body.workflow or board_wf
    if wf is None:
        raise HTTPException(409, "the issue has no workflow board to show")
    take = getattr(runtime, "take_move_notice", None)
    notice = take(number) if callable(take) else None
    try:
        board = await asyncio.to_thread(board_mod.build_board, ctx.project, ctx.engine, runtime, wf)
        return board.model_copy(update={"notice": notice}) if notice else board
    except WorkflowInactive as exc:  # returned from a workflow that is draining: the move happened, it has no board
        raise _inactive(exc) from exc


async def _open_issue(
    ctx: RepoContext, title: str, body: str, workflow: str | None, start: bool, toggle: ToggleMode,
    autonomy: int | None = None,
) -> tuple[Any, str | None]:
    """Opens one issue (not started). Returns it and the workflow it will be claimed for. Raises HTTPException.
    The caller then places it (`_place`): on its board, or untriaged."""
    runtime = ctx.runtime
    if runtime is None:
        raise HTTPException(503, "the runtime is disabled")
    remote = runtime.ports.github
    if remote is None:
        raise HTTPException(409, "GitHub is not configured for this repo")
    title = " ".join(title.split())
    if not title:
        raise HTTPException(422, "the title is required")
    if workflow is None and start:
        active = runtime.active_workflows()
        if not active:
            raise HTTPException(409, "no workflow is active: activate one to start a ticket")
        workflow = active[0].id
    labels: list[str] = []
    if workflow is not None:
        if not ctx.workflows.exists(workflow):
            raise HTTPException(404, f"workflow {workflow!r} not found")
        labels = list(ctx.workflows.meta(workflow).filter_labels)  # so it shows in this board's Backlog
    if (toggle_lbl := toggle_label(toggle)) is not None:
        labels.append(toggle_lbl)  # the form's "Behind a toggle" override; the runtime applies it to the plan
    try:
        issue = await asyncio.to_thread(remote.create_issue, title, body.strip(), labels)
    except GitHubError as exc:
        raise HTTPException(502, f"GitHub refused the new issue: {exc}") from exc
    seed_issue(runtime.engine, issue)  # the list lags behind a create: the placing below needs the card now
    if autonomy is not None:  # issue #622: the ticket's own level (a sync keeps it)
        await asyncio.to_thread(autonomy_mod.set_ticket, runtime.engine, issue.number, autonomy)  # type: ignore[arg-type]
    triage_mod.mark_mifal_created(runtime.engine, issue.number)
    if workflow is not None and not start:  # made for a board: claimed for it (its Backlog), not left for the Triage page
        try:
            await runtime.claim_issue(issue.number, workflow)
        except Exception as exc:  # noqa: BLE001 - mapped below, re-raised when unknown
            resp = issue_error_response(exc, issue.number)
            if resp is None:
                raise
            raise CreatedNotPlaced(
                getattr(resp, "status_code", None) or getattr(resp, "status", 409),
                f"Created issue #{issue.number}, but could not put it on the board: {resp.detail}",
                issue.number, issue.url, workflow,
            ) from exc
    return issue, workflow


async def _place(ctx: RepoContext, number: int, url: str, board: str | None, *, machine: bool = False) -> None:
    """A person's new ticket gets its board decision (docs/triage.md): triaged onto `board` (normal priority, shows on
    that board only), or untriaged with Haiku's suggestion when there is none. Machine-made tickets skip triage.
    The card must be in the cache. Raises HTTPException saying the issue exists (it stays untriaged)."""
    if machine:
        return
    assert ctx.runtime is not None
    triage_mod.open_untriaged(ctx.runtime, number, suggest_board=board is None)
    if board is None:
        return
    try:
        await triage_mod.triage_one(ctx.runtime, number, board, "normal", [])
    except triage_mod.TriageError as exc:
        raise CreatedNotPlaced(
            exc.status, f"Created issue #{number}, but could not assign it to {board}: {exc.detail}", number, url, board,
        ) from exc


async def _start_issue(ctx: RepoContext, number: int, url: str, workflow: str) -> None:
    """Claims an opened issue for the workflow (it lands in Ready). Raises HTTPException saying the issue exists."""
    assert ctx.runtime is not None
    try:
        with origin.acting("owner", "owner"):
            await ctx.runtime.move_issue(number, MoveIssueRequest(to="ready", workflow=workflow))
    except Exception as exc:  # noqa: BLE001 - mapped below, re-raised when unknown
        resp = issue_error_response(exc, number)
        if resp is None:
            raise
        # the issue exists: say so, the person can still start it from the board
        raise CreatedNotPlaced(
            getattr(resp, "status_code", None) or getattr(resp, "status", 409),
            f"Created issue #{number}, but could not start it: {resp.detail}", number, url, workflow, "start",
        ) from exc


async def create_ticket(ctx: RepoContext, body: CreateIssueRequest, *, machine: bool = False) -> CreatedIssue:
    """Opens the issue, places it (triaged on its board, or untriaged: `_place`), then (start) claims it for the
    workflow so it lands in Ready. Raises HTTPException; shared by the Triage page's "New ticket" route and the chat
    integration. `machine=True`: made by mifal itself (a smoke ticket, a setup ticket): it skips triage."""
    issue, workflow = await _open_issue(
        ctx, body.title, body.body, body.workflow, body.start, body.toggle, body.autonomy,
    )
    assert ctx.runtime is not None
    await ctx.runtime.sync_now()  # the card exists in the cache before it is claimed
    if body.premortem is not None:
        await asyncio.to_thread(premortem.save_risks, ctx.engine, issue.number, body.premortem)
    await _place(ctx, issue.number, issue.url, workflow, machine=machine)
    if body.start:
        assert workflow is not None
        await _start_issue(ctx, issue.number, issue.url, workflow)
    return CreatedIssue(number=issue.number, url=issue.url, started=body.start, workflow=workflow)


def _check_batch(tasks: list[NewTask]) -> None:
    """422 for duplicate keys, unknown or self blockers and cycles."""
    keys = [t.key for t in tasks]
    if len(set(keys)) != len(keys):
        raise HTTPException(422, "task keys must be unique")
    known = set(keys)
    for t in tasks:
        for k in t.blocked_by:
            if k not in known:
                raise HTTPException(422, f"task {t.key!r} is blocked by unknown task {k!r}")
            if k == t.key:
                raise HTTPException(422, f"task {t.key!r} cannot block itself")
    edges = {t.key: set(t.blocked_by) for t in tasks}
    state: dict[str, int] = {}  # 1 = on the path, 2 = done

    def visit(k: str) -> bool:
        if state.get(k) == 2:
            return False
        if state.get(k) == 1:
            return True
        state[k] = 1
        if any(visit(n) for n in edges[k]):
            return True
        state[k] = 2
        return False

    if any(visit(k) for k in keys):
        raise HTTPException(422, "the blocked-by links form a cycle")


def _umbrella_body(created: list[tuple[int, str]], link_issues: list[int] | None = None, note: str = "") -> str:
    links = "".join(f"Design: #{n}\n\n" for n in link_issues or [])
    tasks = f"{UMBRELLA_MARKER}\n{links}## Tasks\n\n" + "\n".join(f"- [ ] #{n} {t}" for n, t in created)
    return tasks + (f"\n\n{note.strip()}" if note.strip() else "")


@router.post("/issues/batch")
async def create_issues(body: CreateIssuesRequest, request: Request) -> CreatedIssues:
    """The "Create task" tabs: opens every task, links the blocked-by edges, starts them, and (two or more created)
    opens an umbrella issue that lists them. A task that fails keeps its error; the others are still created."""
    return await create_batch(ctx_of(request), body.tasks, body)


async def create_batch(
    ctx: RepoContext, tasks: list[NewTask], body: CreateIssuesRequest | CreateBatchOptions,
    *, existing: list[tuple[int, str]] | None = None, umbrella: int | None = None, machine: bool = False,
) -> CreatedIssues:
    """The batch behind `POST /issues/batch` and the design finish (one ticket is fine here: no umbrella).

    `existing`: tickets of an earlier try (number, title) that the umbrella lists too; `umbrella`: an umbrella of an
    earlier try, which the new tickets join as sub-issues. Raises HTTPException when nothing could be created."""
    runtime = ctx.runtime
    if runtime is None:
        raise HTTPException(503, "the runtime is disabled")
    remote = runtime.ports.github
    if remote is None:
        raise HTTPException(409, "GitHub is not configured for this repo")
    _check_batch(tasks)
    items: dict[str, BatchItem] = {}
    titles: dict[str, str] = {}
    starts: dict[str, tuple[bool, str | None]] = {}
    workflow = body.workflow
    for t in tasks:
        task_start = body.start if t.start is None else t.start
        task_body = t.body
        if t.design:
            task_body = f"{design_marker(t.design)}\n{task_body}"
        try:
            issue, wf = await _open_issue(
                ctx, t.title, task_body, t.workflow or workflow, task_start, body.toggle,
                t.autonomy if t.autonomy is not None else body.autonomy,
            )
        except HTTPException as exc:
            if exc.status_code in (404, 409, 503) and not items:
                raise  # nothing was created and every task would fail the same way
            items[t.key] = BatchItem(key=t.key, error=str(exc.detail))
            continue
        if t.workflow is None:
            workflow = wf
        await asyncio.to_thread(premortem.save_risks, ctx.engine, issue.number, t.premortem)
        starts[t.key] = (task_start, wf)
        titles[t.key] = " ".join(t.title.split())
        items[t.key] = BatchItem(key=t.key, number=issue.number, url=issue.url)
    for t in tasks:  # links first: the scheduler gates a run on the cached blockers
        me = items[t.key]
        if me.number is None:
            continue
        blockers = [items[k].number for k in t.blocked_by if items[k].number is not None]
        for other in [*blockers, *t.blocked_by_issues]:
            try:
                await asyncio.to_thread(remote.add_blocked_by, me.number, other)
            except GitHubError as exc:
                me.warning = f"Could not mark #{me.number} as blocked by #{other}: {exc}"
                if other in t.blocked_by_issues:
                    me.unlinked.append(other)
    await runtime.sync_now()
    placed: set[str] = set()
    for t in tasks:  # a person's tickets get their board decision before anything starts
        me = items[t.key]
        if me.number is None or machine:
            continue
        try:
            await _place(ctx, me.number, me.url, starts[t.key][1])
            placed.add(t.key)
        except HTTPException as exc:
            me.warning = str(exc.detail)
    for t in tasks:
        me = items[t.key]
        task_start, wf = starts.get(t.key, (False, None))
        if me.number is None or not task_start or wf is None or me.unlinked:  # never start past a missing blocker
            continue
        if not machine and t.key not in placed:
            continue
        try:
            await _start_issue(ctx, me.number, me.url, wf)
            me.started = True
        except HTTPException as exc:
            me.warning = str(exc.detail)
    created = [(items[t.key].number, titles[t.key]) for t in tasks if items[t.key].number is not None]
    made: CreatedIssue | None = None
    umbrella_error: str | None = None
    everything = [*(existing or []), *created]
    if umbrella is None and len(everything) >= 2 and (created or existing):
        first = everything[0][1]
        title = " ".join((body.umbrella_title or "").split()) or f"Umbrella: {first} (+{len(everything) - 1})"
        # the umbrella goes to the board its tasks share (the batch's board, else the tasks' when they all agree), else Triage
        task_boards = {starts[t.key][1] for t in tasks if items[t.key].number is not None}
        umb_board = workflow or (next(iter(task_boards)) if len(task_boards) == 1 else None)
        labels = list(ctx.workflows.meta(umb_board).filter_labels) if umb_board and ctx.workflows.exists(umb_board) else []
        try:
            u = await asyncio.to_thread(
                remote.create_issue, title[:MAX_NEW_ISSUE_TITLE], _umbrella_body(everything, body.link_issues, body.note), labels,
            )
            triage_mod.mark_mifal_created(ctx.engine, u.number)  # `_place` makes it untriaged itself
            seed_issue(runtime.engine, u)  # in the cache now, as the tasks are: the board suggestion needs the row
            made = CreatedIssue(number=u.number, url=u.url, workflow=umb_board)
            if umb_board and ctx.workflows.exists(umb_board):  # claimed for the board (its Backlog), not left to Triage
                await runtime.claim_issue(u.number, umb_board)
        except GitHubError as exc:
            umbrella_error = f"GitHub refused the umbrella issue: {exc}"
        except Exception as exc:  # noqa: BLE001 - the umbrella exists; say it is not on the board
            log.warning("could not claim umbrella #%s for %s: %s", made.number if made else "?", workflow, exc)
            umbrella_error = f"Created the umbrella, but could not put it on the board: {exc}"
    parent = made.number if made is not None else umbrella
    if parent is not None:
        failed: list[str] = []
        for n, _title in everything if made is not None else created:  # link the tasks as sub-issues, in order; a failure only warns
            try:
                await asyncio.to_thread(remote.add_sub_issue, parent, n)
            except Exception as exc:  # noqa: BLE001 - sync backfills the links of a checklist umbrella
                log.warning("could not link #%s as a sub-issue of #%s: %s", n, parent, exc)
                failed.append(f"#{n}")
        if failed:
            umbrella_error = f"Could not link {', '.join(failed)} as sub-issues of the umbrella: they stay in its checklist"
        await runtime.sync_now()
    if made is not None and not machine:  # the umbrella goes to the board of its tasks, else it is untriaged too
        try:
            await _place(ctx, made.number, made.url, made.workflow)
        except HTTPException as exc:
            umbrella_error = str(exc.detail)
    return CreatedIssues(items=[items[t.key] for t in tasks], umbrella=made, umbrella_error=umbrella_error)


@router.post("/issues")
async def create_issue(body: CreateIssueRequest, request: Request) -> CreatedIssue:
    """The Triage page's "New ticket": opens the issue, places it (a board, or untriaged), then (start) lands it in Ready."""
    return await create_ticket(ctx_of(request), body)


@router.post("/issues/suggest-board")
async def suggest_board(body: SuggestBoardRequest, request: Request) -> SuggestBoardResponse:
    """Haiku's board for a ticket that does not exist yet (the form's board step; same call and rules as intake)."""
    runtime = ctx_of(request).runtime
    if runtime is None:
        raise HTTPException(503, "the runtime is disabled")
    if runtime.ports.github is None:
        raise HTTPException(409, "GitHub is not configured for this repo")
    return SuggestBoardResponse(suggestion=await triage_mod.suggest_text(runtime, body.title, body.body))


@router.patch("/issues/{number}")
async def update_issue(number: IssueParam, body: UpdateIssueRequest, request: Request) -> CreatedIssue:
    """Edits an existing issue's title and body (the planner chat on an existing ticket); creates nothing."""
    ctx = ctx_of(request)
    runtime = ctx.runtime
    if runtime is None:
        raise HTTPException(503, "the runtime is disabled")
    remote = runtime.ports.github
    if remote is None:
        raise HTTPException(409, "GitHub is not configured for this repo")
    title = " ".join(body.title.split())
    if not title:
        raise HTTPException(422, "the title is required")
    try:
        await asyncio.to_thread(remote.update_issue, number, title, body.body.strip())
    except GitHubError as exc:
        if "404" in str(exc):
            raise HTTPException(404, f"issue #{number} not found") from exc
        raise HTTPException(502, f"GitHub refused the edit: {exc}") from exc
    await asyncio.to_thread(premortem.save_risks, ctx.engine, number, body.premortem)
    await runtime.sync_now()  # the board card shows the new title
    return CreatedIssue(number=number, url="")


@router.post("/issues/draft/chat")
async def draft_chat(body: DraftChatRequest, request: Request) -> DraftChatResponse:
    ctx = ctx_of(request)
    runtime = _runtime(request)
    settings = settings_mod.load_settings(ctx.project)
    try:
        return await run_draft_chat(
            ctx.project, settings, runtime.ports.agents, body, home=get_hub(request).home, repo_id=ctx.id, engine=ctx.engine,
        )
    except SkillRefused as exc:
        raise ApiError(exc.status, str(exc), exc.reason) from exc
    except DraftChatError as exc:
        raise HTTPException(502, f"The planner could not answer: {exc}") from exc


@router.post("/grill/questions")
async def grill_questions(body: GrillQuestionsRequest, request: Request) -> GrillQuestionsResponse:
    """"Grill me": questions with selectable options for a ticket draft or a workflow. Nothing is saved."""
    ctx = ctx_of(request)
    settings = settings_mod.load_settings(ctx.project)
    try:
        return await run_questions(ctx.project, settings, _runtime(request).ports.agents, body, ctx.engine)
    except GrillError as exc:
        raise HTTPException(502, f"The planner could not answer: {exc}") from exc


@router.post("/grill/research")
async def grill_research(body: GrillResearchRequest, request: Request) -> GrillResearchResponse:
    """"Deep research" for one question: runs on the Einstein model, which is costly."""
    ctx = ctx_of(request)
    settings = settings_mod.load_settings(ctx.project)
    try:
        return await run_research(ctx.project, settings, _runtime(request).ports.agents, body, ctx.engine)
    except GrillError as exc:
        raise HTTPException(502, f"The researcher could not answer: {exc}") from exc


@router.post("/grill/finish")
async def grill_finish(body: GrillFinishRequest, request: Request) -> GrillFinishResponse:
    """The summary, suggestions and a proposal. Nothing is applied: the person approves it in the UI."""
    ctx = ctx_of(request)
    settings = settings_mod.load_settings(ctx.project)
    try:
        return await run_finish(ctx.project, settings, _runtime(request).ports.agents, body, ctx.engine)
    except GrillError as exc:
        raise HTTPException(502, f"The planner could not answer: {exc}") from exc


@router.post("/issues/{number}/claim", status_code=204)
async def claim_issue(number: IssueParam, body: ClaimIssueRequest, request: Request) -> Response:
    ctx = ctx_of(request)
    runtime = _runtime(request)
    if not ctx.workflows.exists(body.workflow):
        raise HTTPException(404, f"workflow {body.workflow!r} not found")
    try:
        await runtime.claim_issue(number, body.workflow)
    except Exception as exc:  # noqa: BLE001
        resp = issue_error_response(exc, number)
        if resp is None:
            raise
        raise resp from exc
    return Response(status_code=204)
