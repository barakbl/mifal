"""The Planner's Coder tip next to what ran (issue #827; applied to the effort since #1308)."""

from __future__ import annotations

from ..schemas import PlannerBoostRecord, RunRecord, StepRecord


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
        notes = list(dict.fromkeys(n for n in (_effort_note(record), _model_note(record)) if n))
        if notes:
            line += f" ({'; '.join(notes)})"
    return line


def _effort_note(record: RunRecord) -> str | None:
    te = record.tip_effort
    if te is None:
        return None
    if te.own_setting:
        return "your setting"
    if te.hard and te.group == "low":
        return "low effort: left out of the comparison"
    if te.mode == "compare" and te.hard and te.group == "medium":
        return f"compare: stays on {te.to}"
    if te.hard and te.from_ != te.to and te.reason.startswith("raised"):
        return "raised by the tip"
    return None


def _model_note(record: RunRecord) -> str | None:
    """Issue #1350: why the Coder ran on this model: the ticket's own choice, the tip raised it, or Compare left it."""
    tm = record.tip_model
    if tm is None:
        return None
    if tm.own_setting:
        return "your setting"
    if tm.hard and tm.group == "sonnet" and tm.mode == "compare":
        return "compare: stays on Sonnet"
    if tm.hard and tm.group == "opus" and tm.reason.startswith("raised"):
        return "raised by the tip"
    return None


def planner_boost_note(boost: PlannerBoostRecord) -> str:
    """Issue #1382: why the Planner ran on this model and effort, in words: the comparison, the setting, or the owner's own."""
    if boost.group == "own_setting":
        return "your setting"
    if boost.group == "stays":
        return f"comparison: stays on {family(boost.from_.model)} · {boost.from_.effort or 'default'}"
    return "comparison" if boost.mode == "compare" else "stronger Planner"


def planner_boost_line(record: RunRecord) -> str:
    """`ran: opus · high (comparison)` for the Planner; "" without a `planner_boost` record (the setting was off)."""
    boost = record.planner_boost
    if boost is None:
        return ""
    ran = [s for s in record.steps if s.role == "planner" and s.node_type == "agent" and real_model(s.model)]
    last = max(ran, key=lambda s: (s.index, s.attempt)) if ran else None
    model, effort = (real_model(last.model), last.effort) if last is not None else (boost.to.model, boost.to.effort)
    return f"ran: {family(model)} · {effort or 'default'} ({planner_boost_note(boost)})"
