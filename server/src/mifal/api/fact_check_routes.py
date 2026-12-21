"""Fact checks: list, one with its history, create (and run), run again (#1216, docs/challenger.md). Every route answers
404 `reason: feature_off` while the toggle `mifal-1204-challenger` is off."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request

from .. import challenges, fact_checks
from ..db import FactCheckRow, FactCheckRunRow
from ..schemas import FactCheck, FactCheckCreateRequest, FactCheckDetail, FactCheckRun
from ..vcs.git import GitCli
from .deps import ApiError, ctx_of, resolve_ctx
from .manager_routes import person_of
from ..runtime.paths import RuntimePaths

router = APIRouter(prefix="/api/repos/{repo}/fact-checks", dependencies=[Depends(resolve_ctx)])


def _gate(request: Request) -> None:
    if not challenges.enabled(ctx_of(request).project.home):
        raise ApiError(404, f"error: the Challenger is off. next: turn on {challenges.TOGGLE} on the Toggles page", "feature_off")


AGENT_HEADER = "x-mifal-agent"


def from_agent(request: Request) -> bool:
    """A mifal agent marks its calls with `X-Mifal-Agent: 1` (the CLI sets it when `MIFAL_AGENT=1`)."""
    return request.headers.get(AGENT_HEADER, "").strip() in ("1", "true")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _refused(exc: challenges.ChallengeError) -> ApiError:
    return ApiError(exc.status, exc.message, "fact_check_refused")


def _check(row: FactCheckRow) -> dict:
    return {
        "id": row.id, "subject_kind": row.subject_kind, "subject": row.subject, "script": row.script,
        "expect_exit": row.expect_exit, "expect_contains": row.expect_contains, "timeout_s": row.timeout_s,
        "author": row.author, "last_result": row.last_result, "last_at": row.last_at, "last_output": row.last_output,
        "files": fact_checks.files_of(row), "due_at": row.due_at, "created_at": row.created_at,
        "approval": fact_checks.effective_approval(row), "proves": row.proves or "", "answered_by": row.answered_by,
        "answered_at": row.answered_at,
    }


def _run_row(row: FactCheckRunRow) -> FactCheckRun:
    return FactCheckRun(
        id=row.id or 0, at=row.at, result=row.result, exit_code=row.exit_code, duration_ms=row.duration_ms,
        output_tail=row.output_tail, commit=row.commit,
    )


async def _run(request: Request, check_id: int) -> FactCheckRow:
    """Run one check in a thread: 409 when another one is running, 404 unknown."""
    ctx = ctx_of(request)
    git = ctx.runtime.ports.git if ctx.runtime is not None else None
    gh = ctx.runtime.ports.github if ctx.runtime is not None else None
    git = git or GitCli(ctx.project.root)
    try:
        base = await asyncio.to_thread(fact_checks.resolve_base, ctx.project, gh)
        return await asyncio.to_thread(
            fact_checks.run_check, ctx.engine, git, RuntimePaths(ctx.project), base, check_id, _now(),
            home=ctx.project.home, wait=False,
            hold=fact_checks.hold_from_thread(ctx.runtime.git_lock, asyncio.get_running_loop()) if ctx.runtime is not None else None,
        )
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc


@router.get("", response_model=list[FactCheck])
def list_(request: Request, subject: str | None = None) -> list[FactCheck]:
    """Newest first; `?subject=` narrows the list to one note or challenge."""
    _gate(request)
    return [FactCheck.model_validate(_check(r)) for r in fact_checks.list_checks(ctx_of(request).engine, subject)]


@router.post("", response_model=FactCheckDetail)
async def create(body: FactCheckCreateRequest, request: Request) -> FactCheckDetail:
    """Store a check and run it right away. 422 on a bad script, timeout or file; 404 unknown challenge. A check an agent
    makes (`X-Mifal-Agent`), or the Challenger's, waits for the owner and is not run (#1265)."""
    _gate(request)
    engine = ctx_of(request).engine
    try:
        row = fact_checks.create(
            engine, _now(), subject_kind=body.subject_kind, subject=body.subject, script=body.script,
            expect_exit=body.expect_exit, expect_contains=body.expect_contains, timeout_s=body.timeout_s,
            author=body.author, files=body.files, proves=body.proves, by_person=not from_agent(request),
        )
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc
    if not fact_checks.is_approved(row):
        return _detail(engine, row.id or 0)
    try:
        await _run(request, row.id or 0)
    except ApiError as exc:
        if exc.status != 409:  # busy: it is stored and runs with the next pass
            raise
    return _detail(engine, row.id or 0)


def _detail(engine, check_id: int) -> FactCheckDetail:
    row = fact_checks.get(engine, check_id)
    runs = [_run_row(r) for r in fact_checks.history(engine, check_id)]
    return FactCheckDetail.model_validate({**_check(row), "history": runs})


@router.get("/{check_id}", response_model=FactCheckDetail)
def one(check_id: int, request: Request) -> FactCheckDetail:
    """One check with its last runs, newest first. 404 unknown."""
    _gate(request)
    try:
        return _detail(ctx_of(request).engine, check_id)
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc


@router.post("/{check_id}/run", response_model=FactCheckDetail)
async def run_again(check_id: int, request: Request) -> FactCheckDetail:
    """Run it again now. 404 unknown; 409 while another check is running."""
    _gate(request)
    await _run(request, check_id)
    return _detail(ctx_of(request).engine, check_id)


async def _answer(check_id: int, request: Request, allow: bool) -> FactCheckDetail:
    _gate(request)
    if from_agent(request):
        raise ApiError(403, "error: only a person answers a fact check. next: ask the owner to allow or deny it on the card", "agent_refused")
    ctx = ctx_of(request)
    try:
        fact_checks.answer(ctx.engine, check_id, allow, person_of(request), _now(), home=ctx.project.home)
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc
    if allow:
        try:
            await _run(request, check_id)
        except ApiError as exc:
            if exc.status != 409:  # busy: it is allowed and runs with the next pass
                raise
    return _detail(ctx.engine, check_id)


@router.post("/{check_id}/approve", response_model=FactCheckDetail)
async def approve(check_id: int, request: Request) -> FactCheckDetail:
    """Allow the waiting script and run it at once. 403 for an agent; 404 unknown; 409 when it was answered already."""
    return await _answer(check_id, request, True)


@router.post("/{check_id}/deny", response_model=FactCheckDetail)
async def deny(check_id: int, request: Request) -> FactCheckDetail:
    """Deny the waiting script: it is kept and never runs. 403 for an agent; 404 unknown; 409 when answered already."""
    return await _answer(check_id, request, False)
