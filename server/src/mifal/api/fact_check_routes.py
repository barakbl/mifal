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
from ..runtime.paths import RuntimePaths

router = APIRouter(prefix="/api/repos/{repo}/fact-checks", dependencies=[Depends(resolve_ctx)])


def _gate(request: Request) -> None:
    if not challenges.enabled(ctx_of(request).project.home):
        raise ApiError(404, f"error: the Challenger is off. next: turn on {challenges.TOGGLE} on the Toggles page", "feature_off")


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
    """Store a check and run it right away. 422 on a bad script, timeout or file; 404 unknown challenge."""
    _gate(request)
    engine = ctx_of(request).engine
    try:
        row = fact_checks.create(
            engine, _now(), subject_kind=body.subject_kind, subject=body.subject, script=body.script,
            expect_exit=body.expect_exit, expect_contains=body.expect_contains, timeout_s=body.timeout_s,
            author=body.author, files=body.files,
        )
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc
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
