"""The manager's action catalog (docs/manager.md, "Actions, levels and safety").

Each action has a name, a parameter schema, a description for the prompt, an `undo` when one is possible, and a `run`
that only calls code the app already has (the engine, the merge manager, the GitHub port): no action has logic of its
own. `run` returns an `Outcome`; its `undo` data is what the matching `undo` needs, stored in the `action` event."""

from __future__ import annotations

import asyncio
import json
import logging
from contextvars import ContextVar
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlmodel import Session, col, select

from ... import merge_manager as mm
from ... import merge_tests_default
from ... import triage as triage_mod
from ...db import IssueRow, ManagerProblemRow
from ...home import load_global_settings, save_global_settings
from ...schemas import ACTION_NAMES, AnswerReviewRequest, CloseFailedRequest, Effort, ModelFamily, MoveIssueRequest, RepoSettings
from ...settings import load_repo_settings, save_repo_settings
from ..engine import MoveRefused, NotWaiting, WorkflowInactive
from ..states import ACTIVE as ACTIVE_STATUSES
from ..states import FAILED_OR_CANCELLED, RUN_STATUSES
from ..ports import GitError, GitHubError
from ..runindex import append_event
from .. import origin
from . import store

if TYPE_CHECKING:
    from ...hub import RepoContext

log = logging.getLogger("mifal.manager")

MAX_NOTE = 4000
#: the settings `change_setting` may touch; anything else is refused
SETTING_ALLOWLIST = ("max_concurrent", "max_concurrent_checks", "local_tests", "merge_tests", "tests_in")


#: True while the manager applies its own recommendation (`auto.maybe_auto`); an owner's click leaves it False. An answer
#: given while it is True is recorded with the source `manager`.
AUTOMATIC: ContextVar[bool] = ContextVar("manager_automatic", default=False)


def _source() -> dict[str, Any]:
    """The `source` an answer carries: only the manager's own answers say so; a click is the engine's default (`ui`)."""
    return {"source": "manager"} if AUTOMATIC.get() else {}


class ApplyError(Exception):
    """The click cannot be done as things are now. `status` is the HTTP status the API answers with."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass
class Outcome:
    """What an action did: a message for the owner, and the data its undo needs (None = it cannot be undone)."""

    message: str
    undo: dict[str, Any] | None = None
    #: more data for the `owner_choice` event (not for Undo)
    data: dict[str, Any] | None = None


class _Params(BaseModel):
    model_config = ConfigDict(extra="ignore")


class NoParams(_Params):
    pass


class NoteParams(_Params):
    note: str = ""


class SendBackParams(NoteParams):
    model: ModelFamily | None = None  # #1066: only when the Coder lacked the skill; the person decides
    effort: Effort | None = None


class QuarantineParams(_Params):
    test_id: str = Field(min_length=1, max_length=300)


class BeforeParams(_Params):
    before: int | None = None


class ReasonParams(_Params):
    reason: str = Field("", max_length=500)


class TicketParams(_Params):
    title: str = Field(min_length=1, max_length=200)
    body: str = Field("", max_length=20000)


class SettingParams(_Params):
    key: str
    value: Any = None


class WaitParams(_Params):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    minutes: int = Field(15, ge=1, le=180)
    #: what the run waits for ("the baseline of main", "a check slot")
    waiting_for: str = Field("", alias="for", max_length=200)


class NoteSiblingParams(_Params):
    #: the umbrella and the stored note (`inspector/notes.json` of its run): the inspector writes the note, the action sends it
    umbrella: int
    note_id: str = Field(min_length=1, max_length=40)


class PauseRunParams(_Params):
    """The inspector's pause: the sibling `ticket` is held, with the reason and the evidence the owner read."""

    umbrella: int
    ticket: int
    reason: str = Field(min_length=1, max_length=1200)
    evidence: list[str] = Field(default_factory=list, max_length=20)


class ReplanParams(_Params):
    """The inspector's re-plan: the sibling `ticket` goes back to its Planner, which reads `note`."""

    umbrella: int
    ticket: int
    note: str = Field(default="", max_length=MAX_NOTE)
    reason: str = Field(min_length=1, max_length=1200)
    cause: str = Field(default="", max_length=200)
    source: int | None = None
    evidence: list[str] = Field(default_factory=list, max_length=20)


class RunAsOneParams(_Params):
    """The inspector's "run as one": the umbrella's sub-tickets merge into `mifal/umbrella-N` and one PR goes to main."""

    umbrella: int
    reason: str = Field(min_length=1, max_length=1200)
    evidence: list[str] = Field(default_factory=list, max_length=20)


class TextParams(_Params):
    text: str = Field(min_length=1, max_length=8000)


class DemoteParams(_Params):
    action: str = Field(min_length=1, max_length=60)
    for_kind: str = Field("", max_length=60)


class ReviewModelParams(_Params):
    review_model: str = Field(min_length=1, max_length=120)


class TeachParams(_Params):
    for_kind: str = Field(min_length=1, max_length=60)
    text: str = Field(min_length=1, max_length=20000)


Run = Callable[["RepoContext", ManagerProblemRow, Any, str], Awaitable[Outcome]]
Undo = Callable[["RepoContext", dict[str, Any]], Awaitable[str]]


@dataclass(frozen=True)
class ManagerAction:
    name: str
    params: type[BaseModel]
    description: str
    run: Run
    undo: Undo | None = None
    #: the event's reason when the action has no undo
    no_undo: str = "it does not change anything that can be put back"
    #: the states of the ticket's latest run the action accepts (None = any, with or without a run). A ticket with no run
    #: has no state: only an action that accepts any state applies to it.
    applies_to: tuple[str, ...] | None = None

    def available(self, state: str | None) -> bool:
        """Applying the action would not be refused for a ticket whose latest run is in `state` (None = no run)."""
        return self.applies_to is None or state in self.applies_to


def _runtime(ctx: RepoContext) -> Any:
    if ctx.runtime is None:
        raise ApplyError(503, "The runtime is disabled")
    return ctx.runtime


def _ticket(row: ManagerProblemRow) -> int:
    if row.ticket is None:
        raise ApplyError(409, "This problem has no ticket")
    return row.ticket


def _github(ctx: RepoContext) -> Any:
    github = _runtime(ctx).ports.github
    if github is None:
        raise ApplyError(409, "Not connected to GitHub")
    return github


def _issue(ctx: RepoContext, n: int) -> IssueRow | None:
    with Session(ctx.engine) as s:
        return s.get(IssueRow, n)


# ---- run ------------------------------------------------------------------------------------------


def _new_run(n: int, run: Any) -> dict[str, Any]:
    return {"kind": "cancel_run", "ticket": n, "seq": run.seq}


async def _undo_new_run(ctx: RepoContext, data: dict[str, Any]) -> str:
    """Cancel the run the action started, while it has not started."""
    rt = _runtime(ctx)
    n, seq = int(data["ticket"]), int(data["seq"])
    try:
        record = rt.index.load(str(n), seq)
    except (OSError, ValueError) as exc:
        raise ApplyError(409, f"Run {seq} of #{n} is gone") from exc
    if record.status != "queued" or record.started_at:
        raise ApplyError(409, f"Run {seq} of #{n} is {record.status}: it has started and cannot be undone")
    await rt._cancel_record(record, n)  # noqa: SLF001 - the engine's own cancel of a queued run
    return f"Cancelled run {seq} of #{n}."


async def _resume(ctx: RepoContext, row: ManagerProblemRow, p: NoParams, label: str) -> Outcome:
    n = _ticket(row)
    run = await _runtime(ctx).retry_issue(n, "resume")
    return Outcome(f"Resumed #{n}: run {run.seq} is {run.status}.", _new_run(n, run))


async def _retry_scratch(ctx: RepoContext, row: ManagerProblemRow, p: NoParams, label: str) -> Outcome:
    n = _ticket(row)
    run = await _runtime(ctx).retry_issue(n, "scratch", ask_replace=False)
    return Outcome(f"Started #{n} again from scratch: run {run.seq} is {run.status}.", _new_run(n, run))


async def _send_back(ctx: RepoContext, row: ManagerProblemRow, p: SendBackParams, label: str) -> Outcome:
    n = _ticket(row)
    note = p.note.strip()[:MAX_NOTE] or label
    run = await _runtime(ctx).send_back(n, note, model=p.model, effort=p.effort)
    return Outcome(f"Sent #{n} back to the Coder: run {run.seq} is {run.status}.", _new_run(n, run))


async def _answer_environment_retry(ctx: RepoContext, row: ManagerProblemRow, p: NoParams, label: str) -> Outcome:
    n = _ticket(row)
    await _runtime(ctx).answer_review(n, AnswerReviewRequest(), **_source())
    return Outcome(f"Retrying #{n}: the run continues.")


# ---- CI and merge ---------------------------------------------------------------------------------


async def _rerun_failed_jobs(ctx: RepoContext, row: ManagerProblemRow, p: NoParams, label: str) -> Outcome:
    from ... import merge_ci

    n = _ticket(row)
    rt = _runtime(ctx)
    github = _github(ctx)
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
    return Outcome(f"Re-running the failed CI jobs of #{n} (run {run_id}).")


async def _merge_manager(ctx: RepoContext, row: ManagerProblemRow) -> str:
    """The merge manager for one PR: it merges a PR that is ready and rebases one that is behind its base."""
    from ...api.deps import ApiError
    from ...api.workflow_routes import run_merge_manager

    n = _ticket(row)
    rt = _runtime(ctx)
    issue = _issue(ctx, n)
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


async def _retry_merge(ctx: RepoContext, row: ManagerProblemRow, p: NoParams, label: str) -> Outcome:
    return Outcome(await _merge_manager(ctx, row))


async def _mark_reviewed(ctx: RepoContext, row: ManagerProblemRow, p: NoParams, label: str) -> Outcome:
    """The owner's click on a PR held for review (never run by the manager itself: `levels.OWNER_ONLY`)."""
    n = _ticket(row)
    rt = _runtime(ctx)
    issue = _issue(ctx, n)
    record = rt.index.latest_for_issue(n)
    workflow = (issue.workflow_id if issue is not None else None) or (record.workflow_id if record else None)
    if workflow is None:
        raise ApplyError(409, f"#{n} is not on a board")
    if not mm.enabled(ctx.project):
        raise ApplyError(409, mm.OFF_MESSAGE)
    try:
        await asyncio.to_thread(mm.mark_reviewed, ctx.engine, rt.ports.github, n, workflow, True)
    except (mm.NothingToReview, mm.MergeUnavailable) as exc:
        raise ApplyError(409, str(exc)) from exc
    ctx.bus.board()
    return Outcome(f"Marked #{n} as reviewed; the merge manager merges it.", {"kind": "unmark", "ticket": n, "workflow": workflow})


async def _undo_mark_reviewed(ctx: RepoContext, data: dict[str, Any]) -> str:
    n = int(data["ticket"])
    await asyncio.to_thread(mm.mark_reviewed, ctx.engine, None, n, str(data.get("workflow") or ""), False)
    ctx.bus.board()
    return f"Took the review mark off #{n}."


async def _rebase(ctx: RepoContext, row: ManagerProblemRow, p: NoParams, label: str) -> Outcome:
    # there is no standalone "rebase this PR": the merge stage rebases a PR that is behind, so the merge manager is it
    return Outcome(await _merge_manager(ctx, row))


async def _rebase_onto_base(ctx: RepoContext, row: ManagerProblemRow, p: NoParams, label: str) -> Outcome:
    n = _ticket(row)
    rt = _runtime(ctx)
    record = rt.index.latest_for_issue(n)
    if record is None:
        raise ApplyError(409, f"#{n} has no run")
    try:
        done = await rt.stack.rebase_onto_base(record)
    except GitError as exc:
        raise ApplyError(502, f"git: {exc}") from exc
    except ValueError as exc:
        raise ApplyError(409, str(exc)) from exc
    if done.conflicts:
        raise ApplyError(409, f"Rebasing #{n} onto the base conflicts in {', '.join(done.conflicts[:10])}; nothing was pushed")
    if done.failure:
        raise ApplyError(409, f"The tests failed after rebasing #{n} onto the base; nothing was pushed\n{done.failure[:500]}")
    run = await rt.retry_issue(n, "resume")
    return Outcome(
        f"Rebased #{n} onto {done.base}: dropped {done.dropped} carried commit(s), kept the old head at {done.kept_ref}; "
        f"resumed as run {run.seq} ({run.status}).")


async def _quarantine_test(ctx: RepoContext, row: ManagerProblemRow, p: QuarantineParams, label: str) -> Outcome:
    from ... import flaky, merge_ci

    rt = _runtime(ctx)
    pr = await merge_ci.open_quarantine_pr(rt, rt.ports.git, _github(ctx), p.test_id)
    if pr is None:
        raise ApplyError(409, f"Could not open the quarantine PR of {p.test_id}")
    await asyncio.to_thread(flaky.quarantine, ctx.engine, p.test_id)
    return Outcome(f"Opened PR #{pr} that quarantines {p.test_id}.")


# ---- board ----------------------------------------------------------------------------------------


async def _wait(ctx: RepoContext, row: ManagerProblemRow, p: WaitParams, label: str) -> Outcome:
    """Nothing is done. The manager leaves the problem alone for `minutes` (`agent._settled` reads it from the event)."""
    at = _runtime(ctx).manager_clock() + timedelta(minutes=p.minutes)
    what = f" for {p.waiting_for}" if p.waiting_for else ""
    return Outcome(f"Waiting{what}; the manager looks again at {at.strftime('%H:%M UTC')} (in {p.minutes} min).")


async def _stop_processes(ctx: RepoContext, row: ManagerProblemRow, p: NoParams, label: str) -> Outcome:
    """Stop the marked processes of the problem's step (#487): the ones the watcher flagged and any other the step left."""
    from .. import leftovers

    rt = _runtime(ctx)
    detail = store.data_of(row)
    ticket, seq, step = detail.get("ticket"), detail.get("seq"), detail.get("step")
    if not isinstance(ticket, str) or not isinstance(seq, int) or not isinstance(step, str):
        raise ApplyError(409, "This problem does not name a run step")
    stopped = await asyncio.to_thread(leftovers.reap, f"{ticket}/{seq}", step, rt.project.root)
    if not stopped:
        return Outcome("Nothing to stop: the processes are gone already.")
    text = leftovers.describe(stopped)
    try:
        append_event(rt.paths, ticket, seq, "warning", text, step=step, pids=[p.pid for p in stopped])
    except Exception:  # noqa: BLE001 - the stop is done; a missing run event must not fail it
        log.exception("could not log the stopped processes of %s/%s", ticket, seq)
    return Outcome(text + ".")


async def _cancel_run(ctx: RepoContext, row: ManagerProblemRow, p: NoParams, label: str) -> Outcome:
    n = _ticket(row)
    run = await _runtime(ctx).cancel_issue(n)
    return Outcome(f"Cancelled run {run.seq} of #{n}.")


def _next_in_ready(ctx: RepoContext, n: int) -> int | None:
    """The card that follows `n` in the Ready column (the order `Runtime._place_in_ready` keeps)."""
    far = float("inf")
    with Session(ctx.engine) as s:
        rows = list(s.exec(select(IssueRow).where(col(IssueRow.ready_since).is_not(None))).all())
    rows.sort(key=lambda r: (
        r.low_priority, r.queue_pos if r.queue_pos is not None else far,
        r.ready_since.timestamp() if r.ready_since else far, r.number,
    ))
    order = [r.number for r in rows]
    return order[order.index(n) + 1] if n in order and order.index(n) + 1 < len(order) else None


async def _move_ready(ctx: RepoContext, n: int, workflow: str, before: int | None) -> None:
    await _runtime(ctx).move_issue(n, MoveIssueRequest(to="ready", workflow=workflow, before=before))


def _reposition(ctx: RepoContext, n: int, before: int | None) -> None:
    """Put a card that is already in Ready before `before` (None = the end). Only the order changes: no run starts."""
    far = float("inf")
    with Session(ctx.engine) as s:
        row = s.get(IssueRow, n)
        if row is None or row.ready_since is None:
            raise ApplyError(409, f"#{n} is no longer in Ready")
        others = [r for r in s.exec(select(IssueRow).where(col(IssueRow.ready_since).is_not(None))).all() if r.number != n]
        others.sort(key=lambda r: (
            r.low_priority, r.queue_pos if r.queue_pos is not None else far,
            r.ready_since.timestamp() if r.ready_since else far, r.number,
        ))
        for i, r in enumerate(others, start=1):
            r.queue_pos = float(i)
            s.add(r)
        target = next((r.queue_pos for r in others if r.number == before), None)
        row.queue_pos = target - 0.5 if target is not None else float(len(others) + 1)
        s.add(row)
        s.commit()
    ctx.bus.board()


async def _park(ctx: RepoContext, row: ManagerProblemRow, p: NoParams, label: str) -> Outcome:
    n = _ticket(row)
    issue = _issue(ctx, n)
    latest = _runtime(ctx).index.latest_for_issue(n)
    workflow = (issue.workflow_id if issue is not None else None) or (latest.workflow_id if latest else None)
    if not workflow:  # without a workflow, "backlog" would send the ticket to Triage
        raise ApplyError(409, f"#{n} is not on a board, so there is no Backlog to park it in. Moving it would send it to Triage.")
    follower = _next_in_ready(ctx, n)
    had_run = latest is not None and latest.status in ACTIVE_STATUSES
    await _runtime(ctx).move_issue(n, MoveIssueRequest(to="backlog", workflow=workflow))
    undo = {"kind": "ready", "ticket": n, "workflow": workflow, "before": follower, "had_run": had_run} if had_run else None
    cancelled = " Its active run was cancelled." if had_run else ""
    return Outcome(f"Moved #{n} to {workflow}'s Backlog.{cancelled}", undo)


async def _undo_park(ctx: RepoContext, data: dict[str, Any]) -> str:
    n = int(data["ticket"])
    if not data.get("had_run"):  # moving it to Ready would start a run it did not have: that is not a restore
        raise ApplyError(409, f"#{n} had no run in progress when it was parked, so moving it back would start a new one. Move it by hand.")
    await _move_ready(ctx, n, str(data["workflow"]), data.get("before"))
    return f"Moved #{n} back to Ready. Its run is queued again."


async def _reorder_ready(ctx: RepoContext, row: ManagerProblemRow, p: BeforeParams, label: str) -> Outcome:
    n = _ticket(row)
    issue = _issue(ctx, n)
    if issue is None or not issue.workflow_id:
        raise ApplyError(409, f"#{n} is not on a board")
    follower = _next_in_ready(ctx, n)
    await _move_ready(ctx, n, issue.workflow_id, p.before)
    where = f"before #{p.before}" if p.before is not None else "to the end"
    undo = {"kind": "position", "ticket": n, "before": follower}
    return Outcome(f"Moved #{n} {where} in Ready.", undo)


async def _undo_reorder_ready(ctx: RepoContext, data: dict[str, Any]) -> str:
    n = int(data["ticket"])
    _reposition(ctx, n, data.get("before"))
    return f"Put #{n} back in its place in Ready."


async def _line_move(ctx: RepoContext, n: int, before: int | None) -> None:
    try:
        await asyncio.to_thread(mm.line_move, ctx.engine, _runtime(ctx), n, before)
    except mm.LineMoveRefused as exc:
        raise ApplyError(409, str(exc)) from exc
    ctx.bus.board()


async def _reorder_merge_line(ctx: RepoContext, row: ManagerProblemRow, p: BeforeParams, label: str) -> Outcome:
    n = _ticket(row)
    view = mm.line_view(ctx.engine, _runtime(ctx))
    base = (view.get(n) or {}).get("base")
    follower = next((k for k, v in view.items() if v["after"] == n and v["base"] == base), None)
    await _line_move(ctx, n, p.before)
    where = f"before #{p.before}" if p.before is not None else "to the end"
    return Outcome(f"Moved #{n} {where} in the merge line.", {"kind": "line", "ticket": n, "before": follower})


async def _undo_line(ctx: RepoContext, data: dict[str, Any]) -> str:
    n = int(data["ticket"])
    await _line_move(ctx, n, data.get("before"))
    return f"Put #{n} back in its place in the merge line."


async def _close_issue(ctx: RepoContext, row: ManagerProblemRow, p: ReasonParams, label: str) -> Outcome:
    n = _ticket(row)
    rt = _runtime(ctx)
    latest = rt.index.latest_for_issue(n)
    cancelled = latest is not None and latest.status in ACTIVE_STATUSES
    if cancelled:  # "Close" on a run that is still going means: stop it, then close
        await rt.cancel_issue(n)
    await rt.close_failed(n, CloseFailedRequest(reason=p.reason or label))
    what = f"Cancelled the {latest.status} run and closed" if cancelled and latest is not None else "Closed"
    return Outcome(f"{what} #{n}.", {"kind": "reopen", "ticket": n})


async def _undo_close(ctx: RepoContext, data: dict[str, Any]) -> str:
    n = int(data["ticket"])
    await asyncio.to_thread(_github(ctx).reopen_issue, n)
    return f"Reopened #{n}. Its local run records were deleted when it closed, so it starts without them."


# ---- follow-up ------------------------------------------------------------------------------------


async def _open_ticket(ctx: RepoContext, row: ManagerProblemRow, p: TicketParams, label: str) -> Outcome:
    issue = await asyncio.to_thread(_github(ctx).create_issue, p.title, p.body, [])
    triage_mod.mark_mifal_created(ctx.engine, issue.number)
    _link_relearning(ctx, row, issue.number)
    return Outcome(f"Opened #{issue.number}: {p.title}", {"kind": "close_new", "ticket": issue.number})


async def _open_cause_ticket(ctx: RepoContext, row: ManagerProblemRow, p: TicketParams, label: str) -> Outcome:
    """The cause card's own ticket (docs/manager.md, "Causes, tickets and the watch"): one cause is one ticket."""
    from . import causes

    if not causes.is_cause_row(row):
        raise ApplyError(409, "Only a cause card opens a ticket for its cause")
    cause = causes.get(ctx.engine, row.key)
    if cause is not None and cause.get("ticket_no"):
        raise ApplyError(409, f"#{cause['ticket_no']} is open for this cause already: a second case is added to it")
    issue = await asyncio.to_thread(_github(ctx).create_issue, p.title, p.body, [])
    triage_mod.mark_mifal_created(ctx.engine, issue.number)
    causes.set_ticket(ctx.engine, row.key, issue.number)
    return Outcome(f"Opened #{issue.number}: {p.title}", {"kind": "close_new", "ticket": issue.number, "cause": row.key})


async def _undo_open_cause_ticket(ctx: RepoContext, data: dict[str, Any]) -> str:
    from . import causes

    message = await _undo_open_ticket(ctx, data)
    if data.get("cause"):
        causes.set_ticket(ctx.engine, str(data["cause"]), None)
    return message


def _link_relearning(ctx: RepoContext, row: ManagerProblemRow, ticket: int) -> None:
    """An "Agents keep re-learning" ticket is linked to its note, so its merge settles the note (#1218). Best effort."""
    try:
        from ... import challenger_followthrough
        from ..brain_recurring import KIND

        detail = json.loads(row.detail_json or "{}")
        if detail.get("track_record") == KIND and detail.get("ref"):
            challenger_followthrough.link(
                ctx.engine, datetime.now(timezone.utc), ticket=ticket, note_id=str(detail["ref"]), source="relearn",
                home=ctx.project.home,
            )
    except Exception as exc:  # noqa: BLE001 - the ticket is open; the link is a bonus
        log.warning("could not link #%s to its note: %s", ticket, exc)


async def _undo_open_ticket(ctx: RepoContext, data: dict[str, Any]) -> str:
    n = int(data["ticket"])
    await asyncio.to_thread(_github(ctx).close_issue, n, "Opened by the board manager by mistake.", "not_planned")
    return f"Closed #{n}."


# ---- the track record's offers (docs/manager.md, "Learning") --------------------------------------

#: the actions only the track record's items offer: the board manager's agent is never offered them
#: the actions only the owner's click runs: the board manager's agent is never offered them (a held PR's canned decision
#: lists `mark_reviewed` itself) and `auto` never applies them
OWNER_CLICK = ("mark_reviewed", "open_cause_ticket")
TRACK_ONLY = ("demote", "teach_repo", "report_mifal", "keep_review_model", "review_back_to_sonnet", "ask_again_later")
#: where "Report to mifal" goes
MIFAL_REPO = "barakbl/mifal"


def _set_level(ctx: RepoContext, action: str, level: str) -> None:
    settings = load_repo_settings(ctx.project)
    manager = settings.manager.model_copy(update={"levels": {**settings.manager.levels, action: level}})
    save_repo_settings(ctx.project, settings.model_copy(update={"manager": manager}))


async def _demote(ctx: RepoContext, row: ManagerProblemRow, p: DemoteParams, label: str) -> Outcome:
    from ...settings import load_manager
    from . import levels

    if p.action not in ACTIONS:
        raise ApplyError(409, f"Unknown action {p.action!r}")
    if levels.level_of(load_manager(ctx.project), p.action) != "auto":
        raise ApplyError(409, f"{p.action} is not automatic any more")
    await asyncio.to_thread(_set_level, ctx, p.action, "suggest")
    what = f" for {p.for_kind} problems" if p.for_kind else ""
    return Outcome(
        f"{p.action} is a suggestion from now on{what}: the level is suggest in this repo, for every kind of problem.",
        {"kind": "level", "action": p.action, "previous": "auto"},
    )


async def _undo_demote(ctx: RepoContext, data: dict[str, Any]) -> str:
    action = str(data["action"])
    await asyncio.to_thread(_set_level, ctx, action, str(data.get("previous") or "auto"))
    return f"{action} is automatic again."


# ---- the model check (docs/manager.md, "Track record") ---------------------------------------------


async def _keep_review_model(ctx: RepoContext, row: ManagerProblemRow, p: ReviewModelParams, label: str) -> Outcome:
    return Outcome(f"{p.review_model} stays the model for questions and reviews. It is not asked again for this model.")


async def _ask_again_later(ctx: RepoContext, row: ManagerProblemRow, p: ReviewModelParams, label: str) -> Outcome:
    return Outcome(
        "The check comes back after 20 more items.", data={"model_check_model": p.review_model, "model_check_ask_again": True},
    )


def _set_review(ctx: RepoContext, model: str | None, effort: str | None) -> None:
    settings = load_repo_settings(ctx.project)
    manager = settings.manager.model_copy(update={"review_model": model, "review_effort": effort})
    save_repo_settings(ctx.project, settings.model_copy(update={"manager": manager}))


async def _review_back_to_sonnet(ctx: RepoContext, row: ManagerProblemRow, p: ReviewModelParams, label: str) -> Outcome:
    from ...settings import load_manager

    current = load_manager(ctx.project)
    if current.review_model != p.review_model:
        raise ApplyError(409, f"The review model of this repo is {current.review_model} now, not {p.review_model}")
    own = load_repo_settings(ctx.project).manager
    undo = {"kind": "review_model", "model": own.review_model, "effort": own.review_effort}
    await asyncio.to_thread(_set_review, ctx, current.model, current.effort)
    return Outcome(
        f"Questions and reviews are decided by {current.model} ({current.effort}) in this repo from now on.", undo,
    )


async def _undo_review_model(ctx: RepoContext, data: dict[str, Any]) -> str:
    await asyncio.to_thread(_set_review, ctx, data.get("model"), data.get("effort"))
    return "The review model of this repo is back as it was."


async def _teach_repo(ctx: RepoContext, row: ManagerProblemRow, p: TeachParams, label: str) -> Outcome:
    from . import learn

    if not await asyncio.to_thread(learn.write_lesson, ctx, p.for_kind, p.text):
        raise ApplyError(409, "The brain could not be written (no vault or no repo name)")
    return Outcome(f"Written to the brain: the librarian folds it into \"How the owner handles {p.for_kind}\".")


async def _report_mifal(ctx: RepoContext, row: ManagerProblemRow, p: TicketParams, label: str) -> Outcome:
    from ..redact import default_redactor

    from ...settings import load_manager
    from . import causes

    if not load_manager(ctx.project).report_misses:
        raise ApplyError(409, "Reporting to mifal is turned off (manager.report_misses)")
    create = getattr(_github(ctx), "create_issue_on", None)
    if create is None:
        raise ApplyError(409, "This GitHub connection cannot open an issue on another repository")
    cause = causes.get(ctx.engine, row.key) if causes.is_cause_row(row) else None
    if cause is not None and cause.get("reported"):
        raise ApplyError(409, "This cause was reported to mifal already")
    redactor = default_redactor()  # the text was redacted when it was built; the click sends it as shown, redacted again
    issue = await asyncio.to_thread(create, MIFAL_REPO, redactor.text(p.title), redactor.text(p.body))
    if cause is not None:
        causes.mark_reported(ctx.engine, row.key)
    return Outcome(f"Reported to {MIFAL_REPO}: {issue.url or '#' + str(issue.number)}")


def _setting_now(ctx: RepoContext, key: str) -> Any:
    if key == "max_concurrent_checks":
        return load_global_settings(ctx.project.home).max_concurrent_checks
    return getattr(load_repo_settings(ctx.project), key)


def _write_setting(ctx: RepoContext, key: str, value: Any) -> None:
    try:
        if key == "max_concurrent_checks":  # a machine-wide limit: it lives in the global settings
            current = load_global_settings(ctx.project.home)
            save_global_settings(ctx.project.home, type(current).model_validate({**current.model_dump(), key: value}))
        else:
            repo = load_repo_settings(ctx.project)
            save_repo_settings(ctx.project, RepoSettings.model_validate({**repo.model_dump(), key: value}))
    except ValidationError as exc:
        raise ApplyError(409, f"{value!r} is not a valid value for {key}") from exc


async def _change_setting(ctx: RepoContext, row: ManagerProblemRow, p: SettingParams, label: str) -> Outcome:
    if p.key not in SETTING_ALLOWLIST:
        raise ApplyError(409, f"The manager may not change {p.key!r}; it may change {', '.join(SETTING_ALLOWLIST)}")
    old = _setting_now(ctx, p.key)
    if p.key == "tests_in" and p.value == "ci" and old != "ci":
        refusal = await asyncio.to_thread(merge_tests_default.refuse_tests_in_ci, ctx.project)
        if refusal:
            raise ApplyError(409, refusal)
    await asyncio.to_thread(_write_setting, ctx, p.key, p.value)
    return Outcome(f"Changed {p.key}: {old} -> {p.value}.", {"kind": "setting", "key": p.key, "old": old})


async def _undo_setting(ctx: RepoContext, data: dict[str, Any]) -> str:
    key = str(data["key"])
    if key not in SETTING_ALLOWLIST:
        raise ApplyError(409, f"The manager may not change {key!r}")
    await asyncio.to_thread(_write_setting, ctx, key, data.get("old"))
    return f"Put {key} back to {data.get('old')}."


# ---- questions (used by #415) ---------------------------------------------------------------------


async def _draft_answer(ctx: RepoContext, row: ManagerProblemRow, p: TextParams, label: str) -> Outcome:
    store.add_event(
        ctx.engine, "draft", p.text, at=_runtime(ctx).manager_clock(), problem_key=row.key, ticket=row.ticket,
        link=row.link, data={"text": p.text},
    )
    return Outcome("Saved a draft answer.")


async def _answer(ctx: RepoContext, row: ManagerProblemRow, p: TextParams, label: str) -> Outcome:
    n = _ticket(row)
    if row.kind == "environment":  # an environment review reads a note: it goes to the Coder, who fixes the cause
        req = AnswerReviewRequest(note=p.text)
        done = f"Sent #{n} back to the Coder with a note: the run continues."
    else:
        if AUTOMATIC.get():  # a product question is the owner's: the manager never answers it, whatever the level
            raise ApplyError(409, "The manager does not answer product questions by itself")
        req = AnswerReviewRequest(answers=[p.text])
        done = f"Answered the question of #{n}."
    try:
        await _runtime(ctx).answer_review(n, req, **_source())
    except PermissionError as exc:  # text_changed and more_time are the owner's, in mifal
        raise ApplyError(403, str(exc)) from exc
    return Outcome(done)


# ---- the umbrella inspector (#828) ----------------------------------------------------------------


async def _note_sibling(ctx: RepoContext, row: ManagerProblemRow, p: NoteSiblingParams, label: str) -> Outcome:
    from .. import inspector

    rt = _runtime(ctx)
    umbrella = inspector.run_of(rt, p.umbrella)
    if umbrella is None:
        raise ApplyError(404, f"Umbrella #{p.umbrella} has no inspector run")
    notes = inspector.load_notes(rt.paths, umbrella)
    note = next((n for n in notes if n.id == p.note_id), None)
    if note is None or note.state == "hidden":
        raise ApplyError(409, "The note is gone or was hidden")
    done = await asyncio.to_thread(inspector.deliver, rt, umbrella, note)
    inspector.save_notes(rt.paths, umbrella, notes)
    return Outcome(
        f"Sent a note to #{done.sibling} ({done.delivered}): {done.cause}.",
        {"kind": "hide_note", "umbrella": p.umbrella, "note_id": done.id},
    )


async def _undo_note_sibling(ctx: RepoContext, data: dict[str, Any]) -> str:
    from .. import inspector

    rt = _runtime(ctx)
    umbrella = inspector.run_of(rt, int(data["umbrella"]))
    if umbrella is None:
        raise ApplyError(404, "The umbrella's inspector run is gone")
    return await asyncio.to_thread(inspector.hide, rt, umbrella, str(data["note_id"]))


#: the actions only the umbrella inspector uses: the board manager is never offered them
INSPECTOR_ONLY = ("note_sibling", "pause_run", "replan", "run_as_one")


async def _pause_run(ctx: RepoContext, row: ManagerProblemRow, p: PauseRunParams, label: str) -> Outcome:
    from ...schemas import StackHold
    from ..runindex import now_iso
    from ..states import is_active

    rt = _runtime(ctx)
    record = rt.index.latest_for_issue(p.ticket)
    if record is None:
        raise ApplyError(404, f"#{p.ticket} has no runs")
    if not is_active(record.status):
        raise ApplyError(409, f"The run of #{p.ticket} is {record.status}: there is nothing to pause")
    if record.stack_hold is not None:
        raise ApplyError(409, f"The run of #{p.ticket} is paused already")
    hold = StackHold(kind="inspector", reason=p.reason, since=now_iso(), umbrella=p.umbrella, suggestion=row.key)
    await rt.stack.hold_run(record, hold)
    return Outcome(f"Paused #{p.ticket}: {p.reason}", {"kind": "release_hold", "ticket": p.ticket})


async def _undo_pause_run(ctx: RepoContext, data: dict[str, Any]) -> str:
    n = int(data["ticket"])
    await _runtime(ctx).release_hold(n)
    return f"Lifted the pause of #{n}: its run goes on."


async def _run_as_one(ctx: RepoContext, row: ManagerProblemRow, p: RunAsOneParams, label: str) -> Outcome:
    from .. import integration

    rt = _runtime(ctx)
    if integration.mode_of(rt.engine, p.umbrella) == integration.INTEGRATED:
        raise ApplyError(409, f"#{p.umbrella} runs as one already")
    try:
        message = await integration.switch(rt, p.umbrella, p.reason)
    except (GitError, GitHubError) as exc:
        raise ApplyError(502, f"Could not create the umbrella branch: {exc}") from exc
    return Outcome(message, {"kind": "separate", "umbrella": p.umbrella})


async def _undo_run_as_one(ctx: RepoContext, data: dict[str, Any]) -> str:
    from .. import integration

    rt = _runtime(ctx)
    number = int(data["umbrella"])
    if not integration.revert_possible(rt, number):
        raise ApplyError(409, "A sub-ticket merged into the umbrella branch already: it cannot go back to separate runs")
    return integration.switch_back(rt, number)


def _replan_text(p: ReplanParams) -> str:
    lines = ["**The umbrella inspector asks for a new plan**", "", p.reason.strip()]
    if p.note.strip():
        lines += ["", f"**What to do:** {p.note.strip()}"]
    if p.evidence:
        lines += ["", "_Evidence: " + ", ".join(p.evidence) + "._"]
    return "\n".join(lines)


async def _replan(ctx: RepoContext, row: ManagerProblemRow, p: ReplanParams, label: str) -> Outcome:
    """Send the sibling back to its Planner, by where it is: mid-run (stop at the next step boundary, a new run reads the
    note), a succeeded run with an open PR (a feedback run), or already merged (a follow-up ticket)."""
    from ...schemas import InspectorEvidence, InspectorNote
    from .. import inspector
    from ..runindex import now_iso
    from ..states import is_active

    rt = _runtime(ctx)
    n = p.ticket
    latest = rt.index.latest_for_issue(n)
    if latest is None:
        raise ApplyError(404, f"#{n} has no runs")
    text = _replan_text(p)[:MAX_NOTE]
    if latest.pr is not None and latest.pr.state == "merged":
        title = f"Follow-up to #{n}: {p.cause or p.reason}"[:200]
        body = f"{text}\n\n_Opened by the umbrella inspector of #{p.umbrella}: #{n} is merged already._"
        issue = await asyncio.to_thread(_github(ctx).create_issue, title, body, [])
        triage_mod.mark_mifal_created(ctx.engine, issue.number)
        return Outcome(f"#{n} is merged: opened the follow-up #{issue.number}.", {"kind": "close_new", "ticket": issue.number})
    if latest.status == "succeeded":
        run = await rt.send_back(n, text)
        return Outcome(f"Sent #{n} back to its Coder with the note: run {run.seq} is {run.status}.", _new_run(n, run))
    if not is_active(latest.status):
        raise ApplyError(409, f"The run of #{n} is {latest.status}: nothing to send back")
    umbrella = inspector.run_of(rt, p.umbrella)
    if umbrella is None:
        raise ApplyError(404, f"Umbrella #{p.umbrella} has no inspector run")
    note = InspectorNote(
        id=f"re{row.key[-10:]}", at=now_iso(), sibling=n, source=p.source, cause=p.cause or "re-plan", text=text,
        why=p.reason, evidence=InspectorEvidence(files=list(p.evidence)), state="pending",
    )
    notes = [x for x in inspector.load_notes(rt.paths, umbrella) if x.id != note.id]
    done = await asyncio.to_thread(inspector.deliver, rt, umbrella, note)
    notes.append(done)
    inspector.save_notes(rt.paths, umbrella, notes)
    how = await rt.replan_run(n, p.umbrella)
    said = {
        "stopping": "its run stops at the next step boundary and a new run starts at the Planner",
        "restarted": "its parked run was ended and a new run starts at the Planner",
        "noted": "its first Planner reads the note",
    }[how]
    return Outcome(f"Sent #{n} back for a new plan: {said}.")


async def _undo_replan(ctx: RepoContext, data: dict[str, Any]) -> str:
    if data.get("kind") == "close_new":
        return await _undo_open_ticket(ctx, data)
    return await _undo_new_run(ctx, data)


def _a(
    name: str, params: type[BaseModel], description: str, run: Run, undo: Undo | None = None, no_undo: str = "",
    applies: tuple[str, ...] | None = None,
) -> ManagerAction:
    if undo is None and not no_undo:
        raise ValueError(f"{name} needs an undo or a reason for none")
    return ManagerAction(name, params, description, run, undo, no_undo, applies)


_SUCCEEDED = ("succeeded",)
_WAITING = ("waiting",)

_CATALOG = [
    _a("resume", NoParams, "continue the failed or interrupted run from where it stopped. Good for a flake, a timeout "
       "or a crashed step.", _resume, _undo_new_run, applies=FAILED_OR_CANCELLED),
    _a("retry_scratch", NoParams, "start the ticket again from scratch. Good when the run is a mess a resume would "
       "repeat.", _retry_scratch, _undo_new_run, applies=FAILED_OR_CANCELLED),
    _a("send_back", SendBackParams, 'send the finished run back to the Coder with a note (params: {"note": "...", "model": '
       '"sonnet"|"opus" (optional), "effort": "low"|"medium"|"high"|"xhigh"|"max" (optional)}). Write a note that says what '
       "to change and why. Good when the PR is wrong or CI shows a real failure. Give a model and effort only when the "
       "Coder lacked the skill (the same finding came back after two rounds): a stronger model costs more for missing "
       "input or an ask that cannot be done in one run. Leave them out otherwise.",
       _send_back, _undo_new_run, applies=_SUCCEEDED),
    _a("answer_environment_retry", NoParams, 'answer an environment problem with "Retry" after the cause is gone. Only '
       "for an environment problem that waits at the Environment step.", _answer_environment_retry,
       no_undo="the run it continued cannot be taken back", applies=_WAITING),
    _a("rerun_failed_jobs", NoParams, "run the failed CI jobs again. Good when the failure looks like a flake or an "
       "infrastructure error. Only for red CI on an open PR.", _rerun_failed_jobs,
       no_undo="a CI run that started cannot be stopped from here"),
    _a("retry_merge", NoParams, "run the merge again. Good when the merge failed for a reason that has passed (the base "
       "moved, a check turned green).", _retry_merge, no_undo="a merge cannot be taken back"),
    _a("mark_reviewed", NoParams, "mark the PR as reviewed so the merge manager merges it. Never offered to the board "
       "manager: only the owner's click does it.", _mark_reviewed, _undo_mark_reviewed),
    _a("rebase", NoParams, "rebase the PR on its base branch (the merge manager does it for a PR that is behind).",
       _rebase, no_undo="a rebase has been pushed"),
    _a("rebase_onto_base", NoParams, "drop the LEADING commits of this branch that are named for another ticket (a blocker that "
       "already merged: oldest first, up to the first commit of the ticket's own) and move the run's own commits onto the "
       "base branch, push with a lease, then resume. A carried commit that comes AFTER an own commit stays, and so does "
       "any duplicate or conflict it causes. Precondition: at least one leading carried commit. Good for a stale stack: CI "
       "never starts on a PR that conflicts with its base. Refused with the file list when the rebase conflicts.", _rebase_onto_base,
       no_undo="the rebase has been pushed; the old head is kept at refs/mifal/replaced/", applies=RUN_STATUSES),
    _a("quarantine_test", QuarantineParams, 'open the PR that quarantines a flaky test (params: {"test_id": "..."}). Only for '
       "a test that failed and passed on a rerun of the same commit.", _quarantine_test,
       no_undo="it opens a pull request; close that PR by hand"),
    _a("cancel_run", NoParams, "cancel the ticket's active, queued or waiting run.", _cancel_run,
       no_undo="a cancelled run cannot be revived (retry it instead)", applies=ACTIVE_STATUSES),
    _a("wait", WaitParams, 'say that nothing is wrong: the step waits for something that is progressing, such as the baseline '
       'of the base branch or a check slot (params: {"minutes": <re-check after, 1-180>, "for": "what it waits for"}). '
       "Prefer it to cancel or retry when the facts show a progressing wait or a loaded machine.", _wait,
       no_undo="it changes nothing"),
    _a("stop_processes", NoParams, "stop the processes the step left running on its own (re-parented, burning CPU). Only for "
       "a runaway_process problem; the agent's own tool call is not touched.", _stop_processes,
       no_undo="a stopped process cannot be started again"),
    _a("park", NoParams, "move the ticket to its workflow's Backlog. This CANCELS the active run: finished work and approvals are thrown away, and Undo or moving it back to Ready queues a new run from the Planner. Not for a run that only waits (CI, another ticket): offer `wait`, or let the step end and pick the run up again later. The option's why must say the run is cancelled.", _park, _undo_park),
    _a("reorder_ready", BeforeParams, 'move the ticket in the Ready column (params: {"before": <ticket number, or null '
       "for the end>}).", _reorder_ready, _undo_reorder_ready),
    _a("reorder_merge_line", BeforeParams, 'move the PR in the merge line (params: {"before": <ticket number, or null '
       "for the end>}).", _reorder_merge_line, _undo_line),
    _a("close_issue", ReasonParams, 'close the GitHub issue and delete its local run records; a queued, running or waiting '
       'run is cancelled first (params: {"reason": "..."}). Say so in the option\'s why.', _close_issue, _undo_close, applies=FAILED_OR_CANCELLED + ACTIVE_STATUSES),
    _a("open_ticket", TicketParams, 'open a follow-up GitHub issue (params: {"title": "...", "body": "..."}).',
       _open_ticket, _undo_open_ticket),
    _a("change_setting", SettingParams, 'change a setting (params: {"key": "...", "value": ...}); only '
       + ", ".join(SETTING_ALLOWLIST) + ".", _change_setting, _undo_setting),
    _a("draft_answer", TextParams, 'save a draft answer to a question for the owner to read (params: {"text": "..."}).',
       _draft_answer, no_undo="it only saves a draft"),
    _a("answer", TextParams, 'answer the ticket\'s question (params: {"text": "..."}).', _answer,
       no_undo="the run it continued cannot be taken back", applies=_WAITING),
    _a("note_sibling", NoteSiblingParams, "the umbrella inspector's own action: send a stored note to a sibling ticket "
       "(a comment, the next prompt of its run, its Planner brief). Never offered to the board manager.", _note_sibling,
       _undo_note_sibling),
    _a("pause_run", PauseRunParams, "the umbrella inspector's own action: hold a sibling's run because it would build on "
       "something that is no longer true. Never offered to the board manager.", _pause_run, _undo_pause_run,
       applies=ACTIVE_STATUSES),
    _a("replan", ReplanParams, "the umbrella inspector's own action: send a sibling back to its Planner with a note. "
       "Never offered to the board manager.", _replan, _undo_replan),
    _a("run_as_one", RunAsOneParams, "the umbrella inspector's own action: run the umbrella on one integration branch "
       "(sub-PRs merge into it, one PR to main). Never offered to the board manager.", _run_as_one, _undo_run_as_one),
    _a("demote", DemoteParams, "the track record's own action: set an automatic action back to suggest. Never offered to the "
       "board manager.", _demote, _undo_demote),
    _a("keep_review_model", ReviewModelParams, "the model check's own action: keep the review model. Never offered to the "
       "board manager.", _keep_review_model, no_undo="nothing changed"),
    _a("review_back_to_sonnet", ReviewModelParams, "the model check's own action: this repo's review model and effort become "
       "its normal model and effort. Never offered to the board manager.", _review_back_to_sonnet, _undo_review_model),
    _a("ask_again_later", ReviewModelParams, "the model check's own action: ask again after 20 more items. Never offered to "
       "the board manager.", _ask_again_later, no_undo="nothing changed"),
    _a("teach_repo", TeachParams, "the harness review's own action: write the cases where the recommendations missed to the "
       "brain. Never offered to the board manager.", _teach_repo,
       no_undo="the librarian folds the brain entry into its note"),
    _a("report_mifal", TicketParams, "the harness review's own action: open a redacted issue on mifal's public repo. Never "
       "offered to the board manager.", _report_mifal, no_undo="close the issue on GitHub"),
    _a("open_cause_ticket", TicketParams, "the cause card's own action: open a ticket for the cause, written by code. Only the "
       "owner's click; never offered to the board manager.", _open_cause_ticket, _undo_open_cause_ticket),
]

#: name -> action; it holds exactly `ACTION_NAMES`
ACTIONS: dict[str, ManagerAction] = {a.name: a for a in _CATALOG}
if tuple(ACTIONS) != tuple(ACTION_NAMES):
    raise RuntimeError("the action catalog and the ManagerAction schema differ")


def _only_when(states: tuple[str, ...]) -> str:
    if set(states) == set(RUN_STATUSES):
        return " (only when the ticket has a run)"
    return f" (only while the ticket's latest run is {' or '.join(states)})"


def run_state(rt: Any, ticket: int | None) -> str | None:
    """The status of the ticket's latest run (None = no ticket, or no run)."""
    if ticket is None:
        return None
    record = rt.index.latest_for_issue(ticket)
    return record.status if record is not None else None


def prompt_lines(names: list[str] | None = None) -> list[str]:
    """One line per action for the agent's brief (`names` = the ones that are offered; default every action)."""
    return [
        f"- `{a.name}`: {a.description}" + (_only_when(a.applies_to) if a.applies_to else "")
        for a in ACTIONS.values() if names is None or a.name in names
    ]


def parse_params(action: ManagerAction, raw: Any) -> BaseModel:
    """The action's validated parameters, or a 409."""
    try:
        return action.params.model_validate(raw if isinstance(raw, dict) else {})
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        where = ".".join(str(x) for x in first.get("loc", ()))
        raise ApplyError(409, f"Invalid parameters for {action.name} ({where}): {first.get('msg', 'invalid')}") from exc


async def execute(
    ctx: RepoContext, action: ManagerAction, row: ManagerProblemRow, raw_params: Any, label: str,
) -> Outcome:
    """Run an action, turning the engine's refusals into `ApplyError`."""
    params = parse_params(action, raw_params)
    try:
        if origin.ORIGIN.get() is None:  # an owner's click already said who (`apply._apply`); else the manager acts
            with origin.acting("manager", "manager"):
                return await action.run(ctx, row, params, label)
        return await action.run(ctx, row, params, label)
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
