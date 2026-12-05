"""The manager applies its own recommendation when the owner allowed it (docs/manager.md, "Actions, levels and safety").

`maybe_auto` runs right after a decision. The recommended option is applied only when all of these hold; otherwise the
problem stays `waiting_owner` and the owner sees a button:
- its level is `auto` (`levels.py`) and the manager is not paused;
- fewer than 2 automatic actions were taken on this cause (the third decision is always a suggestion);
- the ticket has no active run, review rerun or merge stage, and Claude's usage limit is not in effect."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

from ...settings import load_repo_settings
from . import apply, levels, store
from .actions import ACTIONS, ApplyError, execute

if TYPE_CHECKING:
    from ..engine import Runtime

log = logging.getLogger("mifal.manager")


def _ctx(rt: Runtime) -> Any:
    """The repo context the actions run in (the hub sets `manager_ctx`; a bare runtime gets what the actions use)."""
    if rt.manager_ctx is not None:
        return rt.manager_ctx()
    return SimpleNamespace(id=rt.repo_key, engine=rt.engine, project=rt.project, runtime=rt, bus=rt.bus)


#: actions that answer a run waiting for the owner: that run is what they are for, so it does not block them
ANSWERS_A_WAITING_RUN = ("answer_environment_retry", "answer")


def mid_flight(rt: Runtime, ticket: int | None, action: str | None = None) -> str | None:
    """Why nothing may be done by itself right now, or None."""
    if rt.usage_limit.active():
        return "the Claude usage limit is in effect"
    if ticket is not None:
        run = rt._active_run(ticket)  # noqa: SLF001
        if run is not None and not (action in ANSWERS_A_WAITING_RUN and run.status == "waiting"):
            return f"#{ticket} has an active run"
        if rt.merge_stage_active(ticket):
            return f"#{ticket} has an active merge stage"
    return None


async def maybe_auto(rt: Runtime, key: str) -> bool:
    """Apply the recommended option of the problem's latest decision if every rule allows it. True when it was applied."""
    row = store.get_problem(rt.engine, key)
    if row is None or row.state != "waiting_owner":
        return False
    ctx = _ctx(rt)
    try:
        decision = apply._decision(ctx, row)  # noqa: SLF001
    except Exception:  # noqa: BLE001
        log.exception("manager: could not read the decision of %s", key)
        return False
    options = decision.get("options") or []
    recommended = decision.get("recommended")
    if not isinstance(options, list) or not isinstance(recommended, int) or not 0 <= recommended < len(options):
        return False
    if decision.get("recommended_dropped"):  # the recommended action is off: nothing else is applied for the owner
        return False
    option = options[recommended]
    name = str(option.get("action"))
    action = ACTIONS.get(name)
    settings = load_repo_settings(rt.project).manager
    if action is None or levels.level_of(settings, name) != "auto" or settings.paused:
        return False
    if row.auto_actions >= levels.MAX_AUTO_PER_CAUSE or mid_flight(rt, row.ticket, name) is not None:
        return False
    label = str(option.get("label") or name)
    now = rt.manager_clock()
    try:
        outcome = await execute(ctx, action, row, option.get("params"), label)
    except ApplyError as exc:  # the action does not fit now: the owner still sees the option
        store.add_event(
            rt.engine, "error", f"The manager could not do {label}: {exc.message}", at=now, problem_key=key,
            ticket=row.ticket, link=row.link, data={"auto_failed": True, "action": name, "status": exc.status},
        )
        return False
    undo = apply.undo_data(action, outcome)
    store.add_event(
        rt.engine, "action", apply.action_text("Manager", label, outcome, undo), at=now, problem_key=key,
        ticket=row.ticket, link=row.link, data={
            "action": name, "label": label, "params": option.get("params") or {}, "result": outcome.message,
            "kind": row.kind, "decision": row.last_decision_id, "auto": True, "undo": undo,
        },
    )
    store.bump_auto(rt.engine, key)
    store.set_state(rt.engine, key, "handling")
    rt.bus.attention()
    return True
