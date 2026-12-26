"""What the cause detectors return (docs/manager.md, "Causes, tickets and the watch"): one `Signal` per kind of circle, per
ticket; `causes.py` groups them into causes. Pure data: no detector here calls a model."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

#: signal kinds: a circle of a ticket, the whole line standing still, a check that got slower
CIRCLE, STANDSTILL, SLOW = "loop", "no_progress", "slow_check"


@dataclass
class Signal:
    sig: str
    kind: str
    ticket: int | None = None
    run_seq: int | None = None
    #: how often it happened (the first time included) and what it cost after the first time, in minutes
    rounds: int = 1
    minutes: int = 0
    evidence: list[str] = field(default_factory=list)
    #: when the first and the latest occurrence started (ISO)
    first_at: str = ""
    started_at: str = ""
    #: red once only: it joins a confirmed cause with the same signature, and raises nothing alone
    once: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


def when(value: datetime | str | None) -> datetime | None:
    """A stored timestamp as an aware UTC datetime."""
    if value is None or value == "":
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
