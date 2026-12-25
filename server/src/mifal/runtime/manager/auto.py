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

from ...settings import load_manager
from . import apply, ledger, levels, store
from .actions import ACTIONS, AUTOMATIC, ApplyError, execute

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
#: actions on something outside the run's own work (processes the agent left running), so an active run does not block them
OUTSIDE_THE_RUN = ("stop_processes",)
#: actions that, whatever their level, never run by themselves on anything but an environment problem: a product or
#: design question (planner questions, ticket changed, overlap) is answered by the owner
PRODUCT_NEVER_AUTO = ("answer", "draft_answer")


def mid_flight(rt: Runtime, ticket: int | None, action: str | None = None) -> str | None:
    """Why nothing may be done by itself right now, or None."""
    if rt.usage_limit.active():
        return "the Claude usage limit is in effect"
    if ticket is not None:
        run = rt._active_run(ticket)
        if run is not None and action not in OUTSIDE_THE_RUN and not (action in ANSWERS_A_WAITING_RUN and run.status == "waiting"):
            return f"#{ticket} has an active run"
        if rt.merge_stage_active(ticket):
            return f"#{ticket} has an active merge stage"
    return None


async def maybe_auto(rt: Runtime, key: str) -> bool:
    """Apply the recommended option of the problem's latest decision if every rule allows it. True when it was applied."""
    row = store.get_problem(rt.engine, key)
    if row is None or row.state != "waiting_owner" or row.kind == "track_record":  # (its offers are a person's click)
        return False
    if store.data_of(row).get("cause_card"):  # several tickets, one cause: never changed without the owner's click (d9)
        return False
    ctx = _ctx(rt)
    try:
        decision = apply._decision(ctx, row)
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
    settings = load_manager(rt.project)
    if action is None or name in levels.OWNER_ONLY or levels.level_of(settings, name) != "auto" or settings.paused:
        return False
    if name in PRODUCT_NEVER_AUTO and row.kind != "environment":  # a product question is never answered by itself
        return False
    if name == "answer_environment_retry" and row.kind != "environment":
        return False
    if name == "answer_environment_retry":  # Retry only when the cause is gone: the base branch is not red now
        from ... import base_red

        if base_red.current(rt.engine) is not None:
            return False
    if row.auto_actions >= settings.max_auto_per_cause or mid_flight(rt, row.ticket, name) is not None:
        return False
    label = str(option.get("label") or name)
    now = rt.manager_clock()
    token = AUTOMATIC.set(True)
    try:
        outcome = await execute(ctx, action, row, option.get("params"), label)
    except ApplyError as exc:  # the action does not fit now: the owner still sees the option
        store.add_event(
            rt.engine, "error", f"The manager could not do {label}: {exc.message}", at=now, problem_key=key,
            ticket=row.ticket, link=row.link, data={"auto_failed": True, "action": name, "status": exc.status},
        )
        return False
    finally:
        AUTOMATIC.reset(token)
    undo = apply.undo_data(action, outcome)
    why = str(option.get("why") or "")
    store.add_event(
        rt.engine, "action", apply.action_text("Manager", label, outcome, undo) + (f" Why: {why}" if why else ""), at=now, problem_key=key,
        ticket=row.ticket, link=row.link, data={
            "action": name, "label": label, "params": option.get("params") or {}, "result": outcome.message,
            "kind": row.kind, "decision": row.last_decision_id, "auto": True, "undo": undo,
            "why": why,
        },
    )
    store.ledger_hook(ledger.record_choice, rt.engine, row.last_decision_id, name, option.get("params"), "auto", None, now)
    store.bump_auto(rt.engine, key)
    store.set_state(rt.engine, key, "handling")
    rt.bus.attention()
    return True
