"""The owner applies one of the manager's options, or dismisses the item (docs/manager.md).

The actions are the catalog of `actions.py`. Nothing here runs unless the owner clicked; `auto.py` is the manager's
own click. `undo_event` takes an applied action back."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from ...db import ManagerProblemRow
from ...settings import load_repo_settings
from . import levels, store
from .actions import ACTIONS, ApplyError, ManagerAction, Outcome, execute

if TYPE_CHECKING:
    from ...hub import RepoContext

log = logging.getLogger("mifal.manager")


def undo_data(action: ManagerAction, outcome: Outcome) -> dict[str, Any]:
    """What the `action` event stores about Undo: the data the undo needs, or why there is none."""
    if outcome.undo is not None and action.undo is not None:
        return {"undoable": True, **outcome.undo}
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


async def apply_option(ctx: RepoContext, key: str, index: int) -> str:
    """Run the option through its action; on success log the owner's choice (with the data of its Undo) and mark the
    problem `handling` (the next sweeps resolve it when its cause is gone). Returns a message for the owner."""
    row, option = option_of(ctx, key, index)
    name = str(option.get("action"))
    action = ACTIONS.get(name)
    if action is None:
        raise ApplyError(409, f"Unknown action {option.get('action')!r}")
    if levels.level_of(load_repo_settings(ctx.project).manager, name) == "off":
        raise ApplyError(409, f"The action {name} is turned off")
    label = str(option.get("label") or name)
    outcome = await execute(ctx, action, row, option.get("params"), label)
    undo = undo_data(action, outcome)
    now = _runtime(ctx).manager_clock()
    store.add_event(
        ctx.engine, "owner_choice", f"Owner chose: {label}", at=now, problem_key=row.key, ticket=row.ticket,
        link=row.link, data={
            "option": index, "action": name, "label": label, "result": outcome.message, "kind": row.kind,
            "decision": row.last_decision_id, "params": option.get("params") or {}, "undo": undo,
        },
    )
    store.set_state(ctx.engine, row.key, "handling")
    ctx.bus.attention()
    return outcome.message


async def undo_event(ctx: RepoContext, event_id: int) -> str:
    """Take back an applied action (the manager's own, or the owner's click). 404 unknown event; 409 when it has no
    Undo, was undone already, or the state no longer allows it. Undo is logged; the cause goes back to `open` and from
    then on the manager only suggests for it (an Undo is the owner saying no), so Undo never buys more automatic tries."""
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
        if row is not None and row.state != "resolved":
            store.bump_auto(ctx.engine, row.key, to=max(row.auto_actions, levels.MAX_AUTO_PER_CAUSE))
            store.set_state(ctx.engine, row.key, "open")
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
