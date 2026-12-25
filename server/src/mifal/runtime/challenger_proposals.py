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


RUNS_MAX = 10  # runs a ticket lists; the rest is "and N more"
RULE_LINE = "A rule of the Challenger found this by counting. No model and no person has checked it."
_RUNS_SECTION = re.compile(r"\n\nRuns:.*?(?=\n\nDone when:)", re.S)


def runs_block(runs: list[str]) -> str:
    """The `Runs:` section: one bullet per run (at most `RUNS_MAX`), then "and N more". A run may carry its own lines."""
    if not runs:
        return "Runs: none: the numbers above are over many steps"
    lines = [f"- {r}" for r in runs[:RUNS_MAX]]
    if len(runs) > RUNS_MAX:
        lines.append(f"- and {len(runs) - RUNS_MAX} more")
    return "Runs:\n" + "\n".join(lines)


def ticket_draft_text(title: str, problem: str, runs: list[str], done: str) -> str:
    """The text of a `ticket_draft`: a title line, the problem with its numbers, the runs and what "done" means, and that a
    rule (not a model, not a person) found it."""
    return f"{_title(title)}\n\nProblem: {problem.strip()}\n\n{runs_block(runs)}\n\nDone when: {done.strip()}\n\n{RULE_LINE}"


def with_runs(text: str, runs: list[str]) -> str:
    """`text` with its `Runs:` section written again from `runs` (the text stays as it is when it has none)."""
    return _RUNS_SECTION.sub(lambda _m: "\n\n" + runs_block(runs), text, count=1)


def rewrite(note_id: str, reason: str) -> dict[str, Any]:
    """An `own_action` that queues the note for a rewrite by the librarian, with the reason."""
    return {
        "proposal_kind": "own_action", "action": "queue_rewrite", "action_note": note_id,
        "proposal_text": f"Queue {note_id} for a rewrite. {reason.strip()}",
    }


def ticket(title: str, problem: str, runs: list[str], done: str) -> dict[str, Any]:
    return {"proposal_kind": "ticket_draft", "proposal_text": ticket_draft_text(title, problem, runs, done)}
