"""Schemas: the "Since last daily" recap of a daily (docs/daily.md). Facts only; built without an agent call."""

from __future__ import annotations

from pydantic import BaseModel, Field


class RecapTicket(BaseModel):
    """A ticket that merged, was closed without a merge, or is new/triaged in the window."""

    number: int
    title: str = ""
    url: str | None = None
    #: a short fact: "merged 2026-12-10T…", "closed", "triaged to <board>"
    detail: str = ""
    #: where a new ticket came from when it is known (`daily action item`, `board`, `run`, `github`)
    origin: str | None = None
    #: when it happened (ISO)
    at: str | None = None
    #: the run to open (the one that merged); None for a ticket without one
    run_seq: int | None = None


class RecapMerged(RecapTicket):
    pr: int | None = None
    total_ms: int = 0
    cost_usd: float = 0.0
    #: the phase that took longest (its label), None when no time is recorded
    longest_phase: str | None = None
    longest_phase_ms: int = 0


class RecapFailed(BaseModel):
    ticket: int | None = None
    title: str = ""
    url: str | None = None
    run_seq: int
    status: str
    step: str | None = None
    reason: str = ""
    at: str | None = None


class RecapItem(BaseModel):
    """What became of an action item of the last daily."""

    id: str
    title: str
    #: proposed | ticket | watch | dropped
    status: str
    ticket: int | None = None
    #: the ticket's state now: open | closed | merged | running
    ticket_state: str | None = None
    url: str | None = None


class RecapCounts(BaseModel):
    merged: int = 0
    failed: int = 0
    closed: int = 0
    new: int = 0
    #: the last daily's action items still `proposed`
    open_items: int = 0
    #: brain candidates (learnings seen once) that expire within 7 days; 0 when the brain gate is off
    expiring_candidates: int = 0


class RecapBrain(BaseModel):
    """Brain notes in the window (docs/brain.md §12): failures a note warns about, how many with the note missing from
    the prompt, and notes flagged (queued for the librarian, or no longer used as filler). All zero: no line."""

    warned: int = 0
    missed: int = 0
    flagged: int = 0

    def any(self) -> bool:
        return bool(self.warned or self.flagged)


class RecapChallenger(BaseModel):
    """The Challenger in the window (docs/challenger.md, "In the daily"): challenges raised, challenges proven and waiting
    for the owner, notes it retired itself, and the week's spend. No new, proven or retired: no line (spend alone is none)."""

    new: int = 0
    proven: int = 0
    retired: int = 0
    spent_usd: float = 0.0
    cap_usd: float = 0.0

    def any(self) -> bool:
        return bool(self.new or self.proven or self.retired)

    def line(self) -> str:
        """`Challenger: 2 new, 1 proven and waiting for you, retired 1 note, $6.40 of $25 used`; "" when `any()` is false."""
        if not self.any():
            return ""
        parts = []
        if self.new:
            parts.append(f"{self.new} new")
        if self.proven:
            parts.append(f"{self.proven} proven and waiting for you")
        if self.retired:
            parts.append(f"retired {self.retired} note{'s' if self.retired != 1 else ''}")
        if self.cap_usd > 0:
            cap = f"{self.cap_usd:.0f}" if float(self.cap_usd).is_integer() else f"{self.cap_usd:.2f}"
            parts.append(f"${self.spent_usd:.2f} of ${cap} used")
        return "Challenger: " + ", ".join(parts)


class DailyRecap(BaseModel):
    since: str
    until: str
    #: no daily was done in the last 7 days: the window is the last 7 days
    capped: bool = False
    merged: list[RecapMerged] = Field(default_factory=list)
    failed: list[RecapFailed] = Field(default_factory=list)
    closed: list[RecapTicket] = Field(default_factory=list)
    new: list[RecapTicket] = Field(default_factory=list)
    items: list[RecapItem] = Field(default_factory=list)
    counts: RecapCounts = Field(default_factory=RecapCounts)
    brain: RecapBrain = Field(default_factory=RecapBrain)
    challenger: RecapChallenger = Field(default_factory=RecapChallenger)

    def happened(self) -> bool:
        """Something happened in the window (the last daily's open items alone do not count)."""
        return bool(self.merged or self.failed or self.closed or self.new)
