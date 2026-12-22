"""The Planner's Coder tip next to what ran (issue #827; applied to the effort since #1308)."""

from __future__ import annotations

from ..schemas import RunRecord, StepRecord


#: the name Claude Code gives the messages it writes itself: not a model (issue #1308)
SYNTHETIC_MODEL = "<synthetic>"


def real_model(model: str | None) -> str | None:
    """The model name, or None for none or Claude Code's `<synthetic>`."""
    return None if not model or model.strip() == SYNTHETIC_MODEL else model


def family(model: str | None) -> str | None:
    """`opus` / `sonnet` for a model id that contains it, else the raw id (None when unset)."""
    m = (model or "").strip()
    low = m.lower()
    for fam in ("opus", "sonnet"):
        if fam in low:
            return fam
    return m or None


def ran_of(steps: list[StepRecord]) -> tuple[str | None, str | None] | None:
    """(model family, effort) of the last Coder step that has a model or an effort; None if there is none. A
    `<synthetic>` model is not one: the model the step was started with stands in, else there is none."""
    for s in sorted(steps, key=lambda x: (x.index, x.attempt), reverse=True):
        model = real_model(s.model) or real_model(s.model_started)
        if s.role == "coder" and (model or s.effort):
            return family(model), s.effort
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
        te = record.tip_effort
        if te is not None:
            if te.own_setting:
                line += " (your setting)"
            elif te.hard and te.group == "low":
                line += " (low effort: left out of the comparison)"
            elif te.mode == "compare" and te.hard and te.group == "medium":
                line += f" (compare: stays on {te.to})"
            elif te.hard and te.from_ != te.to and te.reason.startswith("raised"):
                line += " (raised by the tip)"
    return line
