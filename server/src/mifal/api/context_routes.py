"""What each agent step was given (#714, docs/context.md): one step, one run, the repo's medians."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ..runtime import context_report
from ..runtime.paths import CONTEXT_JSON
from ..schemas import ContextReport, RepoContextStats, RunContext, RunContextStep
from .deps import ctx_of, resolve_ctx
from .runtime_routes import (
    AgentQuery,
    SeqParam,
    StepParam,
    TicketParam,
    _agent_dir,
    _load_record,
    _paths,
    _read_model,
    _step_dir,
)

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])


@router.get("/runs/{ticket}/{seq}/steps/{step_id}/context")
def get_step_context(
    ticket: TicketParam, seq: SeqParam, step_id: StepParam, request: Request, agent: AgentQuery = None,
) -> ContextReport | None:
    """The step's `context.json`, or null for a step without one (an older run, a check, a step still starting)."""
    _, step_dir = _step_dir(request, ticket, seq, step_id)
    return _read_model(_agent_dir(step_dir, agent) / CONTEXT_JSON, ContextReport)


@router.get("/runs/{ticket}/{seq}/context")
def get_run_context(ticket: TicketParam, seq: SeqParam, request: Request) -> RunContext:
    """The run page's summary: each agent step's starting and peak context, and the largest."""
    record = _load_record(request, ticket, seq)
    paths = _paths(request)
    steps: list[RunContextStep] = []
    for s in record.steps:
        rep = _read_model(paths.step_dir(ticket, seq, s.id) / CONTEXT_JSON, ContextReport)
        if rep is not None:
            steps.append(RunContextStep(
                step_id=s.id, node_name=s.node_name, role=rep.role, start_tokens=rep.start_tokens,
                peak_tokens=rep.peak_tokens, warnings=rep.warnings,
            ))
    largest = max(steps, key=lambda x: x.peak_tokens).step_id if steps else None
    return RunContext(steps=steps, largest=largest, warnings=sum(len(x.warnings) for x in steps))


@router.get("/context")
def get_repo_context(request: Request) -> RepoContextStats:
    """Median starting context and peak by role over the last 30 days, and each prompt section's size over time."""
    ctx = ctx_of(request)
    paths = _paths(request)
    reports = context_report.scan(paths.root, now=context_report.now_utc())
    return context_report.repo_stats(reports, context_report.warn_threshold(ctx.project))
