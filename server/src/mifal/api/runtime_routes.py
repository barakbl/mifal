"""Repo-scoped HTTP API: board, issues, runs, runtime control, settings, doctor (docs/multirepo.md §6)."""

from __future__ import annotations

import asyncio
import inspect
import json
from collections.abc import Awaitable
from pathlib import Path
from typing import Annotated, Any, Protocol

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi import Path as PathParam
from fastapi.responses import FileResponse, PlainTextResponse, Response
from pydantic import BaseModel, ValidationError
from sqlalchemy import Engine
from sqlmodel import Session, col, select

from .. import autonomy as autonomy_mod
from .. import blind_pick
from .. import board as board_mod
from .. import doctor as doctor_mod
from .. import graph
from .. import merge_manager
from .. import merge_tests_default
from .. import model_override
from .. import phone_audit as phone_audit_mod
from .. import settings as settings_mod
from .. import entries as entries_mod
from ..util import iso
from ..config import Project
from ..db import FindingRow, IssueRow, RunRow
from ..run_chat import RunChatError, run_run_chat
from ..skill_runner import SkillRefused
from ..runtime import coder_preset, finding_merge, inspector, origin, progress, umbrella_money
from ..tailscale import LOGIN_HEADER
from ..runtime.bus import ScopedBus
from ..runtime.engine import (
    GitHubNotConfigured,
    IssueClaimedByNode,
    MoveRefused,
    IssueClaimedElsewhere,
    NotWaiting,
    RecoveryRefused,
    TimeNotAllowed,
    WorkflowInactive,
)
from .. import ticket_ok
from ..workflows import WorkflowNotFound
from ..runtime.paths import (
    AGENTS_DIR,
    ARTIFACT_MEDIA,
    ARTIFACT_RE,
    BLOB_RE,
    DIFF_PATCH,
    FINDINGS_CHECK_JSON,
    OUTPUT_MD,
    RESEARCH_MD,
    PLANNER_JSON,
    RESEARCH_JSON,
    RESULT_JSON,
    REVIEW_JSON,
    SERVABLE_STEP_FILES,
    TRACE_JSONL,
    VERDICT_JSON,
    RuntimePaths,
)
from ..runtime.ports import GitError, GitHub, GitHubError, Ports
from ..runtime.run_story import DiffTotals, build_story
from ..runtime.status_comment import UMBRELLA_SUMMARY_MARKER, review_comment_url
from ..runtime.trace import read_trace
from ..schemas import (
    StackRebasePreview,
    StackRebaseResult,
    CoderModelPreset,
    PhoneShots,
    WebAnswerRequest,
    WebAnswerResult,
    WebChoice,
    SandboxDecisionAction,
    ChangeDecisionRequest,
    DecisionHold,
    Finding,
    FindingsCheckReport,
    STEP_ID_PATTERN,
    TICKET_PATTERN,
    AnswerReviewRequest,
    AskAgainRequest,
    AssistantRequest,
    PicksRequest,
    QuestionMark,
    RevealRequest,
    StepTimeRequest,
    CheckRunResult,
    AcceptDesignRequest,
    CloseFailedRequest,
    CloseReviewRequest,
    FinishDesignRequest,
    DiffFileStat,
    DoctorReport,
    ExploreRequest,
    IssueComment,
    IssueDetail,
    MoveIssueRequest,
    PlannerOutput,
    RepoSettings,
    RepoSettingsView,
    ResearchItem,
    RetryRequest,
    OneMoreRound,
    SendBackRequest,
    RunChatRequest,
    RunChatResponse,
    MergeStageRecord,
    RunDetail,
    RunEvent,
    RunRecord,
    RunSummary,
    RuntimeStatus,
    StepDetail,
    StorySentence,
    StepReview,
    TracePage,
    VerdictOutput,
    WorkflowGraph,
    WorkflowMeta,
)
from ..workflows import WorkflowInvalid, WorkflowStore
from .deps import ApiError, ctx_of, get_hub, resolve_ctx

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TRACE_LIMIT = 1000
MAX_ERRORS_IN_DETAIL = 3


class RunIndexLike(Protocol):
    def load(self, ticket: str, seq: int) -> RunRecord: ...

    def list(self, ticket: str | None = None, limit: int = 200) -> list[RunSummary]: ...


class RuntimeLike(Protocol):
    """The engine surface the API calls (`mifal.runtime.engine.Runtime`)."""

    ports: Ports
    index: RunIndexLike

    async def start(self) -> None: ...

    async def stop(self) -> None: ...

    def status(self) -> RuntimeStatus: ...

    async def sync_now(self) -> RuntimeStatus: ...

    def note_activity(self, reason: str = "") -> None: ...

    async def pause(self) -> RuntimeStatus: ...

    async def resume(self) -> RuntimeStatus: ...

    def active_workflows(self) -> list[WorkflowMeta]: ...

    async def set_active_version(self, workflow_id: str, version: int | None) -> None: ...

    async def move_issue(self, number: int, req: MoveIssueRequest) -> str | None: ...

    async def claim_issue(self, number: int, workflow_id: str) -> None: ...

    async def cancel_issue(self, number: int) -> RunSummary: ...

    async def retry_issue(self, number: int, mode: str, from_seq: int | None = None) -> RunSummary: ...
    async def rerun_reviews(self, number: int) -> RunSummary: ...
    async def send_back(
        self, number: int, note: str, model: str | None = None, effort: str | None = None,
    ) -> RunSummary: ...
    async def stack_retry_blocker(self, number: int) -> RunSummary: ...
    async def stack_unstack(self, number: int) -> RunSummary: ...
    async def stack_rebase_preview(self, number: int) -> StackRebasePreview: ...
    async def stack_rebase(self, number: int) -> StackRebaseResult: ...
    async def release_hold(self, number: int) -> RunSummary: ...
    async def stack_cancel(self, number: int) -> list[RunSummary]: ...
    async def rollback_now(self, number: int, seq: int | None = None) -> RunSummary: ...
    async def toggle_off(self, number: int, seq: int | None = None) -> RunSummary: ...
    async def retry_verify(self, number: int, seq: int | None = None) -> RunSummary: ...
    async def sandbox_decision(self, number: int, action: str, seq: int | None = None) -> RunSummary: ...
    async def cancel_verify(self, number: int, seq: int) -> RunSummary: ...
    async def retry_retro(self, ticket: str, seq: int) -> RunSummary: ...
    def wake(self) -> None: ...

    async def answer_review(
        self, number: int, req: AnswerReviewRequest, *, source: str = "ui", author: str | None = None
    ) -> RunSummary: ...

    async def answer_web_access(self, number: int, answers: list[WebChoice]) -> RunSummary: ...
    async def extend_step(
        self, number: int, choice: str, minutes: int | None = None, step_id: str | None = None, *, source: str = "ui",
    ) -> RunSummary: ...
    def waiting_review_kind(self, number: int) -> str | None: ...
    async def close_review(self, number: int, req: CloseReviewRequest) -> RunSummary: ...
    async def finish_design(self, number: int, req: FinishDesignRequest) -> RunSummary: ...

    async def close_failed(self, number: int, req: CloseFailedRequest) -> None: ...
    async def accept_design(self, number: int, req: AcceptDesignRequest) -> None: ...
    async def recheck_design(self, number: int) -> int: ...

    async def start_explore(self, mode: str = "full") -> RunSummary: ...

    async def cancel_explore(self) -> RunSummary: ...


TicketParam = Annotated[str, PathParam(pattern=TICKET_PATTERN)]
SeqParam = Annotated[int, PathParam(ge=1)]
StepParam = Annotated[str, PathParam(pattern=STEP_ID_PATTERN)]
IssueParam = Annotated[int, PathParam(ge=1)]

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])


# -- dependencies ------------------------------------------------------------------------------


def _project(request: Request) -> Project:
    return ctx_of(request).project


def _engine(request: Request) -> Engine:
    return ctx_of(request).engine


def _runtime(request: Request) -> RuntimeLike:
    runtime = ctx_of(request).runtime
    if runtime is None:
        raise HTTPException(503, "the runtime is disabled")
    return runtime


def _bus(request: Request) -> ScopedBus:
    return ctx_of(request).bus


def _paths(request: Request) -> RuntimePaths:
    return RuntimePaths(_project(request))


def _load_record(request: Request, ticket: str, seq: int) -> RunRecord:
    try:
        return _runtime(request).index.load(ticket, seq)
    except (FileNotFoundError, ValidationError, ValueError) as exc:
        raise HTTPException(404, f"run {ticket}/{seq} not found") from exc


def _step_dir(request: Request, ticket: str, seq: int, step_id: str) -> tuple[RunRecord, Path]:
    record = _load_record(request, ticket, seq)
    if not any(s.id == step_id for s in record.steps):
        raise HTTPException(404, f"step {step_id} not found in run {ticket}/{seq}")
    return record, _paths(request).step_dir(ticket, seq, step_id)


@router.get("/entries/{ref}")
def get_entry(ref: str, request: Request) -> dict:
    """Look up a log line (`log:<id>`), run event (`ev:<id>`) or trace entry (`tr:<id>`) by its ID."""
    ctx = ctx_of(request)
    try:
        found = entries_mod.find_entry(get_hub(request).home.root, ctx.id, _paths(request), ref)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if found is None:
        raise HTTPException(404, f"entry {ref} not found")
    return found


AgentQuery = Annotated[int | None, Query(ge=1, le=10, description="research sub-agent number")]


def _agent_dir(step_dir: Path, agent: int | None) -> Path:
    """`<step>/agents/NN/` of a research sub-agent (404 when absent); the step dir itself without `agent`."""
    if agent is None:
        return step_dir
    path = step_dir / AGENTS_DIR / f"{agent:02d}"
    if not path.is_dir():
        raise HTTPException(404, f"agent {agent} not found")
    return path


# -- board + issues ----------------------------------------------------------------------------


@router.post("/sync")
async def sync(request: Request) -> RuntimeStatus:
    return await _runtime(request).sync_now()


def _issue_from_github(gh: GitHub, number: int) -> IssueDetail:
    issue = gh.get_issue(number)
    return IssueDetail(
        number=issue.number, title=issue.title, body=issue.body, url=issue.url, state=issue.state,
        labels=issue.labels, author=issue.author, assignees=issue.assignees,
        created_at=issue.created_at, updated_at=issue.updated_at,
        comments=[IssueComment(author=c.author, body=c.body, created_at=c.created_at) for c in issue.comments],
        summary_url=next(
            (f"{issue.url}#issuecomment-{c.id}" for c in reversed(issue.comments) if UMBRELLA_SUMMARY_MARKER in c.body), None
        ),
    )


def _issue_from_cache(engine: Engine, number: int) -> IssueDetail | None:
    with Session(engine) as session:
        row = session.get(IssueRow, number)
    if row is None:
        return None
    return IssueDetail(
        number=row.number, title=row.title, body=row.body, url=row.url, state=row.state,  # type: ignore[arg-type]
        labels=json.loads(row.labels_json), author=row.author, assignees=json.loads(row.assignees_json),
        created_at=row.created_at, updated_at=row.updated_at,
        blocked_by=board_mod.open_blockers(row.blocked_by_json),
    )


@router.get("/issues/{number}")
async def get_issue(number: IssueParam, request: Request) -> IssueDetail:
    runtime = _runtime(request)
    detail: IssueDetail | None = None
    gh = runtime.ports.github
    if gh is not None:
        try:
            detail = await asyncio.to_thread(_issue_from_github, gh, number)
        except GitHubError:
            detail = None  # fall back to the cache
    if detail is None:
        detail = _issue_from_cache(_engine(request), number)
    if detail is None:
        raise HTTPException(404, f"issue #{number} not found")
    detail.runs = runtime.index.list(ticket=str(number))
    if not detail.blocked_by:  # GitHub detail carries no blockers: use what the last sync saw
        cached = _issue_from_cache(_engine(request), number)
        detail.blocked_by = cached.blocked_by if cached else []
    _fill_umbrella(detail, runtime, _engine(request), _project(request))
    viewer = await asyncio.to_thread(ticket_ok.cached_viewer, runtime)
    detail.written_by = ticket_ok.written_by_model(detail.author, viewer)
    detail.merge_summary = _issue_merge_summary(_engine(request), number)
    return detail


def _issue_merge_summary(engine: Engine, number: int) -> str | None:
    state = merge_manager.merge_states(engine).get(number)
    return board_mod._merge_summary(merge_manager.stage_records(engine).get(number), state)


def _fill_umbrella(detail: IssueDetail, runtime: Any, engine: Engine, project: Project) -> None:
    """The stacked-umbrella fields of an issue sheet: only when the umbrellas toggle is on."""
    settings = settings_mod.load_settings(project)
    if not settings.umbrellas:
        return
    with Session(engine) as session:
        row = session.get(IssueRow, detail.number)
        if row is None:
            return
        issues = list(session.exec(select(IssueRow)).all()) if row.umbrella else []
        latest: dict[int, RunRow] = {}
        if row.umbrella:
            subs = {i.number for i in issues if i.parent == row.number}
            for r in session.exec(select(RunRow).where(col(RunRow.issue_number).in_(subs))).all():
                if r.kind not in ("review", "verify") and r.issue_number is not None and (
                    r.issue_number not in latest or r.seq > latest[r.issue_number].seq
                ):
                    latest[r.issue_number] = r
    detail.umbrella, detail.parent, detail.no_stack = row.umbrella, row.parent, row.no_stack
    if row.umbrella:
        detail.stack_enabled = settings.stack_umbrellas and not row.no_stack
        detail.sub_tickets = board_mod.build_sub_tickets(issues, latest, row.number, runtime)


def issue_error_response(exc: Exception, number: int) -> HTTPException | ApiError | None:
    """Map the engine's issue-action exceptions to HTTP errors (None = not one of ours)."""
    if isinstance(exc, GitHubNotConfigured):
        return HTTPException(409, str(exc))
    if isinstance(exc, IssueClaimedElsewhere):
        return ApiError(409, str(exc), "claimed", owner=getattr(exc, "owner", None))
    if isinstance(exc, IssueClaimedByNode):
        return ApiError(409, str(exc), "claimed_by_node", node=exc.node)
    if isinstance(exc, WorkflowInactive):
        return ApiError(409, str(exc), "workflow_inactive")
    if isinstance(exc, MoveRefused):
        return ApiError(409, str(exc), exc.code, code=exc.code, **exc.extra)
    if isinstance(exc, LookupError):
        return HTTPException(404, str(exc) or f"issue #{number} not found")
    if isinstance(exc, ValueError):
        return HTTPException(409, str(exc))
    return None


async def refuse_stale(ctx: Any, runtime: Any, number: int, workflow: str, expect: Any, in_line: bool = False) -> None:
    """`409 stale` (with the current card) when the card is not in the column and run the caller's board showed.
    `in_line`: a merge-line reorder, so the card must also still be in the line (not Can't merge yet or Merged)."""
    try:
        board = await asyncio.to_thread(board_mod.build_board, ctx.project, ctx.engine, runtime, workflow)
    except WorkflowInactive as exc:
        raise ApiError(409, str(exc), "workflow_inactive") from exc
    except WorkflowNotFound as exc:
        raise HTTPException(404, f"workflow {workflow} not found") from exc
    card = next((c for c in board.cards if c.number == number), None)
    seq = (card.run.seq if card is not None and card.run is not None else 0)
    if card is None or card.column != expect.column or seq != (expect.run_seq or 0) or (
        in_line and card.merge_group != "line"
    ):
        raise ApiError(
            409, f"#{number} changed. Nothing was moved.", "stale", code="stale",
            card=card.model_dump(mode="json") if card is not None else None,
        )


def _owner_acting(request: Request) -> Any:
    """#1206: the run record names who clicked: the Tailscale login of a request through the tailnet, else `owner`."""
    return origin.acting("owner", request.headers.get(LOGIN_HEADER, "").strip().lower() or "owner")


@router.post("/issues/{number}/cancel")
async def cancel_issue(number: IssueParam, request: Request) -> RunSummary:
    try:
        with _owner_acting(request):
            return await _runtime(request).cancel_issue(number)
    except LookupError as exc:
        raise HTTPException(404, str(exc) or f"issue #{number} has no active run") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/issues/{number}/retry")
async def retry_issue(number: IssueParam, body: RetryRequest, request: Request) -> RunSummary:
    runtime = _runtime(request)
    if body.expect is not None and body.workflow is not None:
        await refuse_stale(ctx_of(request), runtime, number, body.workflow, body.expect)
    try:
        with _owner_acting(request):
            return await runtime.retry_issue(number, body.mode, body.from_seq, body.confirm_replace, ok_texts=body.ok_texts)
    except WorkflowInactive as exc:  # its workflow was deactivated since: 409 with the reason the web understands
        raise ApiError(409, str(exc), "workflow_inactive") from exc
    except MoveRefused as exc:
        raise ApiError(409, str(exc), exc.code, code=exc.code, **exc.extra) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc) or f"issue #{number} has no run to retry") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


async def _stack_action(number: int, call: Any) -> Any:
    try:
        return await call(number)
    except WorkflowInactive as exc:
        raise ApiError(409, str(exc), "workflow_inactive") from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc) or f"issue #{number} has no run") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/issues/{number}/stack/retry-blocker")
async def stack_retry_blocker(number: IssueParam, request: Request) -> RunSummary:
    """A stacked run paused on a failed blocker: retry the blocker's run (the stack resumes when it passes review)."""
    return await _stack_action(number, _runtime(request).stack_retry_blocker)  # type: ignore[no-any-return]


@router.post("/issues/{number}/stack/unstack")
async def stack_unstack(number: IssueParam, request: Request) -> RunSummary:
    """A paused stacked run: rebase it onto the base branch, retarget its PR and continue as a normal run."""
    return await _stack_action(number, _runtime(request).stack_unstack)  # type: ignore[no-any-return]


@router.get("/issues/{number}/stack/rebase")
async def stack_rebase_preview(number: IssueParam, request: Request) -> StackRebasePreview:
    """#1489: what rebasing the PR onto the base branch would drop and keep. Read only."""
    try:
        return await _stack_action(number, _runtime(request).stack_rebase_preview)  # type: ignore[no-any-return]
    except GitError as exc:
        raise HTTPException(502, f"git: {exc}") from exc


@router.post("/issues/{number}/stack/rebase")
async def stack_rebase(number: IssueParam, request: Request) -> StackRebaseResult:
    """#1489: rebase the PR onto the base branch (dropping the commits of a merged blocker), test, push with a lease and
    retarget the PR. 409 with the reason (nothing was pushed) when the run is active, there is no open PR, or it conflicts."""
    try:
        with _owner_acting(request):
            return await _stack_action(number, _runtime(request).stack_rebase)  # type: ignore[no-any-return]
    except GitError as exc:
        raise HTTPException(502, f"git: {exc}") from exc


@router.post("/issues/{number}/hold/resume")
async def hold_resume(number: IssueParam, request: Request) -> RunSummary:
    """A run the umbrella inspector paused (the owner approved it): lift the pause and let the run go on. A stack hold
    is refused (409): it has its own actions."""
    return await _stack_action(number, _runtime(request).release_hold)  # type: ignore[no-any-return]


@router.post("/issues/{number}/stack/cancel-stack")
async def stack_cancel(number: IssueParam, request: Request) -> list[RunSummary]:
    """A paused stacked run: cancel every run stacked on its failed blocker."""
    return await _stack_action(number, _runtime(request).stack_cancel)  # type: ignore[no-any-return]


@router.get("/issues/{number}/one-more-round")
async def one_more_round(number: IssueParam, request: Request) -> OneMoreRound:
    """Whether the failed run of the issue used up its review rounds and its PR is still open (Send back can go one
    more round), and the findings left, as the note to start the dialog with. No writes."""
    try:
        return OneMoreRound(**await _runtime(request).one_more_round(number))
    except LookupError as exc:
        raise HTTPException(404, str(exc) or f"Issue #{number} has no runs") from exc


@router.post("/issues/{number}/send-back")
async def send_back(number: IssueParam, body: SendBackRequest, request: Request) -> RunSummary:
    """Send a finished run with an open PR back to the Coder: a `feedback` run on the same branch and PR."""
    try:
        with _owner_acting(request):
            return await _runtime(request).send_back(number, body.note, model=body.model, effort=body.effort)
    except WorkflowInactive as exc:
        raise ApiError(409, str(exc), "workflow_inactive") from exc
    except MoveRefused as exc:
        raise ApiError(409, str(exc), exc.code, code=exc.code) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc) or f"issue #{number} has no run") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/issues/{number}/rerun-reviews")
async def rerun_reviews(number: IssueParam, request: Request) -> RunSummary:
    try:
        return await _runtime(request).rerun_reviews(number)
    except WorkflowInactive as exc:
        raise ApiError(409, str(exc), "workflow_inactive") from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc) or f"issue #{number} has no run") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


async def _review_call(number: int, call: Awaitable[RunSummary]) -> RunSummary:
    try:
        return await call
    except NotWaiting as exc:
        raise ApiError(409, str(exc), "not_waiting") from exc
    except PermissionError as exc:  # #1405: only a person gives a step more time
        raise ApiError(403, f"error: {exc}. next: ask the person", "agent_refused") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except GitHubNotConfigured as exc:
        raise HTTPException(409, str(exc)) from exc
    except GitHubError as exc:  # closing the issue failed: the run still waits
        raise HTTPException(502, f"GitHub: {exc}") from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc) or f"issue #{number} not found") from exc


@router.post("/issues/{number}/review/answer")
async def answer_review(number: IssueParam, body: AnswerReviewRequest, request: Request) -> RunSummary:
    if _from_agent(request) and _runtime(request).waiting_review_kind(number) == "more_time":
        raise ApiError(403, _AGENT_TIME_REFUSED, "agent_refused")
    return await _review_call(number, _runtime(request).answer_review(number, body))


_AGENT_TIME_REFUSED = "error: a mifal agent cannot approve time. next: ask the person"
_AGENT_PICK_REFUSED = "error: a mifal agent cannot pick or answer. next: ask the person"


def _page(request: Request) -> bool:
    """Only the web page sends `X-Mifal-Client: page`: it may read the owner's first picks before the assistant has locked
    its own (#1473, "honest client"). Any local process can send it too (docs/autonomy.md)."""
    return request.headers.get("x-mifal-client") == "page"


def _round_view(runtime: Any, number: int, request: Request, *, show_mifal: bool | str = False) -> dict[str, Any]:
    try:
        _, step = runtime.picks_review(number)
    except NotWaiting as exc:
        raise ApiError(409, str(exc), "not_waiting") from exc
    except LookupError as exc:
        raise ApiError(409, "error: this question has no answer round. next: answer it with `mifal issue answer`", "no_round") from exc
    return blind_pick.view(step.review, _page(request), show_mifal=show_mifal)


@router.get("/issues/{number}/review/picks")
async def get_picks(number: IssueParam, request: Request) -> dict[str, Any]:
    """#1473: the answer round of the question the run waits at, as this reader may see it."""
    if _from_agent(request):
        raise ApiError(403, _AGENT_PICK_REFUSED, "agent_refused")
    return _round_view(_runtime(request), number, request)


async def _picks_write(number: int, op: str, body: dict[str, Any], request: Request, *, show_mifal: bool | str = False) -> dict[str, Any]:
    if _from_agent(request):
        raise ApiError(403, _AGENT_PICK_REFUSED, "agent_refused")
    runtime = _runtime(request)
    try:
        await runtime.answer_picks(number, op, body, source="ui")
    except blind_pick.PickError as exc:
        raise ApiError(exc.status, str(exc), exc.code) from exc
    except NotWaiting as exc:
        raise ApiError(409, str(exc), "not_waiting") from exc
    except LookupError as exc:
        raise ApiError(409, "error: this question has no answer round. next: answer it with `mifal issue answer`", "no_round") from exc
    except ValueError as exc:
        raise ApiError(409, str(exc), "refused") from exc
    try:
        return _round_view(runtime, number, request, show_mifal=show_mifal)
    except ApiError:  # the answer was sent and the run goes on: say so with the round as it ended
        record = runtime.index.latest_for_issue(number)
        step = next((s for s in (record.steps if record else []) if s.review is not None and s.review.picks is not None), None)
        if step is None:
            raise
        return blind_pick.view(step.review, _page(request), show_mifal=show_mifal)


@router.post("/issues/{number}/review/picks/first")
async def picks_first(number: IssueParam, body: PicksRequest, request: Request) -> dict[str, Any]:
    return await _picks_write(number, "first", body.model_dump(), request)


@router.post("/issues/{number}/review/picks/final")
async def picks_final(number: IssueParam, body: PicksRequest, request: Request) -> dict[str, Any]:
    return await _picks_write(number, "final", body.model_dump(), request)


@router.post("/issues/{number}/review/picks/reveal")
async def picks_reveal(number: IssueParam, body: RevealRequest, request: Request) -> dict[str, Any]:
    return await _picks_write(number, "reveal", body.model_dump(), request, show_mifal=body.question)  # the owner asked for it


@router.post("/issues/{number}/review/picks/assistant")
async def picks_assistant(number: IssueParam, body: AssistantRequest, request: Request) -> dict[str, Any]:
    """Lock the assistant's picks (or "gives none"). The answer is the one place that says mifal's pick before the owner's."""
    return await _picks_write(number, "assistant", body.model_dump(), request, show_mifal=True)


@router.post("/issues/{number}/review/picks/not-in-question")
async def picks_not_in_question(number: IssueParam, body: QuestionMark, request: Request) -> dict[str, Any]:
    return await _picks_write(number, "not-in-question", body.model_dump(), request)


@router.post("/issues/{number}/review/picks/ask-again")
async def picks_ask_again(number: IssueParam, body: AskAgainRequest, request: Request) -> dict[str, Any]:
    return await _picks_write(number, "ask-again", body.model_dump(), request)


def _from_agent(request: Request) -> bool:
    """The CLI marks a call made inside a mifal agent (`MIFAL_AGENT=1`) with `X-Mifal-Agent: 1`; a caller that leaves it out
    cannot be told apart from a person (the same as the Challenger's routes)."""
    return request.headers.get("x-mifal-agent") == "1"


@router.post("/issues/{number}/step-time")
async def step_time_answer(number: IssueParam, body: StepTimeRequest, request: Request) -> RunSummary:
    """#1405: a person gives a long agent step more time, or stops it (while it runs and asks, or while the run waits)."""
    if _from_agent(request):
        raise ApiError(403, _AGENT_TIME_REFUSED, "agent_refused")
    if body.choice == "extend" and body.minutes is None:
        raise HTTPException(422, "minutes is required to extend")
    try:
        return await _runtime(request).extend_step(number, body.choice, body.minutes, body.step_id)
    except NotWaiting as exc:
        raise ApiError(409, "No step is asking for time", "not_waiting") from exc
    except TimeNotAllowed as exc:
        raise ApiError(409, str(exc), "cost_limit") from exc
    except PermissionError as exc:
        raise ApiError(403, f"error: {exc}. next: ask the person", "agent_refused") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc) or f"issue #{number} not found") from exc


@router.get("/issues/{number}/review/coder-model")
async def coder_model_preset(number: IssueParam, request: Request) -> CoderModelPreset:
    """#1066: the model and effort a "send back to the Coder" is preset with, why, what it runs now, and the round's cost."""
    ctx = ctx_of(request)
    _runtime(request)
    with Session(ctx.engine) as session:
        if session.get(IssueRow, number) is None:
            raise HTTPException(404, f"issue #{number} not found")
    found = await asyncio.to_thread(coder_preset.for_issue, ctx, number)
    if found is None:
        raise ApiError(409, f"#{number} has no \"not done\" review waiting", "not_waiting")
    preset, why, current = found
    estimate = await asyncio.to_thread(model_override.estimate_pair, RuntimePaths(ctx.project), current, preset)
    return CoderModelPreset(preset=preset, why=why, current=current, estimate=estimate)


@router.post("/issues/{number}/web-access")
async def answer_web_access(number: IssueParam, body: WebAnswerRequest, request: Request) -> WebAnswerResult:
    """#713: answer the open web access requests (Allow for this run / Always allow / Deny) of the issue's run."""
    try:
        run = await _runtime(request).answer_web_access(number, body.answers)
    except NotWaiting as exc:
        raise ApiError(409, "No web access request is open", "not_waiting") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc) or "Issue not found") from exc
    return WebAnswerResult(ticket=str(run.ticket), seq=run.seq, status=run.status)


@router.post("/issues/{number}/review/close")
async def close_review(number: IssueParam, body: CloseReviewRequest, request: Request) -> RunSummary:
    return await _review_call(number, _runtime(request).close_review(number, body))


@router.post("/issues/{number}/close-failed", status_code=204)
async def close_failed(number: IssueParam, body: CloseFailedRequest, request: Request) -> Response:
    try:
        await _runtime(request).close_failed(number, body)
    except GitHubNotConfigured as exc:
        raise HTTPException(409, str(exc)) from exc
    except GitHubError as exc:  # closing the issue failed: the task is untouched
        raise HTTPException(502, f"GitHub: {exc}") from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc) or f"issue #{number} has no run") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return Response(status_code=204)


@router.get("/issues/{number}/design-acceptance")
def design_acceptance_state(number: IssueParam, request: Request) -> dict:
    """The design acceptance of a design umbrella: its state, the flows and findings of the last round."""
    from .. import design_acceptance

    rt = _runtime(request)
    data = design_acceptance.state(rt, number)
    if not data:
        return {}
    # the screenshots are files on this machine: the web page shows them through the route below
    return {**data, "files": design_acceptance.screenshot_files(rt, number)}


@router.get("/issues/{number}/design-acceptance/screenshots/{name:path}")
def design_acceptance_screenshot(number: IssueParam, name: str, request: Request) -> FileResponse:
    """One screenshot of the last acceptance round (png / jpg inside its folder only)."""
    from .. import design_acceptance

    path = design_acceptance.screenshot_path(_runtime(request), number, name)
    if path is None:
        raise HTTPException(404, "file not found")
    return FileResponse(path, media_type={".png": "image/png", ".webp": "image/webp"}.get(path.suffix, "image/jpeg"))


@router.post("/issues/{number}/design-acceptance/accept", status_code=204)
async def accept_design(number: IssueParam, body: AcceptDesignRequest, request: Request) -> Response:
    """"Accept as is": the owner takes the design umbrella without the acceptance passing; the reason is required."""
    try:
        await _runtime(request).accept_design(number, body)
    except GitHubNotConfigured as exc:
        raise HTTPException(409, str(exc)) from exc
    except GitHubError as exc:
        raise HTTPException(502, f"GitHub: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return Response(status_code=204)


@router.post("/issues/{number}/design-acceptance/recheck", status_code=202)
async def recheck_design(number: IssueParam, request: Request) -> dict[str, Any]:
    """Run the design acceptance of a design umbrella again (open or closed; a closed one stays closed)."""
    try:
        round_no = await _runtime(request).recheck_design(number)
    except GitHubNotConfigured as exc:
        raise HTTPException(409, str(exc)) from exc
    except GitHubError as exc:
        if "not found" in str(exc).lower() or "404" in str(exc):
            raise HTTPException(404, f"issue #{number} not found") from exc
        raise HTTPException(502, f"GitHub: {exc}") from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True, "ticket": number, "round": round_no}


# -- runs --------------------------------------------------------------------------------------


@router.get("/runs")
def list_runs(
    request: Request,
    ticket: Annotated[str | None, Query(pattern=TICKET_PATTERN)] = None,
) -> list[RunSummary]:
    return _runtime(request).index.list(ticket=ticket)


@router.post("/runs/{ticket}/{seq}/approve-deploy")
async def approve_deploy(ticket: TicketParam, seq: SeqParam, request: Request) -> RunSummary:
    """Gone: a deploy always ships everything merged up to a commit, so it is not approved per ticket (docs/prod.md)."""
    raise ApiError(
        410, "Deploys are no longer approved per ticket. Use POST /api/repos/{repo}/deploy/merged.", "replaced")


def _decision_run(request: Request, ticket: str, seq: int) -> tuple[Any, int]:
    if not ticket.isdigit():
        raise HTTPException(404, "only a task's run has decisions to approve")
    return ctx_of(request), int(ticket)


@router.get("/runs/{ticket}/{seq}/decisions-hold")
def decisions_hold(ticket: TicketParam, seq: SeqParam, request: Request) -> DecisionHold:
    """The high-risk decisions of the run that hold its merge at autonomy 3 (issue #622, docs/autonomy.md)."""
    ctx, number = _decision_run(request, ticket, seq)
    return autonomy_mod.hold_status(ctx.project, ctx.engine, number, seq)


@router.post("/runs/{ticket}/{seq}/approve-decisions")
async def approve_decisions(ticket: TicketParam, seq: SeqParam, request: Request) -> DecisionHold:
    """Approve all the high-risk decisions of the run at once: the merge hold is released."""
    ctx, number = _decision_run(request, ticket, seq)
    await asyncio.to_thread(autonomy_mod.approve, ctx.engine, number, seq)
    ctx.bus.run(ticket, seq)
    ctx.bus.board()
    _runtime(request).wake()
    return await asyncio.to_thread(autonomy_mod.hold_status, ctx.project, ctx.engine, number, seq)


@router.post("/runs/{ticket}/{seq}/decisions/{decision_id}/change")
async def change_decision(
    ticket: TicketParam, seq: SeqParam, decision_id: str, body: ChangeDecisionRequest, request: Request,
) -> RunSummary:
    """Change one decision instead of approving: a feedback run carries the new choice to the Planner and the Coder."""
    ctx, number = _decision_run(request, ticket, seq)
    record = await asyncio.to_thread(_runtime(request).index.load, ticket, seq)
    decisions = await asyncio.to_thread(autonomy_mod.plan_decisions, ctx.project, record)
    decision = next((d for d in decisions if d.id == decision_id), None)
    if decision is None:
        raise HTTPException(404, f"run {seq} of #{ticket} has no decision {decision_id!r}")
    note = autonomy_mod.change_note(decision, body.choice, body.note)
    try:
        with _owner_acting(request):
            return await _runtime(request).send_back(number, note)
    except WorkflowInactive as exc:
        raise ApiError(409, str(exc), "workflow_inactive") from exc
    except MoveRefused as exc:
        raise ApiError(409, str(exc), exc.code, code=exc.code) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc) or f"issue #{number} has no run") from exc


class ConfirmRequest(BaseModel):
    """Roll back now, Toggle off and Retry verify change prod: each must be confirmed."""

    confirm: bool = False


async def _verify_action(name: str, ticket: str, seq: int, body: ConfirmRequest, request: Request) -> RunSummary:
    if not ticket.isdigit():
        raise HTTPException(404, "only a task's verify run has this action")
    if not body.confirm:
        raise HTTPException(422, "confirm must be true: this changes production")
    try:
        return await getattr(_runtime(request), name)(int(ticket), seq)
    except RecoveryRefused as exc:
        raise ApiError(409, str(exc), "not_applicable") from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/runs/{ticket}/{seq}/rollback")
async def rollback_now(ticket: TicketParam, seq: SeqParam, body: ConfirmRequest, request: Request) -> RunSummary:
    """Roll prod back to the last verified release now, then the base smoke and a merged revert PR (docs/prod.md)."""
    return await _verify_action("rollback_now", ticket, seq, body, request)


@router.post("/runs/{ticket}/{seq}/toggle-off")
async def toggle_off(ticket: TicketParam, seq: SeqParam, body: ConfirmRequest, request: Request) -> RunSummary:
    """Turn the change's feature toggle Off in prod."""
    return await _verify_action("toggle_off", ticket, seq, body, request)


@router.post("/runs/{ticket}/{seq}/retry-verify")
async def retry_verify(ticket: TicketParam, seq: SeqParam, body: ConfirmRequest, request: Request) -> RunSummary:
    """Verify the same merge again after a failed verify run."""
    return await _verify_action("retry_verify", ticket, seq, body, request)


class SandboxDecisionBody(BaseModel):
    """The answer to a verify run's sandbox hold. Deploying without a passed sandbox must be confirmed with "yes"."""

    action: SandboxDecisionAction
    confirm: str = ""


@router.post("/runs/{ticket}/{seq}/sandbox-decision")
async def sandbox_decision(ticket: TicketParam, seq: SeqParam, body: SandboxDecisionBody, request: Request) -> RunSummary:
    """Answer the sandbox stage of a verify run that is waiting for you: deploy anyway / without the sandbox (type
    "yes"), fix run, retry, stop (docs/sandbox.md)."""
    if not ticket.isdigit():
        raise HTTPException(404, "only a task's verify run has this action")
    if body.action in ("deploy_anyway", "deploy_without_sandbox") and body.confirm.strip().lower() != "yes":
        raise HTTPException(422, 'type "yes" to deploy without a passed sandbox')
    try:
        return await _runtime(request).sandbox_decision(int(ticket), body.action, seq)
    except RecoveryRefused as exc:
        raise ApiError(409, str(exc), "not_applicable") from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/runs/{ticket}/{seq}/retro/retry")
async def retry_retro(ticket: TicketParam, seq: SeqParam, request: Request) -> RunSummary:
    """Run the retro of a run again after it failed ("No learnings: the retro failed")."""
    try:
        return await _runtime(request).retry_retro(ticket, seq)
    except RecoveryRefused as exc:
        raise ApiError(409, str(exc), "not_applicable") from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/runs/{ticket}/{seq}/cancel")
async def cancel_verify(ticket: TicketParam, seq: SeqParam, request: Request) -> RunSummary:
    """Cancel a verify run that is waiting, queued or running (a task's own run is cancelled through the task)."""
    if not ticket.isdigit():
        raise HTTPException(404, "only a task's verify run can be cancelled here")
    try:
        return await _runtime(request).cancel_verify(int(ticket), seq)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


def _merge_stages_of(paths: RuntimePaths, record: RunRecord, ticket: str, seq: int) -> list[MergeStageRecord]:
    """The merge stages of the PR this run made (a stage knows its run; an older one is matched by the PR number)."""
    if not ticket.isdigit() or record.pr is None:
        return []
    return [st for st in merge_manager.list_stages(paths, ticket)
            if (st.run_seq == seq if st.run_seq is not None else st.pr == record.pr.number)]


def _story_of(paths: RuntimePaths, record: RunRecord, ticket: str, seq: int, stages: list[MergeStageRecord]) -> list[StorySentence]:
    """The run story: the planner's toggle and the Coder steps' diff stat come from the step folders."""
    toggle: str | None = None
    planner = next((s for s in sorted(record.steps, key=lambda s: s.index) if s.role == "planner" and s.files.planner), None)
    if planner is not None:
        out = _read_model(paths.step_dir(ticket, seq, planner.id) / (planner.files.planner or PLANNER_JSON), PlannerOutput)
        toggle = out.toggle.name if out and out.toggle else None
    touched: dict[str, tuple[int, int]] = {}
    for s in record.steps:
        if s.role != "coder" or not s.files.diff:
            continue
        patch = _read_text(paths.step_dir(ticket, seq, s.id) / s.files.diff)
        for f in parse_diff_stats(patch) if patch else []:
            a, d = touched.get(f.path, (0, 0))
            touched[f.path] = (a + f.additions, d + f.deletions)
    diff = DiffTotals(len(touched), sum(a for a, _ in touched.values()), sum(d for _, d in touched.values())) if touched else None
    return build_story(record, toggle=toggle, diff=diff, merge_stages=stages)


@router.get("/runs/{ticket}/{seq}")
def get_run(ticket: TicketParam, seq: SeqParam, request: Request) -> RunDetail:
    record = _load_record(request, ticket, seq)
    paths = _paths(request)
    workflow: WorkflowGraph | None = None
    snapshot = paths.run_snapshot(ticket, seq)
    if snapshot.is_file():
        try:
            workflow = graph.load_graph_file(snapshot)
        except WorkflowInvalid:
            workflow = None
    run_dir = paths.run_dir(ticket, seq).relative_to(_project(request).root)
    estimates: dict[str, int] = {}
    for st in record.steps:
        if st.status == "running" and st.node_type == "check" and st.check_kind == "test" and st.node_id not in estimates:
            est = _runtime(request).index.step_estimate_ms(st.node_id, record)
            if est is not None:
                estimates[st.node_id] = est
    stages = _merge_stages_of(paths, record, ticket, seq)
    return RunDetail(
        record=blind_pick.redact_record(record, _page(request)),
        workflow=workflow,
        columns=board_mod.flow_columns(workflow) if workflow else [],
        run_dir=run_dir.as_posix(),
        step_estimates=estimates,
        step_progress=progress.for_run(_project(request).root, record),
        merge_stages=stages,
        story=_story_of(paths, record, ticket, seq, stages),
        stack=board_mod.stack_of(_engine(request), _runtime(request).index, ticket, record.stack_on),
        autonomous_seq=_autonomous_seq(request, ticket),
    )


def _autonomous_seq(request: Request, ticket: str) -> int | None:
    """The seq of the umbrella's own run when `ticket` is an autonomous umbrella: that run is its page (#1535)."""
    if not ticket.isdigit():
        return None
    rt = _runtime(request)
    if not umbrella_money.is_autonomous(_engine(request), int(ticket)):
        return None
    run = inspector.run_of(rt, int(ticket))
    return run.seq if run is not None else None


@router.post("/runs/{ticket}/{seq}/chat")
async def run_chat(ticket: TicketParam, seq: SeqParam, body: RunChatRequest, request: Request) -> RunChatResponse:
    """The run page's chat: the orchestrator answers from the run's state and may propose actions (the web confirms)."""
    record = _load_record(request, ticket, seq)
    if record.kind == "explore":
        raise HTTPException(422, "the chat is not available for explore runs")
    runtime = _runtime(request)
    settings = settings_mod.load_settings(_project(request))
    try:
        return await run_run_chat(
            _project(request), settings, runtime.ports.agents, record, body, runtime.index.list(ticket=ticket),
            home=get_hub(request).home, repo_id=ctx_of(request).id,
        )
    except SkillRefused as exc:
        raise ApiError(exc.status, str(exc), exc.reason) from exc
    except RunChatError as exc:
        raise HTTPException(502, f"The orchestrator could not answer: {exc}") from exc


@router.get("/runs/{ticket}/{seq}/research")
def get_research(ticket: TicketParam, seq: SeqParam, request: Request) -> PlainTextResponse:
    """The research document of a finished deep-research run (docs/research-workflow.md), Markdown."""
    _load_record(request, ticket, seq)
    path = _paths(request).run_dir(ticket, seq) / RESEARCH_MD
    try:
        with path.open("rb") as fh:
            data = fh.read(MAX_FILE_BYTES)
    except OSError as exc:
        raise HTTPException(404, "no research document for this run") from exc
    return PlainTextResponse(data.decode("utf-8", errors="replace"), media_type="text/markdown")


@router.get("/runs/{ticket}/{seq}/setup.log")
def get_setup_log(ticket: TicketParam, seq: SeqParam, request: Request) -> PlainTextResponse:
    """The worktree install output of a run (phase 6 §4), raw text."""
    _load_record(request, ticket, seq)
    path = _paths(request).run_dir(ticket, seq) / "setup.log"
    try:
        with path.open("rb") as fh:
            data = fh.read(MAX_FILE_BYTES)
    except OSError as exc:
        raise HTTPException(404, "no setup log for this run") from exc
    return PlainTextResponse(data.decode("utf-8", errors="replace"))


@router.get("/runs/{ticket}/{seq}/events")
def get_run_events(ticket: TicketParam, seq: SeqParam, request: Request) -> list[RunEvent]:
    _load_record(request, ticket, seq)
    path = _paths(request).events(ticket, seq)
    if not path.is_file():
        return []
    events: list[RunEvent] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            events.append(RunEvent.model_validate_json(line))
        except ValidationError:
            continue  # a partial or corrupt line must not hide the rest of the feed
    return events


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return None


def _read_model[M: BaseModel](path: Path, model: type[M]) -> M | None:
    text = _read_text(path)
    if text is None:
        return None
    try:
        return model.model_validate_json(text)
    except ValidationError:
        return None


def parse_diff_stats(patch: str) -> list[DiffFileStat]:
    """Per-file +/- counts from a unified diff (`git show` output)."""
    files: list[DiffFileStat] = []
    path: str | None = None
    additions = deletions = 0
    in_hunk = False

    def flush() -> None:
        if path is not None:
            files.append(DiffFileStat(path=path, additions=additions, deletions=deletions))

    for line in patch.splitlines():
        if line.startswith("diff --git "):
            flush()
            additions = deletions = 0
            in_hunk = False
            # "diff --git a/<path> b/<path>": the b/ side is the final name
            path = line.split(" b/", 1)[1] if " b/" in line else line[len("diff --git "):]
        elif line.startswith("@@"):
            in_hunk = True
        elif in_hunk and line.startswith("+"):
            additions += 1
        elif in_hunk and line.startswith("-"):
            deletions += 1
    flush()
    return files


def _count_lines(path: Path) -> int:
    try:
        with path.open("rb") as fh:
            return sum(1 for _ in fh)
    except FileNotFoundError:
        return 0


def _planner_text(role: str, hide: set[str], text: str | None) -> str | None:
    """#1473: the Planner's plan text can name the choice behind a question the owner has not picked yet."""
    return blind_pick.HIDDEN_TEXT if role == "planner" and hide and text else text


@router.get("/runs/{ticket}/{seq}/steps/{step_id}")
def get_step(ticket: TicketParam, seq: SeqParam, step_id: StepParam, request: Request) -> StepDetail:
    record, step_dir = _step_dir(request, ticket, seq, step_id)
    step = next(s for s in record.steps if s.id == step_id)
    patch = _read_text(step_dir / DIFF_PATCH)
    research_text = _read_text(step_dir / RESEARCH_JSON)
    research: list[ResearchItem] | None = None
    if research_text is not None:
        try:
            research = [ResearchItem.model_validate(i) for i in json.loads(research_text)]
        except (ValueError, ValidationError, TypeError):
            research = None
    page = _page(request)
    hide = blind_pick.hidden_in_record(record, page)  # #1473: no pick of a question the owner has not picked yet
    review = _read_model(step_dir / REVIEW_JSON, StepReview) or step.review
    review = blind_pick.redact_review(review, page)
    step = step.model_copy(update={"review": blind_pick.redact_review(step.review, page)}) if step.review is not None else step
    if review is not None:  # "Reply on GitHub instead": the review comment's link, derived when served
        url = review_comment_url(record.issue.url if record.issue else None, review.comment_id)
        review = review.model_copy(update={"comment_url": url})
        if step.review is not None:
            step = step.model_copy(update={"review": step.review.model_copy(update={"comment_url": url})})
    return StepDetail(
        planner=blind_pick.redact_planner(_read_model(step_dir / PLANNER_JSON, PlannerOutput), hide, blind_pick.orders_in_record(record)),
        research=research,
        review=review,
        step=step,
        output=_planner_text(step.role, hide, _read_text(step_dir / OUTPUT_MD)),
        findings_check=_read_model(step_dir / FINDINGS_CHECK_JSON, FindingsCheckReport),
        verdict=_with_outcomes(request, record, step_id, _read_model(step_dir / VERDICT_JSON, VerdictOutput)),
        result=_read_model(step_dir / RESULT_JSON, CheckRunResult),
        diff_files=parse_diff_stats(patch) if patch is not None else None,
        trace_lines=_count_lines(step_dir / TRACE_JSONL),
    )


def _with_raised(request: Request, record: RunRecord, step_id: str, findings: list[Finding]) -> list[Finding]:
    """How many rounds in a row this reviewer raised each finding (its earlier succeeded steps of the same node)."""
    step = next((s for s in record.steps if s.id == step_id), None)
    if step is None or step.role != "reviewer":
        return findings
    paths = _paths(request)
    earlier = []
    for s in record.steps:
        if s.node_id == step.node_id and s.index < step.index and s.status == "succeeded":
            v = _read_model(paths.step_dir(record.ticket, record.seq, s.id) / VERDICT_JSON, VerdictOutput)
            if v is not None:
                earlier.append(list(v.findings))
    counts = finding_merge.repeat_counts(earlier, findings)
    return [f.model_copy(update={"raised": n}) if n != f.raised else f for f, n in zip(findings, counts)]


def _with_outcomes(
    request: Request, record: RunRecord, step_id: str, verdict: VerdictOutput | None,
) -> VerdictOutput | None:
    """Put each finding's outcome (the `findings` table) next to it; a missing table or row leaves it empty."""
    if verdict is None or not verdict.findings:
        return verdict
    verdict = verdict.model_copy(update={"findings": _with_raised(request, record, step_id, verdict.findings)})
    try:
        with Session(_engine(request)) as s:
            rows = s.exec(select(FindingRow).where(
                FindingRow.run_ticket == record.ticket, FindingRow.run_seq == record.seq,
                FindingRow.step_id == step_id)).all()
    except Exception:  # noqa: BLE001 - outcomes are extra; the verdict itself still shows
        return verdict
    by_ordinal = {r.ordinal: r for r in rows}
    findings = []
    for i, f in enumerate(verdict.findings):
        row = by_ordinal.get(i)
        if row is not None and row.outcome:
            f = f.model_copy(update={"outcome": row.outcome, "outcome_at": iso(row.outcome_at) if row.outcome_at else None})
        findings.append(f)
    return verdict.model_copy(update={"findings": findings})


@router.get("/runs/{ticket}/{seq}/steps/{step_id}/trace")
def get_trace(
    ticket: TicketParam,
    seq: SeqParam,
    step_id: StepParam,
    request: Request,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_TRACE_LIMIT)] = 500,
    agent: AgentQuery = None,
) -> TracePage:
    record, step_dir = _step_dir(request, ticket, seq, step_id)
    step = next(s for s in record.steps if s.id == step_id)
    path = _agent_dir(step_dir, agent) / TRACE_JSONL
    entries, next_offset = read_trace(path, offset, limit)
    finished = step.status not in ("running", "pending")
    sub = next((a for a in step.agents if a.index == agent), None) if agent is not None else None
    if sub is not None:  # a research sub-agent's trace ends with that agent, not with the whole swarm
        finished = finished or sub.status not in ("running", "pending")
    if step.role == "planner" and blind_pick.hidden_in_record(record, _page(request)):
        entries = blind_pick.redact_trace(entries)  # #1473: the Planner's own words hold its pick
    return TracePage(entries=entries, next_offset=next_offset, done=finished and next_offset >= _count_lines(path))


@router.get("/runs/{ticket}/{seq}/merge/{n}/resolve/{k}/trace")
def get_merge_resolve_trace(
    ticket: TicketParam,
    seq: SeqParam,
    n: Annotated[int, PathParam(ge=1, le=100000)],
    k: Annotated[str, PathParam(pattern=r"^[1-9]\d{0,2}(-[1-9]\d{0,2})?$")],
    request: Request,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_TRACE_LIMIT)] = 500,
) -> TracePage:
    """The trace of the Coder's round `k` on the conflicts of merge stage `n` (it must be a stage of this run's PR). `k`
    is the round, or `<rebase>-<round>` for the rounds of a re-rebase (`merge/resolve-2-1`)."""
    return _merge_round_trace(request, ticket, seq, n, f"merge/resolve-{k}", "conflict", k, offset, limit)


@router.get("/runs/{ticket}/{seq}/merge/{n}/fix/{k}/trace")
def get_merge_fix_trace(
    ticket: TicketParam,
    seq: SeqParam,
    n: Annotated[int, PathParam(ge=1, le=100000)],
    k: Annotated[str, PathParam(pattern=r"^[1-9]\d{0,2}(-[1-9]\d{0,2})?$")],
    request: Request,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_TRACE_LIMIT)] = 500,
) -> TracePage:
    """The trace of the Coder's round `k` fixing the tests after the rebase of merge stage `n`."""
    return _merge_round_trace(request, ticket, seq, n, f"merge/fix-{k}", "fix", k, offset, limit)


def _merge_round_trace(request: Request, ticket: str, seq: int, n: int, rel: str, what: str, k: str, offset: int,
                       limit: int) -> TracePage:
    record = _load_record(request, ticket, seq)
    paths = _paths(request)
    stage = next((s for s in _merge_stages_of(paths, record, ticket, seq) if s.n == n), None)
    if stage is None or rel not in stage.resolve_dirs:
        raise HTTPException(404, f"no {what} trace {k} in merge stage {n} of run {ticket}/{seq}")
    path = paths.ticket_dir(ticket) / rel / TRACE_JSONL
    entries, next_offset = read_trace(path, offset, limit)
    return TracePage(entries=entries, next_offset=next_offset,
                     done=stage.status != "running" and next_offset >= _count_lines(path))


@router.get("/runs/{ticket}/{seq}/steps/{step_id}/files/{name:path}")
def get_step_file(
    ticket: TicketParam, seq: SeqParam, step_id: StepParam, name: str, request: Request, agent: AgentQuery = None
) -> Response:
    record, step_dir = _step_dir(request, ticket, seq, step_id)
    step_dir = _agent_dir(step_dir, agent)
    not_found = HTTPException(404, f"file {name!r} not found")
    planner_hidden = next((s.role for s in record.steps if s.id == step_id), "") == "planner" and bool(blind_pick.hidden_in_record(record, _page(request)))
    is_artifact = bool(ARTIFACT_RE.match(name))
    if name not in SERVABLE_STEP_FILES and not BLOB_RE.match(name) and not is_artifact:
        raise not_found
    base = step_dir.resolve()
    path = (base / name).resolve()
    if not path.is_relative_to(base) or not path.is_file():
        raise not_found
    if planner_hidden:  # #1473: the Planner's text, output and blobs hold its pick until the owner has made theirs
        return PlainTextResponse(blind_pick.HIDDEN_TEXT, media_type="text/plain; charset=utf-8")
    if is_artifact:
        return FileResponse(path, media_type=ARTIFACT_MEDIA[path.suffix], filename=path.name if path.suffix != ".png" else None)
    size = path.stat().st_size
    with path.open("rb") as fh:
        data = fh.read(MAX_FILE_BYTES)
    text = data.decode("utf-8", errors="replace")
    if size > MAX_FILE_BYTES:
        text += f"\n\n[truncated: showing the first {MAX_FILE_BYTES // (1024 * 1024)} MB of {size} bytes]\n"
    return PlainTextResponse(text, media_type="text/plain; charset=utf-8")


@router.get("/runs/{ticket}/{seq}/phone-audit")
def get_phone_audit(ticket: TicketParam, seq: SeqParam, request: Request) -> PhoneShots:
    """The before/after phone shots of the run (docs/phone-audit.md, "Reviewers"); empty when none were made."""
    _load_record(request, ticket, seq)
    return phone_audit_mod.shots_view(_paths(request).run_dir(ticket, seq))


@router.get("/runs/{ticket}/{seq}/phone-audit/{side}/{path:path}")
def get_phone_audit_image(ticket: TicketParam, seq: SeqParam, side: str, path: str, request: Request) -> FileResponse:
    _load_record(request, ticket, seq)
    not_found = HTTPException(404, "file not found")
    if side not in ("before", "after"):
        raise not_found
    base = (_paths(request).run_dir(ticket, seq) / "phone-audit" / side).resolve()
    file = (base / path).resolve()
    if not file.is_relative_to(base) or not file.is_file() or file.suffix not in (".png", ".jpg"):
        raise not_found
    return FileResponse(file, media_type="image/png" if file.suffix == ".png" else "image/jpeg")


# -- runtime control ---------------------------------------------------------------------------


@router.get("/runtime")
def get_runtime(request: Request) -> RuntimeStatus:
    return _runtime(request).status()


@router.post("/runtime/pause")
async def pause_runtime(request: Request) -> RuntimeStatus:
    return await _runtime(request).pause()


@router.post("/runtime/resume")
async def resume_runtime(request: Request) -> RuntimeStatus:
    return await _runtime(request).resume()


# -- settings, doctor, explore -----------------------------------------------------------------


@router.get("/settings")
def get_settings(request: Request) -> RepoSettingsView:
    return settings_mod.repo_settings_view(_project(request))


@router.put("/settings")
def put_settings(body: RepoSettings, request: Request) -> RepoSettingsView:
    default = body.default_workflow
    if default is not None and not WorkflowStore(_project(request)).exists(default):
        raise HTTPException(422, f"default workflow {default!r} does not exist")
    project = _project(request)
    stored = settings_mod.load_repo_settings(project)
    merged = settings_mod.keep_unsent(stored, body)  # a field the client did not send keeps its value; a sent null inherits
    if "web_access" not in body.model_fields_set:  # load_repo_settings marks it as set; an unsent block must stay untouched in config.yaml
        merged.model_fields_set.discard("web_access")
    if body.tests_in == "ci" and stored.tests_in != "ci":
        refusal = merge_tests_default.refuse_tests_in_ci(project)
        if refusal:
            raise HTTPException(422, refusal)
    global_ = settings_mod.load_global_settings(project.home)  # #1350: one comparison at a time, on what would be in force
    conflict = settings_mod.tip_conflict(merged.tip_effort or global_.tip_effort, merged.tip_model or global_.tip_model)
    if conflict:
        raise HTTPException(409, conflict)
    saved = settings_mod.save_repo_settings(project, merged)
    bus = _bus(request)
    bus.runtime()
    bus.board()
    return saved


@router.get("/doctor")
def get_doctor(request: Request) -> DoctorReport:
    ctx = ctx_of(request)
    return doctor_mod.run(ctx.project, ctx.runtime, ctx.engine)


@router.post("/explore")
async def explore(request: Request, body: ExploreRequest | None = None) -> RunSummary:
    start = _runtime(request).start_explore
    mode = (body or ExploreRequest()).mode
    try:
        if "mode" in inspect.signature(start).parameters:
            return await start(mode=mode)
        return await start()  # an engine without explore modes (stub)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/explore/cancel")
async def cancel_explore(request: Request) -> RunSummary:
    try:
        return await _runtime(request).cancel_explore()
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
