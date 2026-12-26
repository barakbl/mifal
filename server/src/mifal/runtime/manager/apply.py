"""The owner applies one of the manager's options, or dismisses the item (docs/manager.md).

The actions are the catalog of `actions.py`. Nothing here runs unless the owner clicked; `auto.py` is the manager's
own click. `undo_event` takes an applied action back."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from ...db import ManagerProblemRow
from .. import origin
from ...settings import load_manager, load_repo_settings, save_repo_settings
from . import causes, ledger, learn, levels, store
from .actions import ACTIONS, TRACK_ONLY, ApplyError, ManagerAction, Outcome, execute, run_state

if TYPE_CHECKING:
    from ...hub import RepoContext

log = logging.getLogger("mifal.manager")


#: clicks being applied right now: ("p", engine, problem key) or ("u", engine, event id). One event loop, so the check
#: and the add (no `await` between them) cannot interleave; a second click while the first runs is refused with 409.
_inflight: set[tuple[str, int, str | int]] = set()


@contextmanager
def _claim(kind: str, ctx: RepoContext, ident: str | int) -> Iterator[None]:
    token = (kind, id(ctx.engine), ident)
    if token in _inflight:
        raise ApplyError(409, "Another click is already being applied. Wait for it to finish.")
    _inflight.add(token)
    try:
        yield
    finally:
        _inflight.discard(token)


def undo_data(action: ManagerAction, outcome: Outcome) -> dict[str, Any]:
    """What the `action` event stores about Undo: the data the undo needs, or why there is none."""
    if outcome.undo is not None and action.undo is not None:
        return {"undoable": True, **outcome.undo}
    if action.undo is not None:  # the action can be undone in general, but this time there was nothing to put back
        return {"undoable": False, "why": "there was nothing to put back this time"}
    return {"undoable": False, "why": action.no_undo or "it cannot be put back"}


def action_text(who: str, label: str, outcome: Outcome, undo: dict[str, Any]) -> str:
    text = f"{who} did: {label}. {outcome.message}"
    return text if undo.get("undoable") else f"{text} It cannot be undone: {undo.get('why')}."


def _runtime(ctx: RepoContext) -> Any:
    if ctx.runtime is None:
        raise ApplyError(503, "The runtime is disabled")
    return ctx.runtime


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


async def apply_option(
    ctx: RepoContext, key: str, index: int, params: dict[str, Any] | None = None, *, source: str = "inbox",
    person: str | None = "owner",
) -> str:
    """Run the option through its action; on success log the owner's choice (with the data of its Undo) and mark the
    problem `handling` (the next sweeps resolve it when its cause is gone). Returns a message for the owner.
    `params` is the owner's edit of the option's parameters (an answer they rewrote): it replaces them, and the edit is
    what the brain learns from."""
    with _claim("p", ctx, key):  # the state is read inside the claim, and set before it is given back
        row, option = option_of(ctx, key, index)
        offered = option.get("params") if isinstance(option.get("params"), dict) else {}
        edited = params is not None and params != offered
        return await _apply(
            ctx, row, str(option.get("action")), params if params is not None else option.get("params"),
            str(option.get("label") or option.get("action")),
            {"option": index, **({"edited_from": offered} if edited else {})}, source, person,
        )


async def apply_action(
    ctx: RepoContext, key: str, name: str, params: Any, label: str, *, person: str | None = "owner",
) -> str:
    """The owner confirms an action the chat proposed (Discuss): the same catalog, levels, Undo and log as a click on one
    of the options. 404 unknown problem; 409 when the problem is settled, the action is unknown or turned off."""
    with _claim("p", ctx, key):
        row = store.get_problem(ctx.engine, key)
        if row is None:
            raise ApplyError(404, "Unknown problem")
        if row.state not in ("open", "waiting_owner", "handling"):
            raise ApplyError(409, "This problem is settled")
        if name in TRACK_ONLY and row.kind != "track_record" and not (name == "report_mifal" and causes.is_cause_row(row)):
            raise ApplyError(409, f"{name} belongs to the track record's own items")
        return await _apply(ctx, row, name, params, label or name, {"option": None, "source": "chat"}, "chat", person)


def _run_state(ctx: RepoContext, row: ManagerProblemRow) -> str | None:
    rt = _runtime(ctx)
    try:
        return run_state(rt, row.ticket)
    except Exception:  # noqa: BLE001 - without the state the engine's own refusal decides
        log.exception("manager: could not read the latest run of #%s", row.ticket)
        return None


def _refused(ctx: RepoContext, row: ManagerProblemRow, name: str, exc: ApplyError, label: str = "") -> ApplyError:
    """The run's state changed after the options were shown: log why, and ask again (the problem goes back to `open`, so
    the next sweep decides with the state as it is now). Returns the error to raise."""
    state = _run_state(ctx, row)
    message = (
        f"{exc.message} The \"{label or name}\" option no longer applies: the run of #{row.ticket} is "
        f"{state or 'missing'} now. The board manager decides again at its next sweep."
    )
    store.add_event(
        ctx.engine, "warning", message, at=_runtime(ctx).manager_clock(), problem_key=row.key, ticket=row.ticket,
        link=row.link, data={"refused": name, "run_state": state, "decision": row.last_decision_id},
    )
    store.set_state(ctx.engine, row.key, "open")
    ctx.bus.attention()
    return ApplyError(409, message)


async def _apply(
    ctx: RepoContext, row: ManagerProblemRow, name: str, params: Any, label: str, extra: dict[str, Any], source: str,
    person: str | None,
) -> str:
    action = ACTIONS.get(name)
    if action is None:
        raise ApplyError(409, f"Unknown action {name!r}")
    if name == "open_cause_ticket" and not causes.is_cause_row(row):
        raise ApplyError(409, "Only a cause card opens a ticket for its cause")
    if levels.level_of(load_manager(ctx.project), name) == "off":
        raise ApplyError(409, f"The action {name} is turned off")
    try:
        with origin.acting("owner", person or "owner"):  # #1206: a run this click starts or cancels names who clicked
            outcome = await execute(ctx, action, row, params, label)
    except ApplyError as exc:
        if exc.status in (404, 409) and row.ticket is not None and not action.available(_run_state(ctx, row)):
            raise _refused(ctx, row, name, exc, label) from exc  # the state changed in between
        raise
    undo = undo_data(action, outcome)
    now = _runtime(ctx).manager_clock()
    store.add_event(
        ctx.engine, "owner_choice", f"Owner chose: {label}", at=now, problem_key=row.key, ticket=row.ticket,
        link=row.link, data={
            **extra, "action": name, "label": label, "result": outcome.message, "kind": row.kind,
            "decision": row.last_decision_id, "params": params if isinstance(params, dict) else {}, "undo": undo,
            **(outcome.data or {}),
        },
    )
    store.ledger_hook(ledger.record_choice, ctx.engine, row.last_decision_id, name, params, source, person, now)
    # (a track record item has no cause to wait for: the click settles it)
    store.set_state(ctx.engine, row.key, "resolved" if row.kind == "track_record" else "handling")
    how = "edited" if "edited_from" in extra else "picked"
    await asyncio.to_thread(  # vault file I/O and the librarian: not on the event loop
        learn.record_choice,
        ctx, row, how, choice=f"{name}: {label}" + (" (from the chat)" if extra.get("source") else "")
        + (f"; the owner changed the parameters {extra['edited_from']} to {params}" if how == "edited" else ""),
    )
    ctx.bus.attention()
    return outcome.message


async def demote(ctx: RepoContext, key: str, *, person: str | None = "owner") -> str:
    """The owner approves "Stop doing <action> automatically for <kind>?": the action's level becomes `suggest` for this
    repo, logged and with Undo like any option. Only the item that carries the offer can do it (409 otherwise)."""
    row = store.get_problem(ctx.engine, key)
    if row is None:
        raise ApplyError(404, "Unknown problem")
    if row.kind != "track_record" or row.state != "waiting_owner":
        raise ApplyError(409, "There is no such offer")
    options = _decision(ctx, row).get("options") or []
    index = next((i for i, o in enumerate(options) if isinstance(o, dict) and o.get("action") == "demote"), None)
    if index is None:
        raise ApplyError(409, "There is no such offer")
    return await apply_option(ctx, key, index, person=person)


def promote(ctx: RepoContext, key: str) -> str:
    """The owner accepts "Always do this automatically": the action's level becomes `auto` for this repo. Only the item
    that carries the offer can do it (409 otherwise). The change is logged; nothing else ever writes a level."""
    row = store.get_problem(ctx.engine, key)
    if row is None:
        raise ApplyError(404, "Unknown problem")
    offer = learn.promotion_for(ctx, row)
    if row.state != "waiting_owner" or offer is None:
        raise ApplyError(409, "There is no such offer")
    settings = load_repo_settings(ctx.project)
    manager = settings.manager.model_copy(update={"levels": {**settings.manager.levels, offer.action: "auto"}})
    save_repo_settings(ctx.project, settings.model_copy(update={"manager": manager}))
    now = _runtime(ctx).manager_clock()
    message = f"{offer.action} is automatic for {offer.kind} problems from now on"
    store.add_event(
        ctx.engine, "owner_choice", f"Owner made {offer.action} automatic for {offer.kind}", at=now, problem_key=row.key,
        ticket=row.ticket, link=row.link, data={"promoted": True, "promoted_action": offer.action, "kind": offer.kind},
    )
    learn.record_choice(ctx, row, "promoted", choice=f"made {offer.action} automatic for {offer.kind}")
    ctx.bus.attention()
    return message


async def undo_event(ctx: RepoContext, event_id: int) -> str:
    """Take back an applied action (the manager's own, or the owner's click). 404 unknown event; 409 when it has no
    Undo, was undone already, or the state no longer allows it. Undo is logged; the cause goes back to `open` and from
    then on the manager only suggests for it (an Undo is the owner saying no), so Undo never buys more automatic tries."""
    with _claim("u", ctx, event_id):  # the `undone` check below is read inside the claim, `mark_undone` runs in it
        event = store.get_event(ctx.engine, event_id)
        if event is None or event.kind not in ("action", "owner_choice"):
            raise ApplyError(404, "Unknown action")
        data = store.data_of(event)
        undo = data.get("undo")
        action = ACTIONS.get(str(data.get("action")))
        if not isinstance(undo, dict) or not undo.get("undoable") or action is None or action.undo is None:
            why = undo.get("why") if isinstance(undo, dict) else None
            raise ApplyError(409, f"This cannot be undone{': ' + str(why) if why else ''}")
        if data.get("undone"):
            raise ApplyError(409, "This was undone already")
        try:
            message = await _undo(ctx, action, undo)
        except ApplyError:
            raise
        now = _runtime(ctx).manager_clock()
        undo_id = store.add_event(
            ctx.engine, "undo", f"Undone: {data.get('label') or action.name}. {message}", at=now,
            problem_key=event.problem_key, ticket=event.ticket, link=event.link,
            data={"of": event_id, "action": action.name, "result": message},
        )
        store.mark_undone(ctx.engine, event_id, undo_id)
        if event.problem_key:
            row = store.get_problem(ctx.engine, event.problem_key)
            if row is not None and row.kind == "track_record":
                store.set_state(ctx.engine, row.key, "ignored")  # the offer is not raised again for these cases
            elif row is not None and row.state != "resolved":
                store.bump_auto(ctx.engine, row.key, to=max(row.auto_actions, load_manager(ctx.project).max_auto_per_cause))
                store.set_state(ctx.engine, row.key, "open")
                learn.record_choice(ctx, row, "undone", choice=f"undid {data.get('action')}: {data.get('label') or ''}")
        ctx.bus.attention()
        return message


async def _undo(ctx: RepoContext, action: ManagerAction, undo: dict[str, Any]) -> str:
    from ..engine import MoveRefused, WorkflowInactive
    from ..ports import GitHubError

    assert action.undo is not None
    try:
        return await action.undo(ctx, undo)
    except ApplyError:
        raise
    except LookupError as exc:
        raise ApplyError(404, str(exc) or "Not found") from exc
    except (MoveRefused, WorkflowInactive, ValueError) as exc:
        raise ApplyError(409, str(exc)) from exc
    except GitHubError as exc:
        raise ApplyError(502, f"GitHub: {exc}") from exc


def dismiss(ctx: RepoContext, key: str, *, source: str = "inbox", person: str | None = "owner") -> str:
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
    store.ledger_hook(ledger.on_dismissed, ctx.engine, row.last_decision_id, now, source, person)
    store.set_state(ctx.engine, row.key, "ignored")
    learn.record_choice(ctx, row, "dismissed", choice="dismissed the suggestion")
    ctx.bus.attention()
    return "Dismissed. The manager will not suggest this again for this cause."
