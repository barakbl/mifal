"""The proposals the Challenger's rules write (#1276, docs/challenger.md "The brain rules"): code only, no model.

A proposal is something the owner can do with one click: a ticket draft that fits the Triage form (`draftOf` in the web
takes the first line as the title), or an own action on a note (`queue_rewrite`). Nothing here writes anything."""

from __future__ import annotations

import re
from typing import Any

TITLE_MAX = 90
_SENTENCE_END = re.compile(r"[.!?]\s")


def _title(text: str) -> str:
    """One line, no sentence end inside it (the form takes the first sentence), at most `TITLE_MAX` characters."""
    one = " ".join(text.split())
    cut = _SENTENCE_END.search(one)
    if cut is not None:
        one = one[: cut.start() + 1]
    one = one.rstrip(".!?") if len(one) > TITLE_MAX else one
    return one if len(one) <= TITLE_MAX else one[: TITLE_MAX - 1].rstrip() + "…"


def ticket_draft_text(title: str, problem: str, runs: list[str], done: str) -> str:
    """The text of a `ticket_draft`: a title line, the problem with its numbers, the runs and what "done" means."""
    shown = ", ".join(runs) if runs else "none: the numbers above are over many steps"
    return f"{_title(title)}\n\nProblem: {problem.strip()}\n\nRuns: {shown}\n\nDone when: {done.strip()}"


def rewrite(note_id: str, reason: str) -> dict[str, Any]:
    """An `own_action` that queues the note for a rewrite by the librarian, with the reason."""
    return {
        "proposal_kind": "own_action", "action": "queue_rewrite", "action_note": note_id,
        "proposal_text": f"Queue {note_id} for a rewrite. {reason.strip()}",
    }


def ticket(title: str, problem: str, runs: list[str], done: str) -> dict[str, Any]:
    return {"proposal_kind": "ticket_draft", "proposal_text": ticket_draft_text(title, problem, runs, done)}
