"""The text of another author's ticket changed after the owner said OK (docs/security.md). Pure: no I/O.

Before a step starts, mifal compares the live title and body with the text the owner confirmed. When they differ the run
waits and shows the change; only the owner, in mifal, answers.
"""

from __future__ import annotations

import re

from .issue_watch import body_diff

#: how the owner's reply maps to what the run does next
CHOICES = ("new", "old", "stop")
#: the most of the body change shown; a longer one says it was cut
CHANGE_CHARS = 20_000


def choice_of(answer: str) -> str:
    """One of `CHOICES`. Only an exact token counts (the form sends one); anything else is `old`: the safe side, the run
    keeps the text that was confirmed."""
    token = re.sub(r"[^a-z]", "_", answer.strip().lower()).strip("_")
    return token if token in CHOICES else "old"


def change_md(old_title: str, old_body: str, new_title: str, new_body: str) -> str:
    """The title and the body as they were confirmed against what they are now, as markdown."""
    parts: list[str] = []
    if " ".join(old_title.split()) != " ".join(new_title.split()):
        parts += ["### The title changed", "", "```diff", f"- {old_title}", f"+ {new_title}", "```"]
    diff = body_diff(old_body, new_body)
    if len(diff) > CHANGE_CHARS:
        diff = diff[:CHANGE_CHARS] + f"\n[… cut after {CHANGE_CHARS} characters of {len(diff)}: read the whole ticket on GitHub before you decide]"
    if diff:
        parts += ["", "### The description changed", "", "```diff", diff, "```"] if parts else [
            "### The description changed", "", "```diff", diff, "```"]
    return "\n".join(parts).strip()
