"""The Planner's Coder tip next to what ran (issue #827; advice only)."""

from __future__ import annotations

from ..schemas import RunRecord, StepRecord


def family(model: str | None) -> str | None:
    """`opus` / `sonnet` for a model id that contains it, else the raw id (None when unset)."""
    m = (model or "").strip()
    low = m.lower()
    for fam in ("opus", "sonnet"):
        if fam in low:
            return fam
    return m or None


def ran_of(steps: list[StepRecord]) -> tuple[str | None, str | None] | None:
    """(model family, effort) of the last Coder step that has a model or an effort; None if there is none."""
    for s in sorted(steps, key=lambda x: (x.index, x.attempt), reverse=True):
        if s.role == "coder" and (s.model or s.effort):
            return family(s.model), s.effort
    return None


def coder_tip_line(record: RunRecord) -> str:
    """`opus · high — why`, plus `, ran: sonnet · medium` once a Coder step has run; "" without a tip."""
    tip = record.coder_tip
    if tip is None:
        return ""
    line = f"{tip.model} · {tip.effort} — {tip.why}"
    ran = ran_of(record.steps)
    if ran:
        line += ", ran: " + " · ".join(x for x in ran if x)
    return line
