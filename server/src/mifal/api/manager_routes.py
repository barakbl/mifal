"""The board manager's problems and activity log, and the owner's choice on a suggestion (docs/manager.md)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import Engine

from .. import blind_pick, challenge_effects, challenges, manager_chat, premortem_score
from ..db import ManagerEventRow
from ..run_chat import RunChatError
from ..runtime import inspector, integration
from ..runtime.manager import apply, catalog as manager_catalog, digest, inspector_apply, ledger, store
from ..schemas import ChallengerScore, PremortemScoreboard, Scoreboard, ManagerActionResult, ManagerActRequest, ManagerApplyRequest, ManagerCatalogEntry, ManagerDaySummary, ManagerEvent, ManagerPauseRequest, ManagerProblem, ManagerStatus, InspectorSuggestion, InspectorView, RunChatRequest, RunChatResponse
from ..home import load_global_settings
from ..settings import load_manager, load_repo_settings, save_repo_settings
from ..tailscale import LOGIN_HEADER
from .deps import ApiError, ctx_of, resolve_ctx

if TYPE_CHECKING:
    from ..hub import RepoContext

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])


global_router = APIRouter(prefix="/api/manager")


@global_router.get("/catalog", response_model=list[ManagerCatalogEntry])
def catalog() -> list[ManagerCatalogEntry]:
    """Every action the manager can take: group, one-line description, undo note, default level, risky or not (the
    settings page). The same for every repo."""
    return manager_catalog.catalog()


@router.get("/manager/problems", response_model=list[ManagerProblem])
def problems(request: Request, state: str | None = None) -> list[ManagerProblem]:
    """Every recorded problem, newest first; `?state=open` narrows to one state. Works while the manager is off."""
    rows = store.list_problems(ctx_of(request).engine, state)
    return [ManagerProblem.model_validate(r, from_attributes=True) for r in rows]


@router.get("/manager/events", response_model=list[ManagerEvent])
def events(
    request: Request, limit: Annotated[int, Query(ge=1, le=store.MAX_EVENTS)] = store.DEFAULT_EVENTS,
    kind: str | None = None, ticket: int | None = None, auto: bool | None = None, needs_me: bool = False,
    before_id: Annotated[int | None, Query(ge=1)] = None,
) -> list[ManagerEvent]:
    """The activity log, newest first. Filters: `kind`, `ticket`, `auto` (what the manager did by itself, or not),
    `needs_me` (events of problems that wait for the owner); `before_id` gives the next page."""
    engine = ctx_of(request).engine
    rows = store.list_events(engine, limit, kind=kind, ticket=ticket, auto=auto, needs_me=needs_me, before_id=before_id)
    ctx = ctx_of(request)
    return [_event(ctx, r) for r in rows]


@router.get("/manager/summary", response_model=list[ManagerDaySummary])
def summary(request: Request, days: Annotated[int, Query(ge=1, le=digest.MAX_DAYS)] = digest.DEFAULT_DAYS) -> list[ManagerDaySummary]:
    """Per UTC day, newest first: what the manager handled alone, what waits for the owner, what its agent cost."""
    ctx = ctx_of(request)
    try:
        now = apply._runtime(ctx).manager_clock()  # noqa: SLF001
    except apply.ApplyError as exc:
        raise ApiError(exc.status, exc.message, "manager_summary") from exc
    return digest.summarize(ctx.engine, now, days)


def _event(ctx: RepoContext, row: ManagerEventRow) -> ManagerEvent:
    """An event as the log shows it. An `action` has no model of its own: it shows the model and cost of the decision it
    came from."""
    engine = ctx.engine
    data = store.data_of(row)
    text = row.text
    if row.ticket is not None and ctx.runtime is not None and row.kind in ("decision", "draft"):  # #1473: no recommendation before the owner's pick
        problem = store.get_problem(engine, row.problem_key) if row.problem_key else None
        text, data = blind_pick.manager_event(row.kind, text, data, problem.summary if problem is not None else "", ctx.runtime.index.latest_for_issue(row.ticket))
    if row.kind in ("action", "owner_choice") and isinstance(data.get("decision"), int):
        decision = store.get_event(engine, data["decision"])
        if decision is not None:
            source = store.data_of(decision)
            data.setdefault("model", source.get("model"))
            data.setdefault("cost_usd", source.get("cost_usd"))
    return ManagerEvent(
        id=row.id or 0, at=row.at, kind=row.kind, problem_key=row.problem_key, ticket=row.ticket, text=text,
        link=row.link, data=data,
    )


def person_of(request: Request) -> str:
    """Who clicked: the Tailscale login when the request came through the tailnet (`tailscale serve` sets the header and
    strips a client's copy; the middleware refuses a login that is not allowed), `owner` for a local request."""
    return request.headers.get(LOGIN_HEADER, "").strip().lower() or "owner"


@router.get("/manager/scoreboard", response_model=Scoreboard | PremortemScoreboard | ChallengerScore)
def scoreboard(
    request: Request, days: Annotated[int, Query(ge=1, le=365)] = 30,
    role: Annotated[Literal["manager", "premortem", "challenger"], Query()] = "manager",
) -> Scoreboard | PremortemScoreboard | ChallengerScore:
    """How well the suggestions of `role` did over the last `days` days (docs/manager.md, "Scoring"). `manager`: agreement
    and outcome, per kind and per kind and model. `premortem`: hits, false alarms and blind spots per sign, with the lift
    over the repo's usual rate (docs/skills.md). A rate with `few: true` rests on fewer than 5 rows: show the counts."""
    ctx = ctx_of(request)
    try:
        now = apply._runtime(ctx).manager_clock()  # noqa: SLF001
    except apply.ApplyError as exc:
        raise ApiError(exc.status, exc.message, "manager_scoreboard") from exc
    if role == "challenger":  # #1219: the Challenger's own record; behind the toggle like its other routes
        if not challenges.enabled(ctx.project.home):
            raise ApiError(404, f"error: the Challenger is off. next: turn on {challenges.TOGGLE} on the Toggles page", "feature_off")
        return ChallengerScore.model_validate(challenge_effects.score(ctx.engine, days, now))
    if role == "premortem":
        return PremortemScoreboard.model_validate(premortem_score.scoreboard(ctx.project, ctx.engine, days, now))
    return Scoreboard.model_validate(ledger.scoreboard(ctx.engine, days, now))


@router.post("/manager/problems/{key}/apply", response_model=ManagerActionResult)
async def apply_option(key: str, body: ManagerApplyRequest, request: Request) -> ManagerActionResult:
    """Run the manager's option `body.option` of a problem that waits for the owner. 404 unknown problem; 409 when it
    no longer waits, the option does not exist or the run state does not allow the action."""
    try:
        message = await apply.apply_option(ctx_of(request), key, body.option, body.params, person=person_of(request))
    except apply.ApplyError as exc:
        raise ApiError(exc.status, exc.message, "manager_apply") from exc
    return ManagerActionResult(message=message)


@router.post("/manager/problems/{key}/act", response_model=ManagerActionResult)
async def act(key: str, body: ManagerActRequest, request: Request) -> ManagerActionResult:
    """Apply an action the Discuss chat proposed: the same catalog, levels, Undo and log as an option. 404 unknown
    problem; 409 when it is settled, the action is turned off or its parameters or the run state do not fit."""
    try:
        message = await apply.apply_action(ctx_of(request), key, body.action, body.params, body.label, person=person_of(request))
    except apply.ApplyError as exc:
        raise ApiError(exc.status, exc.message, "manager_act") from exc
    return ManagerActionResult(message=message)


@router.post("/manager/problems/{key}/promote", response_model=ManagerActionResult)
def promote(key: str, request: Request) -> ManagerActionResult:
    """The owner accepts "Always do this automatically": the action's level becomes `auto` for this repo (logged).
    409 when the item carries no such offer."""
    try:
        message = apply.promote(ctx_of(request), key)
    except apply.ApplyError as exc:
        raise ApiError(exc.status, exc.message, "manager_promote") from exc
    return ManagerActionResult(message=message)


@router.post("/manager/problems/{key}/demote", response_model=ManagerActionResult)
async def demote(key: str, request: Request) -> ManagerActionResult:
    """The owner approves "Stop doing <action> automatically for <kind>?": the action's level becomes `suggest` for this
    repo (logged, with Undo). 409 when the item carries no such offer."""
    try:
        message = await apply.demote(ctx_of(request), key)
    except apply.ApplyError as exc:
        raise ApiError(exc.status, exc.message, "manager_demote") from exc
    return ManagerActionResult(message=message)


@router.post("/manager/problems/{key}/chat", response_model=RunChatResponse)
async def chat(key: str, body: RunChatRequest, request: Request) -> RunChatResponse:
    """Discuss: the run chat with the manager's analysis, options and the problem's events as context. 404 unknown
    problem; 502 when the agent cannot answer."""
    try:
        return await manager_chat.run_manager_chat(ctx_of(request), key, body)
    except LookupError as exc:
        raise ApiError(404, str(exc), "manager_chat") from exc
    except RunChatError as exc:
        raise ApiError(502, f"The orchestrator could not answer: {exc}", "manager_chat") from exc


@router.post("/manager/problems/{key}/dismiss", response_model=ManagerActionResult)
def dismiss(key: str, request: Request) -> ManagerActionResult:
    """Ignore the problem for this cause: the manager stops suggesting. A new cause has a new key."""
    try:
        message = apply.dismiss(ctx_of(request), key, person=person_of(request))
    except apply.ApplyError as exc:
        raise ApiError(exc.status, exc.message, "manager_dismiss") from exc
    return ManagerActionResult(message=message)


@router.post("/manager/events/{event_id}/undo", response_model=ManagerActionResult)
async def undo(event_id: int, request: Request) -> ManagerActionResult:
    """Take back an action the manager (or the owner's click) applied. 404 unknown event; 409 when it has no Undo, was
    undone already, or the state no longer allows it."""
    try:
        message = await apply.undo_event(ctx_of(request), event_id)
    except apply.ApplyError as exc:
        raise ApiError(exc.status, exc.message, "manager_undo") from exc
    return ManagerActionResult(message=message)


def _suggestions(ctx: RepoContext, umbrella: int) -> list[InspectorSuggestion]:
    """The pauses and re-plans the inspector suggested for this umbrella, newest first: waiting for the owner, approved
    (with the result and its Undo) or dismissed."""
    out: list[InspectorSuggestion] = []
    for row in store.list_problems(ctx.engine):
        detail = store.data_of(row)
        if row.kind != "inspector" or detail.get("umbrella") != umbrella or detail.get("action") not in ("pause", "replan", "run_as_one"):
            continue
        evidence = detail.get("evidence")
        item = InspectorSuggestion(
            key=row.key, kind=detail["action"], sibling=row.ticket or 0, source=detail.get("source"),
            cause=str(detail.get("cause") or ""), reason=str(detail.get("reason") or ""),
            evidence=[str(e) for e in evidence] if isinstance(evidence, list) else [], at=row.first_seen,
            state="waiting" if row.state == "waiting_owner" else "dismissed" if row.state == "ignored" else "approved",
            ci_warning=str(detail["ci_warning"]) if detail.get("ci_warning") else None,
        )
        if item.state == "approved":
            for e in store.events_of(ctx.engine, problem_key=row.key, kinds=["owner_choice", "action"]):
                data = store.data_of(e)
                if data.get("action") in ("pause_run", "replan", "run_as_one"):
                    item.result, item.event_id, item.undone = str(data.get("result") or ""), e.id, bool(data.get("undone"))
        out.append(item)
    out.sort(key=lambda i: i.at, reverse=True)
    return out


@router.get("/umbrella/{number}/inspector", response_model=InspectorView)
def umbrella_inspector(number: int, request: Request) -> InspectorView:
    """The umbrella run, the flight inspector (#828): its map, journal, notes, what it chose not to act on, and the
    `note_sibling` actions with their Undo state. An umbrella without an inspector run answers an empty view."""
    ctx = ctx_of(request)
    rt = ctx.runtime
    record = inspector.run_of(rt, number) if rt is not None else None
    if record is None:
        return InspectorView()
    paths = rt.paths
    actions = [
        {"id": e.id, "at": e.at, "text": e.text, "ticket": e.ticket, "kind": e.kind, **store.data_of(e)}
        for e in store.events_of(ctx.engine, kinds=["action", "decision"])
        if store.data_of(e).get("umbrella") == number and store.data_of(e).get("action") == "note_sibling"
    ]
    suggestions = _suggestions(ctx, number)
    stored = integration.state(ctx.engine, number)
    return InspectorView(
        run=record.seq, suggestions=suggestions, mode=integration.mode_of(ctx.engine, number),
        phase=integration.phase_of(ctx.engine, number), branch=stored.get("branch"), parked=record.status == "waiting", pending_events=inspector.pending_count(paths, record),
        map_md=inspector.read_text(paths, record, inspector.MAP), journal_md=inspector.read_text(paths, record, inspector.JOURNAL),
        notes=inspector.load_notes(paths, record), skipped=list(reversed(inspector.load_skipped(paths, record))), actions=actions,
    )


@router.post("/umbrella/{number}/inspector/notes/{note_id}/send", response_model=ManagerActionResult)
async def umbrella_send_note(number: int, note_id: str, request: Request) -> ManagerActionResult:
    """The owner's click on a note the inspector only suggested (`note_sibling` is on suggest)."""
    ctx = ctx_of(request)
    if ctx.runtime is None:
        raise ApiError(503, "The runtime is disabled", "no_runtime")
    try:
        note = await inspector_apply.send_pending(ctx.runtime, number, note_id)
    except apply.ApplyError as exc:
        raise ApiError(exc.status, exc.message, "inspector_send") from exc
    return ManagerActionResult(message=f"Sent the note to #{note.sibling}.")


@router.post("/umbrella/{number}/integration/retry", response_model=ManagerActionResult)
async def umbrella_integration_retry(number: int, request: Request) -> ManagerActionResult:
    """The owner's way out of a stuck final stage: reset the fix rounds and run the checks again."""
    ctx = ctx_of(request)
    if ctx.runtime is None:
        raise ApiError(503, "The runtime is disabled", "no_runtime")
    try:
        message = integration.retry_stuck(ctx.runtime, number)
    except ValueError as exc:
        raise ApiError(409, str(exc), "integration_not_stuck") from exc
    ctx.runtime._spawn_side_job(integration.advance_all(ctx.runtime))  # noqa: SLF001
    return ManagerActionResult(message=message)


def _status(ctx: RepoContext) -> ManagerStatus:
    manager = load_manager(ctx.project)
    return ManagerStatus(
        enabled=manager.enabled, paused=manager.paused, waiting=len([p for p in store.list_problems(ctx.engine, "waiting_owner") if p.kind != store.DIGEST_KIND]),
    )


@router.get("/manager/status", response_model=ManagerStatus)
def status(request: Request) -> ManagerStatus:
    """What the board toolbar shows: is the manager on (the repo's setting, else the global one), is it paused, and how
    many problems wait for the owner."""
    return _status(ctx_of(request))


@router.put("/manager/pause", response_model=ManagerStatus)
def pause(body: ManagerPauseRequest, request: Request) -> ManagerStatus:
    """Pause (or resume) the manager: while paused it only suggests. Works while it is off. Writes the repo's override."""
    ctx = ctx_of(request)
    settings = load_repo_settings(ctx.project)
    # resuming clears the repo override (the settings page's "Inherit"), unless the global switch is paused: then an
    # explicit False keeps this repo running. Pausing is always an explicit True.
    paused: bool | None = body.paused
    if not body.paused and not load_global_settings(ctx.project.home).manager.paused:
        paused = None
    manager = settings.manager.model_copy(update={"paused": paused})
    save_repo_settings(ctx.project, settings.model_copy(update={"manager": manager}))
    ctx.bus.board()
    return _status(ctx)
