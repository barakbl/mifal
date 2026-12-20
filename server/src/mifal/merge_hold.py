"""Why a PR waits for the owner (issue #1186): the merge stage's reason, the run that replaced the PR's head, that
run's review and CI result, and the PRs stacked behind it. One place for the attention item, the manager's brief and
the inbox line, so they never differ and never guess a cause."""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from . import merge_manager as mm
from .db import IssueRow
from .config import Project
from .runtime.runindex import RunIndex

log = logging.getLogger("mifal.merge_hold")


@dataclass
class HoldFacts:
    #: the stage's summary, else the stored outcome's detail ("" when neither is known)
    reason: str = ""
    replaced_pr: int | None = None
    old_head: str = ""
    new_head: str = ""
    replaced_by_run: int | None = None
    reviews_approved: int = 0
    reviews_total: int = 0
    ci_passed: bool = False
    #: open issues whose PRs are stacked after this one
    stacked: list[int] = field(default_factory=list)
    #: the PR was replaced by a run whose own reviews all approved and whose CI passed on the new head
    recommend_mark: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Any) -> HoldFacts | None:
        if not isinstance(data, dict):
            return None
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        try:
            return cls(**known)
        except TypeError:
            return None


def _short(sha: str) -> str:
    return sha[:7]


def _reviews(project: Project, engine: Engine, number: int, run_seq: int) -> tuple[int, int]:
    """(approved, total) of the run's reviewers: the latest step of each reviewer node."""
    steps = RunIndex(project, engine).load(str(number), run_seq).steps
    latest: dict[str, Any] = {}
    for s in steps:
        if s.role == "reviewer" and (s.node_id not in latest or s.index > latest[s.node_id].index):
            latest[s.node_id] = s
    approved = sum(
        1 for s in latest.values()
        if (s.status == "succeeded" and s.verdict == "approve") or (s.status == "skipped" and s.approved_round is not None)
    )
    return approved, len(latest)


def _stacked(project: Project, engine: Engine, number: int) -> list[int]:
    rows = RunIndex(project, engine).stacked_on(number)
    numbers = [int(r.ticket) for r in rows if r.ticket.isdigit()]
    if not numbers:
        return []
    with Session(engine) as s:
        open_ = {i.number for i in s.exec(select(IssueRow).where(col(IssueRow.number).in_(numbers), IssueRow.state == "open")).all()}
    return [n for n in numbers if n in open_]


def hold_facts(
    project: Project | None, engine: Engine, number: int, run_seq: int, pr: int | None,
    stage: dict[str, Any] | None, outcome_detail: str = "",
) -> HoldFacts:
    """Everything known about a PR the merge manager holds. Never raises: what cannot be read is left out."""
    facts = HoldFacts()
    failed = stage is not None and stage.get("status") == "failed"
    summary = (stage or {}).get("summary") if failed else None
    facts.reason = (summary if isinstance(summary, str) and summary.strip() else outcome_detail or "").strip()
    if project is None:
        return facts
    try:
        facts.stacked = _stacked(project, engine, number)
    except Exception:  # noqa: BLE001 - a read that fails leaves the line out
        log.exception("merge hold: could not read the PRs stacked behind #%s", number)
    try:
        note, by = mm.replaced_head(project, engine, number, run_seq, pr)
    except Exception:  # noqa: BLE001
        log.exception("merge hold: could not read whether #%s was replaced", number)
        return facts
    if note is None or note is mm.UNREADABLE:
        return facts
    facts.replaced_pr, facts.old_head, facts.new_head = note.pr, note.old_head, note.new_head or ""
    facts.replaced_by_run = by
    try:
        facts.reviews_approved, facts.reviews_total = _reviews(project, engine, number, by)
        facts.ci_passed = bool(facts.new_head) and mm.ci_passed_on(project, engine, number, by, facts.new_head)
    except Exception:  # noqa: BLE001 - the replacing run's record is unreadable: no recommendation
        log.exception("merge hold: could not read run %s of #%s", by, number)
        return facts
    facts.recommend_mark = (
        facts.reviews_total > 0 and facts.reviews_approved == facts.reviews_total and facts.ci_passed
    )
    return facts


def stacked_text(stacked: list[int]) -> str:
    if not stacked:
        return ""
    return " ".join(f"#{n}" for n in stacked[:5]) + (" waits behind it." if len(stacked) == 1 else " wait behind it.")


def text(facts: HoldFacts, fallback: str) -> str:
    """The one-line reason shown to the owner; `fallback` (the generic wording) only when nothing more is known."""
    parts: list[str] = []
    if facts.replaced_pr is not None and facts.replaced_by_run is not None:
        head = f"PR #{facts.replaced_pr} was replaced by run {facts.replaced_by_run}"
        if facts.old_head and facts.new_head:
            head += f" (its head {_short(facts.old_head)} is not in {_short(facts.new_head)})"
        if facts.reviews_total > 0:
            who = f"run {facts.replaced_by_run}'s {facts.reviews_total} review{'s' if facts.reviews_total != 1 else ''}"
            if facts.reviews_approved == facts.reviews_total:
                head += f"; {who} approved"
            else:
                head += f"; {facts.reviews_approved} of {who} approved"
            head += " and CI passed" if facts.ci_passed else "; CI has not passed on the new head"
        elif facts.ci_passed:
            head += "; CI passed"
        parts.append(head.strip() + ".")
    elif facts.reason:
        parts.append(facts.reason if facts.reason.endswith((".", "!", "?")) else facts.reason + ".")
    else:
        parts.append(fallback)
    stacked = stacked_text(facts.stacked)
    if stacked:
        parts.append(stacked)
    return " ".join(parts)


def facts_for(project: Project | None, engine: Engine, number: int, run_seq: int) -> HoldFacts:
    """`hold_facts` from the stored stage and outcome of the task (the board manager reads it without a `MergeView`)."""
    stage = mm.stage_records(engine).get(number)
    outcome = mm.outcome_details(engine).get(number) or {}
    if stage is not None and isinstance(stage.get("run_seq"), int) and stage["run_seq"] != run_seq:
        stage = None  # the stage belongs to another run
    pr = (stage or {}).get("pr") or outcome.get("pr") or None
    return hold_facts(project, engine, number, run_seq, pr if isinstance(pr, int) else None, stage,
                      str(outcome.get("detail") or ""))
