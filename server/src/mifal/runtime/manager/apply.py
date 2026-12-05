"""The owner applies one of the manager's options, or dismisses the item (docs/manager.md).

`ACTIONS` is the table of the actions the manager may suggest, each one a call that already exists for the app's own
buttons. The action catalog (#412) replaces it. Nothing here runs unless the owner clicked."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from sqlmodel import Session

from ...db import IssueRow, ManagerProblemRow
from ...schemas import AnswerReviewRequest
from ..engine import MoveRefused, NotWaiting, WorkflowInactive
from ..ports import GitHubError
from . import store

if TYPE_CHECKING:
    from ...hub import RepoContext

log = logging.getLogger("mifal.manager")

MAX_NOTE = 4000


class ApplyError(Exception):
    """The click cannot be done as things are now. `status` is the HTTP status the API answers with."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


Action = Callable[["RepoContext", ManagerProblemRow, dict[str, Any], str], Awaitable[str]]


def _runtime(ctx: RepoContext) -> Any:
    if ctx.runtime is None:
        raise ApplyError(503, "The runtime is disabled")
    return ctx.runtime


def _ticket(row: ManagerProblemRow) -> int:
    if row.ticket is None:
        raise ApplyError(409, "This problem has no ticket")
    return row.ticket


async def _resume(ctx: RepoContext, row: ManagerProblemRow, params: dict[str, Any], label: str) -> str:
    n = _ticket(row)
    run = await _runtime(ctx).retry_issue(n, "resume")
    return f"Resumed #{n}: run {run.seq} is {run.status}."


async def _send_back(ctx: RepoContext, row: ManagerProblemRow, params: dict[str, Any], label: str) -> str:
    n = _ticket(row)
    note = str(params.get("note") or "").strip()[:MAX_NOTE] or label
    run = await _runtime(ctx).send_back(n, note)
    return f"Sent #{n} back to the Coder: run {run.seq} is {run.status}."


async def _retry_env(ctx: RepoContext, row: ManagerProblemRow, params: dict[str, Any], label: str) -> str:
    n = _ticket(row)
    await _runtime(ctx).answer_review(n, AnswerReviewRequest())
    return f"Retrying #{n}: the run continues."


async def _rerun_ci(ctx: RepoContext, row: ManagerProblemRow, params: dict[str, Any], label: str) -> str:
    from ... import merge_ci

    n = _ticket(row)
    rt = _runtime(ctx)
    github = rt.ports.github
    if github is None:
        raise ApplyError(409, "Not connected to GitHub")
    head = str(store.data_of(row).get("head") or "")
    if not head:
        record = rt.index.latest_for_issue(n)
        if record is None or record.pr is None:
            raise ApplyError(409, f"#{n} has no PR")
        head = (await asyncio.to_thread(github.get_pr, record.pr.number)).head_sha
    checks = await asyncio.to_thread(github.list_checks, head)
    run_id, _ = merge_ci.run_id_of(checks)
    if run_id is None:
        raise ApplyError(409, f"No CI run was found for #{n}")
    await asyncio.to_thread(github.rerun_failed_jobs, run_id)
    return f"Re-running the failed CI jobs of #{n} (run {run_id})."


async def _retry_merge(ctx: RepoContext, row: ManagerProblemRow, params: dict[str, Any], label: str) -> str:
    from ...api.deps import ApiError
    from ...api.workflow_routes import run_merge_manager

    n = _ticket(row)
    rt = _runtime(ctx)
    with Session(ctx.engine) as s:
        issue = s.get(IssueRow, n)
    record = rt.index.latest_for_issue(n)
    workflow = (issue.workflow_id if issue is not None else None) or (record.workflow_id if record else None)
    if workflow is None:
        raise ApplyError(409, f"#{n} is not on a board")
    try:
        result = await run_merge_manager(ctx, workflow, n)
    except ApiError as exc:
        raise ApplyError(exc.status, exc.detail) from exc
    lines = [f"PR #{o.pr}: {o.outcome}" + (f" - {o.detail}" if o.detail else "") for o in result.outcomes]
    return "; ".join(lines) or f"#{n} has no finished PR to merge."


ACTIONS: dict[str, Action] = {
    "resume": _resume,
    "send_back": _send_back,
    "retry_env": _retry_env,
    "rerun_ci": _rerun_ci,
    "retry_merge": _retry_merge,
}


def _decision(ctx: RepoContext, row: ManagerProblemRow) -> dict[str, Any]:
    event = store.get_event(ctx.engine, row.last_decision_id)
    return store.data_of(event) if event is not None else {}


def option_of(ctx: RepoContext, key: str, index: int) -> tuple[ManagerProblemRow, dict[str, Any]]:
    """The problem and the chosen option, or an `ApplyError`: 404 unknown problem, 409 nothing to choose from."""
    row = store.get_problem(ctx.engine, key)
    if row is None:
        raise ApplyError(404, "Unknown problem")
    if row.state != "waiting_owner":
        raise ApplyError(409, "This problem no longer waits for a choice")
    options = _decision(ctx, row).get("options") or []
    if not isinstance(options, list) or not 0 <= index < len(options):
        raise ApplyError(409, "There is no such option")
    return row, options[index]


async def apply_option(ctx: RepoContext, key: str, index: int) -> str:
    """Run the option through its action; on success log the owner's choice and mark the problem `handling` (the
    next sweeps resolve it when its cause is gone). Returns a message for the owner."""
    row, option = option_of(ctx, key, index)
    action = ACTIONS.get(str(option.get("action")))
    if action is None:
        raise ApplyError(409, f"Unknown action {option.get('action')!r}")
    params = option.get("params")
    label = str(option.get("label") or option.get("action"))
    try:
        message = await action(ctx, row, params if isinstance(params, dict) else {}, label)
    except ApplyError:
        raise
    except NotWaiting as exc:  # before LookupError: it is one
        raise ApplyError(409, "The run no longer waits for an answer") from exc
    except LookupError as exc:
        raise ApplyError(404, str(exc) or "Not found") from exc
    except (MoveRefused, WorkflowInactive, ValueError) as exc:
        raise ApplyError(409, str(exc)) from exc
    except GitHubError as exc:
        raise ApplyError(502, f"GitHub: {exc}") from exc
    now = _runtime(ctx).manager_clock()
    store.add_event(
        ctx.engine, "owner_choice", f"Owner chose: {label}", at=now, problem_key=row.key, ticket=row.ticket,
        link=row.link, data={
            "option": index, "action": option.get("action"), "label": label, "result": message, "kind": row.kind,
            "decision": row.last_decision_id,
        },
    )
    store.set_state(ctx.engine, row.key, "handling")
    ctx.bus.attention()
    return message


def dismiss(ctx: RepoContext, key: str) -> str:
    """The owner does not want the manager's suggestion: the problem is `ignored` for this cause (a new cause has a
    new key). The plain item, if the cause has one, stays in the list."""
    row = store.get_problem(ctx.engine, key)
    if row is None:
        raise ApplyError(404, "Unknown problem")
    if row.state != "waiting_owner":
        raise ApplyError(409, "This problem no longer waits for a choice")
    now = _runtime(ctx).manager_clock()
    store.add_event(
        ctx.engine, "owner_choice", "Dismissed", at=now, problem_key=row.key, ticket=row.ticket, link=row.link,
        data={"dismissed": True, "kind": row.kind, "decision": row.last_decision_id},
    )
    store.set_state(ctx.engine, row.key, "ignored")
    ctx.bus.attention()
    return "Dismissed"
