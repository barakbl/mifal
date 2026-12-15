"""The umbrella inspector's use of the action layer (#828): `note_sibling` goes through `levels`, is logged in
`manager_events` with its `why`, and has an Undo (`apply.undo_event`), like every manager action.

`off`: no note. `suggest`: the note waits on the run page for a click (`send_pending`). `auto` (the default): sent now."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import quote
from typing import TYPE_CHECKING, Any

from ...db import ManagerProblemRow
from ...schemas import InspectorActionOut, InspectorNote, InspectorNoteOut, RunRecord
from ...settings import load_manager
from .. import ci_triggers, inspector
from . import detect, levels, store
from .actions import ACTIONS, ApplyError, execute
from .apply import action_text, undo_data

if TYPE_CHECKING:
    from ..engine import Runtime

log = logging.getLogger("mifal.manager")

ACTION = "note_sibling"


@dataclass
class _Ctx:
    """What the actions read of a `RepoContext`, for a caller that has only the runtime."""

    runtime: Any

    @property
    def engine(self) -> Any:
        return self.runtime.engine

    @property
    def project(self) -> Any:
        return self.runtime.project

    @property
    def bus(self) -> Any:
        return self.runtime.bus


def _row(umbrella: int, note: InspectorNote) -> ManagerProblemRow:
    stamp = note.at
    return ManagerProblemRow(
        key=f"inspector:{umbrella}:{note.sibling}", kind="inspector", ticket=note.sibling, first_seen=stamp,
        last_seen=stamp, state="handling",
    )


async def propose(rt: Runtime, umbrella: RunRecord, n: InspectorNoteOut, why: str) -> tuple[InspectorNote | None, str]:
    """Record a note and send it by the level of `note_sibling`. Returns the note (None when the action is off) and a
    sentence for the journal."""
    level = levels.level_of(load_manager(rt.project), ACTION)
    if level == "off":
        return None, f"note to #{n.sibling} not sent: the action {ACTION} is turned off"
    note = inspector.new_note(n, int(umbrella.ticket), why)
    notes = inspector.load_notes(rt.paths, umbrella)
    notes.append(note)
    inspector.save_notes(rt.paths, umbrella, notes)
    if level == "suggest":
        note.event_id = store.add_event(
            rt.engine, "decision", f"The inspector suggests a note to #{n.sibling}: {n.cause}", at=rt.manager_clock(),
            ticket=n.sibling, data={"action": ACTION, "suggested": True, "why": why, "note": note.id, "umbrella": int(umbrella.ticket)},
        )
        inspector.save_notes(rt.paths, umbrella, notes)
        return note, f"note to #{n.sibling} waits for your click (the action {ACTION} is on suggest)"
    sent = await send(rt, umbrella, note, why, auto=True)
    return sent, f"note to #{n.sibling} sent: {n.cause}"


async def send(rt: Runtime, umbrella: RunRecord, note: InspectorNote, why: str, *, auto: bool) -> InspectorNote:
    """Run the action for a stored note and log it (with `why`, the evidence and the Undo data)."""
    ctx = _Ctx(rt)
    action = ACTIONS[ACTION]
    number = int(umbrella.ticket)
    label = f"Note to #{note.sibling}: {note.cause}"[:120]
    params = {"umbrella": number, "note_id": note.id}
    outcome = await execute(ctx, action, _row(number, note), params, label)
    undo = undo_data(action, outcome)
    event_id = store.add_event(
        rt.engine, "action", action_text("The umbrella inspector" if auto else "The owner", label, outcome, undo),
        at=rt.manager_clock(), ticket=note.sibling,
        data={
            "action": ACTION, "label": label, "result": outcome.message, "why": why, "auto": auto, "params": params,
            "evidence": note.evidence.model_dump(mode="json"), "undo": undo, "umbrella": number, "note": note.id,
        },
    )
    notes = inspector.load_notes(rt.paths, umbrella)
    for n in notes:
        if n.id == note.id:
            n.event_id = event_id  # the action saved the delivery (state, comment, where it went)
            note = n
    inspector.save_notes(rt.paths, umbrella, notes)
    rt.bus.attention()
    return note


async def send_pending(rt: Runtime, number: int, note_id: str) -> InspectorNote:
    """The owner's click on a suggested note."""
    umbrella = inspector.run_of(rt, number)
    if umbrella is None:
        raise ApplyError(404, f"Umbrella #{number} has no inspector run")
    note = next((n for n in inspector.load_notes(rt.paths, umbrella) if n.id == note_id), None)
    if note is None:
        raise ApplyError(404, "Unknown note")
    if note.state != "pending":
        raise ApplyError(409, f"The note is {note.state}")
    return await send(rt, umbrella, note, note.why, auto=False)


# ---- pause and re-plan (#829) -----------------------------------------------------------------------

_ACTION_OF = {"pause": "pause_run", "replan": "replan", "run_as_one": "run_as_one"}
_WORDS = {"pause": "pause", "replan": "re-plan", "run_as_one": "run as one"}


def suggestion_known(rt: Runtime) -> Callable[[str], bool]:
    """Whether a suggestion for this cause exists already, in any state: a dismissed cause is not suggested again."""
    return lambda key: store.get_problem(rt.engine, key) is not None


def _params(umbrella: int, a: InspectorActionOut) -> dict[str, Any]:
    evidence = [*a.evidence.files, *(x for x in (a.evidence.contract, a.evidence.plan_ref) if x)]
    base: dict[str, Any] = {"umbrella": umbrella, "ticket": a.sibling, "reason": a.reason, "evidence": evidence}
    if a.kind == "run_as_one":
        return {"umbrella": umbrella, "reason": a.reason, "evidence": evidence}
    if a.kind == "replan":
        base.update({"note": a.note, "cause": a.cause, "source": a.source})
    return base


def _analysis(a: InspectorActionOut, params: dict[str, Any]) -> str:
    lines = [a.reason.strip()]
    if a.source:
        lines.append(f"Changed by: #{a.source}.")
    if params["evidence"]:
        lines.append("Evidence: " + ", ".join(params["evidence"]) + ".")
    return " ".join(lines)


def _phrase(a: InspectorActionOut, word: str) -> str:
    return f"a {word} of #{a.sibling}" if a.kind != "run_as_one" else f"to {word} (umbrella #{a.sibling})"


async def propose_action(rt: Runtime, umbrella: RunRecord, a: InspectorActionOut, why: str) -> str:
    """Record a pause or re-plan by the level of its action. `off`: dropped. `suggest` (the default): a problem of kind
    `inspector` waits for the owner in the Inbox, the attention list and the run page. `auto`: done now and logged.
    Returns a sentence for the journal."""
    name = _ACTION_OF[a.kind]
    word = _WORDS[a.kind]
    number = int(umbrella.ticket)
    if a.kind == "run_as_one":
        a = a.model_copy(update={"sibling": number})  # the ticket of the suggestion is the umbrella itself
    level = levels.level_of(load_manager(rt.project), name)
    if level == "off":
        return f"{_phrase(a, word)} not suggested: the action {name} is turned off"
    key = inspector.suggestion_key(number, a)
    now = rt.manager_clock()
    params = _params(number, a)
    ci_warning = (
        ci_triggers.run_as_one_warning(rt.project.root / ".github" / "workflows", number) if a.kind == "run_as_one" else None
    )
    link = f"/r/{quote(rt.repo_key, safe='')}/runs/{umbrella.ticket}/{umbrella.seq}"
    problem = detect.Problem(
        key=key, kind="inspector", ticket=a.sibling, summary=f"The inspector suggests {_phrase(a, word)}: {a.cause}",
        link=link, detail={"umbrella": number, "source": a.source, "action": a.kind, "cause": a.cause, "reason": a.reason,
                           "evidence": params["evidence"], "note": a.note,
                           **({"ci_warning": ci_warning} if ci_warning else {})},
    )
    store.upsert_problem(rt.engine, problem, now)
    label = {"pause": f"Pause: #{a.sibling}", "replan": f"Send back for a new plan: #{a.sibling}",
             "run_as_one": f"Run umbrella #{number} as one"}[a.kind]
    if level == "suggest":
        decision = {
            "analysis": " ".join(x for x in (_analysis(a, params), ci_warning) if x),
            "options": [{"action": name, "params": params, "label": label, "why": " ".join(x for x in (a.reason, ci_warning) if x)}],
            "recommended": 0, "confidence": 1.0, "escalate": False, "model": inspector.MODEL, "valid": True,
            "inspector": True, "umbrella": number, "evidence": a.evidence.model_dump(mode="json"),
            "tokens": {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}, "cost_usd": 0.0,
        }
        event_id = store.add_event(
            rt.engine, "decision", f"The inspector suggests {_phrase(a, word)}: {a.cause}", at=now, problem_key=key,
            ticket=a.sibling, link=link, data=decision,
        )
        store.set_state(rt.engine, key, "waiting_owner", last_decision_id=event_id)
        rt.bus.attention()
        rt.bus.run(umbrella.ticket, umbrella.seq)
        rt.bus.board()
        return f"{_phrase(a, word)} waits for your approval (the action {name} is on suggest)"
    ctx = _Ctx(rt)
    action = ACTIONS[name]
    row = store.get_problem(rt.engine, key)
    assert row is not None
    try:
        outcome = await execute(ctx, action, row, params, label)
    except ApplyError as exc:
        store.set_state(rt.engine, key, "ignored")
        return f"{_phrase(a, word)} was refused: {exc.message}"
    undo = undo_data(action, outcome)
    store.add_event(
        rt.engine, "action", action_text("The umbrella inspector", label, outcome, undo), at=now, problem_key=key,
        ticket=a.sibling, link=link,
        data={"action": name, "label": label, "result": outcome.message, "why": why, "auto": True, "params": params,
              "evidence": params["evidence"], "undo": undo, "umbrella": number, "kind": "inspector"},
    )
    store.set_state(rt.engine, key, "handling")
    rt.bus.attention()
    rt.bus.board()
    return f"{_phrase(a, word)} done: {a.cause}"
