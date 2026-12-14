"""The umbrella inspector's use of the action layer (#828): `note_sibling` goes through `levels`, is logged in
`manager_events` with its `why`, and has an Undo (`apply.undo_event`), like every manager action.

`off`: no note. `suggest`: the note waits on the run page for a click (`send_pending`). `auto` (the default): sent now."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ...db import ManagerProblemRow
from ...schemas import InspectorNote, InspectorNoteOut, RunRecord
from ...settings import load_manager
from .. import inspector
from . import levels, store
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
