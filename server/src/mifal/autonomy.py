"""The autonomy dial (issue #622, docs/autonomy.md): how readily the Planner stops to ask the owner.

3 = decide for me (default), 2 = ask when it matters, 1 = ask me everything. A ticket's own level
(`IssueRow.autonomy`) wins over the board's default (`autonomy_default:<workflow>` in the repo settings). At level 3 a
`high` risk decision holds the merge, not the run, until the owner approves the decisions of that run."""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session

from .db import IssueRow
from .runtime.paths import PLANNER_JSON, RuntimePaths
from .config import Project
from .schemas import DEFAULT_AUTONOMY, Autonomy, Decision, DecisionHold, PlannerOutput
from .settings import get_setting, set_setting

log = logging.getLogger(__name__)

DEFAULT_PREFIX = "autonomy_default:"
APPROVED_PREFIX = "decisions_approved:"
LEVELS: tuple[int, ...] = (1, 2, 3)

def default_key(workflow_id: str) -> str:
    return f"{DEFAULT_PREFIX}{workflow_id}"


def _valid(raw: Any) -> Autonomy | None:
    return raw if raw in LEVELS and not isinstance(raw, bool) else None  # type: ignore[return-value]


def get_default(engine: Engine, workflow_id: str | None) -> Autonomy:
    """The board's default level (3 when unset)."""
    if workflow_id is None:
        return DEFAULT_AUTONOMY
    return _valid(get_setting(engine, default_key(workflow_id))) or DEFAULT_AUTONOMY


def set_default(engine: Engine, workflow_id: str, level: Autonomy) -> Autonomy:
    set_setting(engine, default_key(workflow_id), level)
    return get_default(engine, workflow_id)


def get_ticket(engine: Engine, number: int) -> Autonomy | None:
    with Session(engine) as s:
        row = s.get(IssueRow, number)
    return _valid(row.autonomy) if row is not None else None


def set_ticket(engine: Engine, number: int, level: Autonomy | None) -> bool:
    """Set (or clear, None) the ticket's own level. False when the issue is not in the cache."""
    with Session(engine) as s:
        row = s.get(IssueRow, number)
        if row is None:
            return False
        row.autonomy = level
        s.add(row)
        s.commit()
    return True


def effective(engine: Engine, number: int, workflow_id: str | None = None) -> Autonomy:
    """The level the next Planner step uses: the ticket's, else its board's default, else 3."""
    with Session(engine) as s:
        row = s.get(IssueRow, number)
    if row is not None:
        own = _valid(row.autonomy)
        if own is not None:
            return own
        workflow_id = workflow_id or row.workflow_id
    return get_default(engine, workflow_id)


# ---- the merge hold at level 3 -------------------------------------------------------------------------------


def approved_key(number: int, run_seq: int) -> str:
    return f"{APPROVED_PREFIX}{number}:{run_seq}"


def is_approved(engine: Engine, number: int, run_seq: int) -> bool:
    return bool(get_setting(engine, approved_key(number, run_seq), False))


def approve(engine: Engine, number: int, run_seq: int) -> None:
    set_setting(engine, approved_key(number, run_seq), True)


def plan_decisions(project: Project, record: Any) -> list[Decision]:
    """The decisions of the run's latest successful Planner step ([] when it has no Planner step).

    Raises OSError/ValueError when a plan exists but cannot be read: the hold must not fail open."""
    planners = [s for s in record.steps if s.role == "planner" and s.node_type == "agent" and s.status == "succeeded"]
    if not planners or not planners[-1].files.planner:
        return []
    step = max(planners, key=lambda s: s.index)
    path = RuntimePaths(project).step_dir(record.ticket, record.seq, step.id) / (step.files.planner or PLANNER_JSON)
    return PlannerOutput.model_validate_json(path.read_text(encoding="utf-8")).decisions


def high_risk(decisions: list[Decision]) -> list[Decision]:
    return [d for d in decisions if d.risk == "high"]


def hold_detail(count: int) -> str:
    noun = "high-risk decision" if count == 1 else "high-risk decisions"
    return f"Waiting for your approval of {count} {noun}"


def hold_status(project: Project, engine: Engine, number: int, run_seq: int) -> DecisionHold:
    """The high-risk decisions of the run and whether the owner approved them (for the run page and the PR card)."""
    from .runtime.runindex import RunIndex

    try:
        record = RunIndex(project, engine).load(str(number), run_seq)
    except FileNotFoundError as exc:  # no run record at all: nothing to hold (a corrupt one still holds)
        log.info("autonomy: no run record for run %s of #%s: %s", run_seq, number, exc)
        return DecisionHold(approved=is_approved(engine, number, run_seq))
    except (OSError, ValueError) as exc:
        log.warning("autonomy: could not read run %s of #%s: %s", run_seq, number, exc)
        return _unreadable(engine, number, run_seq)
    try:
        high = high_risk(plan_decisions(project, record))
    except (OSError, ValueError) as exc:
        log.warning("autonomy: could not read the decisions of run %s of #%s: %s", run_seq, number, exc)
        return _unreadable(engine, number, run_seq)
    approved = is_approved(engine, number, run_seq)
    holds = effective(engine, number) == 3 and not approved
    return DecisionHold(pending=len(high) if holds else 0, approved=approved, ids=[d.id for d in high])


def _unreadable(engine: Engine, number: int, run_seq: int) -> DecisionHold:
    """Fail closed: at level 3 an unreadable run or plan holds the merge until the owner approves."""
    approved = is_approved(engine, number, run_seq)
    return DecisionHold(pending=0, unreadable=effective(engine, number) == 3 and not approved, approved=approved)


def merge_hold(project: Project, engine: Engine, number: int, run_seq: int) -> str | None:
    """The text of the hold when this run's merge must wait for the owner's approval of its high-risk decisions
    (autonomy 3 only, and not yet approved); None = no hold."""
    if effective(engine, number) != 3:  # runs on every merge-manager tick: skip the run read at levels 1 and 2
        return None
    hold = hold_status(project, engine, number, run_seq)
    if hold.unreadable:
        return "Waiting for your approval: could not read the run's decisions"
    return hold_detail(hold.pending) if hold.pending else None


def change_note(d: Decision, choice: str, note: str = "") -> str:
    """The feedback note of a changed decision (issue #622): the Planner keeps every other decision."""
    text = (
        f"Decision change: `{d.id}` **{d.title}**. The plan chose \"{d.choice}\"; the owner chose \"{choice.strip()}\" "
        "instead. Re-plan with the new choice and keep every other decision as it is."
    )
    return text + (f"\n\n{note.strip()}" if note.strip() else "")
