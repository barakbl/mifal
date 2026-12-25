"""A Coder round that changed nothing (#1243). Pure: no I/O.

The Coder got findings (blocking ones the Check step confirmed, or any raised again on the same code), committed nothing and declared no stub for them. The code
is the same, so the reviews would say the same: mifal holds the run with a "Nothing changed?" review instead.
"""

from __future__ import annotations

import re

#: how the person's reply maps to what the run does next
NO_CHANGE_CHOICES = ("accept", "again", "ticket_changed", "stop")
#: the choices only the mifal UI may make: a GitHub reply or the manager can only ask for one more round
UI_ONLY = ("accept", "stop")


def no_change_choice(answer: str) -> str:
    """One of `NO_CHANGE_CHOICES`. Only an exact token counts (the form sends one); free text means `again`: the text
    goes to the Coder as a note."""
    token = re.sub(r"[^a-z]", "_", answer.strip().lower()).strip("_")
    return token if token in NO_CHANGE_CHOICES else "again"


def pick(answer: str, source: str) -> str:
    """The choice of an answer from `source`: accepting or stopping comes only from the mifal UI."""
    choice = no_change_choice(answer)
    return choice if source == "ui" or choice not in UI_ONLY else "again"
