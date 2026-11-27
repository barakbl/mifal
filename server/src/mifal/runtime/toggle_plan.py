"""Feature-toggle planning (issue #120): the ticket form's "Behind a toggle" override and the toggle name.

The override travels as a GitHub label (`mifal:toggle:yes` / `mifal:toggle:no`; Auto = no label), so it survives
edits of the issue body. After the planner ran, the runtime enforces it on the plan (`apply_override`).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import get_args

from ..schemas import PlannerOutput, ToggleDecision, ToggleMode

TOGGLE_LABEL_PREFIX = "mifal:toggle:"
MAX_NAME = 100
_MAX_SLUG_WORDS = 6


def toggle_label(mode: ToggleMode) -> str | None:
    """The label for a form value; None for Auto."""
    return None if mode == "auto" else f"{TOGGLE_LABEL_PREFIX}{mode}"


def toggle_mode(labels: Iterable[str]) -> ToggleMode:
    """The override on an issue's labels (the last valid one wins; Auto when there is none)."""
    mode: ToggleMode = "auto"
    for label in labels:
        if label.startswith(TOGGLE_LABEL_PREFIX):
            value = label[len(TOGGLE_LABEL_PREFIX):]
            if value in get_args(ToggleMode) and value != "auto":
                mode = value  # type: ignore[assignment]
    return mode


def slugify(title: str) -> str:
    """Lowercase words of the title joined by `-` (at most six), "change" when nothing is left."""
    words = re.findall(r"[a-z0-9]+", title.lower())[:_MAX_SLUG_WORDS]
    return "-".join(words) or "change"


def toggle_name(repo: str, ticket: int | str, title: str) -> str:
    """`<repo>-<ticket>-<slug>`: the repo name only (no owner), lowercased, capped at 100 characters."""
    repo_part = "-".join(re.findall(r"[a-z0-9]+", repo.rsplit("/", 1)[-1].lower())) or "repo"
    return f"{repo_part}-{ticket}-{slugify(title)}"[:MAX_NAME].rstrip("-")


def apply_override(plan: PlannerOutput, mode: ToggleMode, repo: str, ticket: int | str, title: str) -> PlannerOutput:
    """`no` drops the planner's toggle, `yes` makes sure there is one, `auto` keeps the plan as it is."""
    if mode == "no" and plan.toggle is not None:
        return plan.model_copy(update={"toggle": None})
    if mode == "yes" and plan.toggle is None:
        decision = ToggleDecision(name=toggle_name(repo, ticket, title), reason="The ticket form asked for a toggle.")
        return plan.model_copy(update={"toggle": decision})
    return plan
