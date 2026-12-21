"""Did an applied change help? (#1219, docs/challenger.md "Did it help?")

On apply, code stores the expected effect: one number (a dashboard number of #1214, or a count of the card's kind), the
direction, the size and the window in days, with the baseline over the window before. When the window ends the sweep
compares the number with the baseline and closes the challenge `worked` or `did_not_work`; a change that did not work
is offered for Undo (an Inbox item). Also: the markers for the dashboard lines and the Challenger's own score.

No FastAPI. Every writer takes `now`; `measure` is the only reader of runs and it is handed to the sweep, so a test
brings its own numbers and its own clock. A period with too few merged tickets is "no data": nothing is guessed, the
effect stays `pending` and the next sweep looks again."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from . import challenge_ledger, challenges
from .challenger_numbers import _gather, _period
from .db import ChallengeCaseRow, ChallengeEffectRow, ChallengeEventRow, ChallengeFollowupRow, ChallengeRow, SuggestionRow

log = logging.getLogger("mifal.challenge_effects")

DEFAULT_WINDOW_DAYS = 14


@dataclass(frozen=True)
class Expectation:
    metric: str  # rework_share | cost_per_ticket_usd | cases
    direction: str  # down | up
    size: float  # relative change
    window_days: int = DEFAULT_WINDOW_DAYS


#: picked per kind by code, not by the agent. A kind with no entry counts its own cases.
EXPECTED: dict[str, Expectation] = {
    "R1": Expectation("rework_share", "down", 0.15),
    # "review cost per run": the scorecards keep no review cost, so v1 reads the cost per merged ticket (#1214)
    "S1": Expectation("cost_per_ticket_usd", "down", 0.15),
}
FALLBACK = Expectation("cases", "down", 0.5)
LABELS = {"rework_share": "the rework share", "cost_per_ticket_usd": "the cost per ticket", "cases": "the cases of this kind"}

Measure = Callable[[str, str, datetime, datetime], tuple[float | None, int]]
"""(metric, kind, lo, hi) -> (value or None for "no data", how many it rests on)."""


def expectation_of(kind: str) -> Expectation:
    return EXPECTED.get(kind, FALLBACK)


def describe(exp: Expectation) -> str:
    """The sentence on the card: "the rework share down 15% within 14 days"."""
    pct = f"{round(exp.size * 100):g}%"
    return f"{LABELS.get(exp.metric, exp.metric)} {exp.direction} {pct} within {exp.window_days} days"


def _dt(text: str) -> datetime:
    return datetime.fromisoformat(text)


def measure(ctx: Any, metric: str, kind: str, lo: datetime, hi: datetime) -> tuple[float | None, int]:
    """The number over [lo, hi): the dashboard's own code (#1214), so the effect and the dashboard agree. `ctx` needs
    `.project` and `.engine`."""
    if metric == "cases":
        with Session(ctx.engine) as s:
            n = sum(1 for c in s.exec(select(ChallengeCaseRow).where(ChallengeCaseRow.kind == kind)).all()
                    if lo.isoformat() <= c.at < hi.isoformat())
        return float(n), n
    period = _period(_gather(ctx, lo, hi), None, lo, hi)
    if period.state != "ok":
        return None, period.merged_tickets
    value = getattr(period, metric, None)
    return (float(value) if value is not None else None), period.merged_tickets


def new_effect(row: ChallengeRow, now: datetime, baseline: tuple[float | None, int]) -> ChallengeEffectRow:
    exp = expectation_of(row.kind)
    return ChallengeEffectRow(
        challenge_id=row.id or 0, metric=exp.metric, direction=exp.direction, size=exp.size,
        window_days=exp.window_days, baseline=baseline[0], baseline_n=baseline[1], applied_at=now.isoformat(),
        due_at=(now + timedelta(days=exp.window_days)).isoformat(), text=describe(exp),
    )


def baseline_of(ctx: Any, row: ChallengeRow, now: datetime) -> tuple[float | None, int]:
    """The number over the window before `now`. A broken read is "no data", never a made-up number."""
    exp = expectation_of(row.kind)
    try:
        return measure(ctx, exp.metric, row.kind, now - timedelta(days=exp.window_days), now)
    except Exception:  # noqa: BLE001 - the apply must go through; the sweep takes the baseline again
        log.exception("no baseline for challenge %s", row.id)
        return None, 0


def reached(eff: ChallengeEffectRow, after: float) -> bool:
    """Did `after` move from the baseline in the direction, by the size or more?"""
    base = eff.baseline or 0.0
    if base == 0:  # nothing to reduce: 0 -> 0 is no improvement; "up" needs a real rise
        return eff.direction == "up" and after > 0
    return after <= base * (1 - eff.size) if eff.direction == "down" else after >= base * (1 + eff.size)


def sweep(engine: Engine, measure_fn: Measure, now: datetime) -> list[int]:
    """Settle every effect whose window has ended. Returns the challenge ids it settled. Idempotent: a settled effect is
    not looked at again. The caller checks the toggle."""
    with Session(engine) as s:
        due = [e for e in s.exec(select(ChallengeEffectRow).where(ChallengeEffectRow.status == "pending")).all()
               if _dt(e.due_at) <= now]
    done: list[int] = []
    for eff in due:
        try:
            if _settle(engine, eff.id or 0, measure_fn, now):
                done.append(eff.challenge_id)
        except Exception:  # noqa: BLE001 - one broken effect must not stop the others; the next sweep tries again
            log.exception("could not settle the effect of challenge %s", eff.challenge_id)
    return done


def _settle(engine: Engine, effect_id: int, measure_fn: Measure, now: datetime) -> bool:
    with Session(engine) as s:
        eff = s.get(ChallengeEffectRow, effect_id)
        row = s.get(ChallengeRow, eff.challenge_id) if eff is not None else None
        if eff is None or row is None or eff.status != "pending":
            return False
        if s.exec(select(ChallengeFollowupRow).where(  # a fix ticket is still open: the follow-through decides (#1218)
                ChallengeFollowupRow.challenge_id == eff.challenge_id, col(ChallengeFollowupRow.settled_at).is_(None))).first():
            return False
        if row.state != "applied":  # closed some other way (e.g. by the follow-through): nothing left to measure
            return False
        applied, due = _dt(eff.applied_at), _dt(eff.due_at)
        if eff.baseline is None:  # not enough data on apply: look again, the past may have filled in
            eff.baseline, eff.baseline_n = measure_fn(eff.metric, row.kind, applied - timedelta(days=eff.window_days), applied)
        after, n = measure_fn(eff.metric, row.kind, applied, due)
        eff.checked_at = now.isoformat()
        if eff.baseline is None or after is None:
            s.add(eff)
            s.commit()
            return False  # no data: stays pending, nothing guessed
        eff.result, eff.result_n = after, n
        outcome = "worked" if reached(eff, after) else "did_not_work"
        eff.status = outcome
        if outcome == "did_not_work":
            eff.undo_offered_at = now.isoformat()
        s.add(eff)
        if row.state == "applied":  # an owner's Undo keeps its ledger outcome (close_in settles the ledger)
            challenges.close_in(s, row, outcome, now, "challenger", f"{eff.text}: {_fmt(eff.baseline)} -> {_fmt(after)}")
        s.commit()
        return True


def _fmt(value: float | None) -> str:
    return "no data" if value is None else f"{value:g}"


def get(engine: Engine, challenge_id: int) -> ChallengeEffectRow | None:
    with Session(engine) as s:
        return s.exec(select(ChallengeEffectRow).where(ChallengeEffectRow.challenge_id == challenge_id)).first()


def undo(engine: Engine, challenge_id: int, now: datetime, who: str) -> ChallengeEffectRow:
    """The owner takes an applied change back (the offer after `did_not_work`, or any applied change). This records it,
    the event and the score; reversing an own action is #1217. ChallengeError 404 / 409."""
    with Session(engine) as s:
        eff = s.exec(select(ChallengeEffectRow).where(ChallengeEffectRow.challenge_id == challenge_id)).first()
        if eff is None:
            raise challenges.refusal(404, f"challenge {challenge_id} has no applied change", f"mifal challenger show {challenge_id}")
        if eff.undone_at is not None:
            raise challenges.refusal(409, f"challenge {challenge_id} was already undone", "nothing to do")
        eff.undone_at = now.isoformat()
        eff.undone_by = who
        s.add(eff)
        s.add(ChallengeEventRow(challenge_id=challenge_id, at=now.isoformat(), kind="undone", who=who, why="undone",
                                from_state=None, to_state=None, data_json="{}"))
        challenge_ledger.undone(s, challenge_id, now, "undone by the owner")
        s.commit()
        s.refresh(eff)
        return eff


def offered(engine: Engine) -> list[tuple[ChallengeEffectRow, ChallengeRow]]:
    """Changes that did not work and wait for the owner's Undo."""
    with Session(engine) as s:
        out = []
        for eff in s.exec(select(ChallengeEffectRow).where(
                ChallengeEffectRow.status == "did_not_work", col(ChallengeEffectRow.undo_offered_at).is_not(None),
                col(ChallengeEffectRow.undone_at).is_(None)).order_by(col(ChallengeEffectRow.id))).all():
            row = s.get(ChallengeRow, eff.challenge_id)
            if row is not None:
                out.append((eff, row))
        return out


def markers(engine: Engine, since: datetime | None = None) -> list[dict[str, Any]]:
    """Applied challenges with their date and title, oldest first (for the dashboard lines)."""
    with Session(engine) as s:
        out = []
        for eff in s.exec(select(ChallengeEffectRow).order_by(col(ChallengeEffectRow.applied_at),
                                                             col(ChallengeEffectRow.id))).all():
            if since is not None and _dt(eff.applied_at) < since:
                continue
            row = s.get(ChallengeRow, eff.challenge_id)
            if row is None:
                continue
            out.append({
                "challenge_id": row.id, "kind": row.kind, "title": row.title, "applied_at": eff.applied_at,
                "status": eff.status, "outcome": row.outcome, "metric": eff.metric, "direction": eff.direction,
                "undone": eff.undone_at is not None,
            })
        return out


def effect_dict(eff: ChallengeEffectRow | None) -> dict[str, Any] | None:
    if eff is None:
        return None
    return {
        "text": eff.text, "metric": eff.metric, "direction": eff.direction, "size": eff.size,
        "window_days": eff.window_days, "applied_at": eff.applied_at, "due_at": eff.due_at, "status": eff.status,
        "baseline": eff.baseline, "baseline_n": eff.baseline_n, "result": eff.result, "result_n": eff.result_n,
        "checked_at": eff.checked_at, "undo_offered_at": eff.undo_offered_at, "undone_at": eff.undone_at,
    }


def score(engine: Engine, days: int, now: datetime) -> dict[str, Any]:
    """The Challenger's own record over the cards opened in the last `days` days. The hit rate is the applied changes that
    worked, of those that settled (the manager's scoreboard code, `ledger._rate`)."""
    from .runtime.manager import ledger

    since = (now - timedelta(days=days)).isoformat()
    with Session(engine) as s:
        rows = [r for r in s.exec(select(ChallengeRow)).all() if r.created_at >= since]
        ids = {r.id for r in rows}
        reached_call = {e.challenge_id for e in s.exec(select(ChallengeEventRow).where(
            ChallengeEventRow.kind == "state", ChallengeEventRow.to_state == "your_call")).all()}
        applied = {e.challenge_id for e in s.exec(select(ChallengeEventRow).where(
            ChallengeEventRow.kind == "state", ChallengeEventRow.to_state == "applied")).all()}
        undone = {e.challenge_id for e in s.exec(select(ChallengeEffectRow).where(
            col(ChallengeEffectRow.undone_at).is_not(None))).all()}
        led = [r for r in s.exec(select(SuggestionRow).where(
            SuggestionRow.role == challenge_ledger.ROLE, SuggestionRow.at >= since)).all()
            if r.applied_at is not None and r.outcome in ledger.SETTLED_APPLIED]
    kinds = {r.id: r for r in rows}
    accepted = ids & applied
    r = ledger._rate(len(led), sum(1 for x in led if x.outcome == "worked"))  # noqa: SLF001
    return {
        "days": days, "opened": len(rows), "proven": len(ids & reached_call),
        "not_proven": sum(1 for x in rows if x.outcome == "not_proven"), "accepted": len(accepted),
        "dismissed": sum(1 for x in rows if x.outcome == "dismissed"),
        "own_actions": sum(1 for i in accepted if kinds[i].proposal_kind == "own_action"),
        "undone": len(ids & undone), "hit_rate": r,
    }
