"""Start an autonomous umbrella and read its log (docs/autonomous-umbrella.md). Behind `mifal-1522-autonomous-umbrella`."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import autonomous
from ..runtime import origin, umbrella_contract, umbrella_result
from ..runtime import integration
from ..runtime.ports import GitError
from ..runtime.redact import project_redactor
from ..schemas import (
    AutonomousStart, AutonomousStartRequest, RaiseLimitRequest, StartChecks, UmbrellaDropRequest, UmbrellaFixRequest, UmbrellaLog, UmbrellaResult,
)
from ..settings import load_settings
from ..tailscale import LOGIN_HEADER
from .deps import ApiError, ctx_of, resolve_ctx
from .gates import AGENT_REFUSED, from_agent
from .runtime_routes import issue_error_response

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])


def _start_gates(ctx: Any) -> None:
    """The refusals the start and the checks share: toggle, umbrellas, runtime."""
    if not autonomous.toggle_on(ctx):
        raise ApiError(
            404, "error: autonomous umbrellas are off. next: turn on mifal-1522-autonomous-umbrella on the Toggles page",
            "feature_off",
        )
    if not load_settings(ctx.project).umbrellas:
        raise ApiError(409, "error: umbrellas are off. next: turn on mifal-167-umbrellas on the Toggles page", "umbrellas_off")
    if ctx.runtime is None:
        raise ApiError(503, "error: the runtime is disabled. next: start mifal serve with the runtime on", "runtime_off")


@router.get("/umbrella/autonomous/checks")
def start_checks(request: Request) -> StartChecks:
    """The checks before a start and the board it would run on. It creates nothing (plain `def`: it reads GitHub)."""
    ctx = ctx_of(request)
    _start_gates(ctx)
    try:
        return autonomous.checks_view(ctx)
    except autonomous.StartError as exc:
        raise ApiError(exc.status, exc.detail, exc.reason, **exc.extra) from exc


@router.post("/umbrella/autonomous")
async def start_autonomous(body: AutonomousStartRequest, request: Request) -> AutonomousStart:
    """Create the umbrella and its contract ticket, put them on one shared branch and move the umbrella to Ready. The owner
    only, and safe to repeat: the same goal and tickets go on where an earlier try stopped."""
    if from_agent(request):  # the gate refuses an agent only when the owner key is on
        raise ApiError(403, AGENT_REFUSED, "agent_refused")
    ctx = ctx_of(request)
    if body.new_tickets:
        from .workflow_routes import _check_batch

        _check_batch(body.new_tickets)  # 422: a repeated key, an unknown blocker, a cycle
    _start_gates(ctx)
    try:
        with origin.acting("owner", request.headers.get(LOGIN_HEADER, "").strip().lower() or "owner"):
            return await autonomous.start(ctx, body)
    except autonomous.StartError as exc:
        raise ApiError(exc.status, exc.detail, exc.reason, **exc.extra) from exc
    except Exception as exc:  # noqa: BLE001 - mapped below, re-raised when unknown
        resp = issue_error_response(exc, 0)
        if resp is None:
            raise
        raise resp from exc


@router.get("/umbrella/{number}/log")
def umbrella_log(number: int, request: Request) -> UmbrellaLog:
    """The flag, the limit and the automatic decisions of an umbrella, oldest first. It answers with the toggle off too:
    an umbrella that started goes on."""
    if number < 1:
        raise HTTPException(422, "the number must be 1 or more")
    ctx = ctx_of(request)
    if ctx.runtime is None:
        raise HTTPException(503, "the runtime is disabled")
    return autonomous.log_view(ctx.runtime, number)


@router.post("/umbrella/{number}/limit")
async def raise_limit(number: int, body: RaiseLimitRequest, request: Request) -> UmbrellaLog:
    """Raise the dollar limit of an autonomous umbrella. The owner only: a mifal agent gets 403. It works with the toggle off,
    because an umbrella that started goes on. A value that is not higher is refused."""
    from ..runtime import umbrella_money

    if from_agent(request):  # the gate refuses an agent only when the owner key is on
        raise ApiError(403, AGENT_REFUSED, "agent_refused")
    if number < 1:
        raise HTTPException(422, "the number must be 1 or more")
    ctx = ctx_of(request)
    rt = ctx.runtime
    if rt is None:
        raise ApiError(503, "error: the runtime is disabled. next: start mifal serve with the runtime on", "runtime_off")
    if not umbrella_money.is_autonomous(rt.engine, number):
        raise ApiError(409, f"error: #{number} is not an autonomous umbrella. next: give the number of one", "not_autonomous")
    current = umbrella_money.limit_of(rt.engine, number) or 0.0
    if body.limit_usd <= current:
        raise ApiError(409, f"error: the limit is already ${current:g}. next: give a higher number", "limit_not_higher")
    try:
        umbrella_money.raise_limit(rt, number, body.limit_usd)
    except LookupError as exc:
        raise ApiError(409, f"error: the umbrella has no run to log to yet. next: move it to Ready first ({exc})", "not_started") from exc
    rt.wake()
    return autonomous.log_view(rt, number)


# ------------------------------------------------------------------ the result and the owner's three routes (#1532)


def _gate_runtime(request: Request, number: int) -> Any:
    if number < 1:
        raise HTTPException(422, "the number must be 1 or more")
    rt = ctx_of(request).runtime
    if rt is None:
        raise ApiError(503, "error: the runtime is disabled. next: start mifal serve with the runtime on", "runtime_off")
    return rt


def _refused(exc: umbrella_result.GateError) -> ApiError:
    return ApiError(exc.status, exc.detail, exc.reason)


@router.get("/umbrella/{number}/result")
def umbrella_result_view(number: int, request: Request) -> UmbrellaResult:
    """What the owner reads when the gate has ended: one route for the whole result. It answers with the toggle off too."""
    rt = _gate_runtime(request, number)
    try:
        return UmbrellaResult.model_validate(umbrella_result.result(rt, number))
    except umbrella_result.GateError as exc:
        raise _refused(exc) from exc


async def _owner_action(request: Request, number: int, action: Any) -> UmbrellaResult:
    """The owner only (a mifal agent gets 403). Works with the toggle off: an umbrella that started goes on."""
    if from_agent(request):  # the gate refuses an agent only when the owner key is on
        raise ApiError(403, AGENT_REFUSED, "agent_refused")
    rt = _gate_runtime(request, number)
    try:
        with origin.acting("owner", request.headers.get(LOGIN_HEADER, "").strip().lower() or "owner"):
            await action(rt)
    except umbrella_result.GateError as exc:
        raise _refused(exc) from exc
    except umbrella_contract.ContractError as exc:
        raise ApiError(409, f"error: {exc.errors[0]}. next: check the contract file", "busy") from exc
    except GitError as exc:  # #1571: nothing was stored (the worktree is reset); the same click works later
        why = " ".join(project_redactor(rt.project).text(str(exc)).split())[:200] or "git failed"
        raise ApiError(
            409, f"error: git could not update the shared branch ({why}). next: check the connection to GitHub and press it again; nothing was changed",
            "git_failed",
        ) from exc
    rt.wake()
    rt._spawn_side_job(integration.advance_all(rt))  # noqa: SLF001
    return UmbrellaResult.model_validate(umbrella_result.result(rt, number))


@router.post("/umbrella/{number}/fix")
async def umbrella_fix(number: int, body: UmbrellaFixRequest, request: Request) -> UmbrellaResult:
    """Chosen rows and the owner's words become fix tickets and the gate goes on. An empty body checks again."""
    return await _owner_action(request, number, lambda rt: umbrella_result.fix(rt, number, body.rows, body.words))


@router.post("/umbrella/{number}/drop")
async def umbrella_drop(number: int, body: UmbrellaDropRequest, request: Request) -> UmbrellaResult:
    """Remove an open promise and its test, with a row in the log."""
    return await _owner_action(request, number, lambda rt: umbrella_result.drop(rt, number, body.promise))


@router.post("/umbrella/{number}/approve")
async def umbrella_approve(number: int, request: Request) -> UmbrellaResult:
    """Approve the final PR: the merge mark is set on it, and the normal merge line does the rest."""
    return await _owner_action(request, number, lambda rt: umbrella_result.approve(rt, number))
