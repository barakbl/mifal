"""The Challenger's weekly budget and ledger (#1212, docs/challenger.md "Budget").

No clock of its own: every function takes `now`. A paid job `reserve`s its maximum before it starts and `book`s its
real cost when it ends (or `release`s the hold when it fails). The reservation is one conditional INSERT, so two jobs
cannot pass the cap together, across threads and processes. Behind the toggle `mifal-1204-challenger`."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Engine, func, text
from sqlmodel import Session, col, select

from . import challenger_cost
from .challenges import ChallengeError, ChallengerOff, TOGGLE, enabled, refusal
from .db import ChallengeRow, ChallengeSpendRow, FactCheckRow, ScorecardRow

KINDS = ("look", "fact_check", "guess", "other")
BILLINGS = ("api", "subscription")
WEEKS = 8
BLOCKED = "budget_cap"


class BudgetRefused(ChallengeError):
    """A paid job is refused at the cap. `reason` is `budget_cap`; `message` is the `error: ... next: ...` line."""

    reason = BLOCKED


def _utc(now: datetime) -> datetime:
    return now.astimezone(timezone.utc)


def week_key(now: datetime) -> str:
    """The ISO week of `now` in UTC, e.g. `2026-W52`. A week starts on Monday 00:00 UTC."""
    y, w, _ = _utc(now).isocalendar()
    return f"{y}-W{w:02d}"


def _monday(key: str) -> datetime:
    y, w = key.split("-W")
    d = date.fromisocalendar(int(y), int(w), 1)
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def week_start(now: datetime) -> datetime:
    return _monday(week_key(now))


def week_end(now: datetime) -> datetime:
    """When the cap starts again: the next Monday 00:00 UTC."""
    return week_start(now) + timedelta(days=7)


def refused_message(spent: float, cap: float, now: datetime) -> str:
    return (
        f"error: the Challenger's weekly cap is used up (${spent:.2f} of ${cap:.2f}). "
        f"next: it starts again on {week_end(now).strftime('%A %H:%M')} UTC, or raise weekly_cap_usd in Settings"
    )


def _check(kind: str, billing: str) -> None:
    if kind not in KINDS:
        raise refusal(422, f"unknown spend kind {kind!r}", f"use one of {', '.join(KINDS)}")
    if billing not in BILLINGS:
        raise refusal(422, f"unknown billing {billing!r}", f"use one of {', '.join(BILLINGS)}")


def _gate(home: Any) -> None:
    if not enabled(home):
        raise ChallengerOff(TOGGLE)


def _sum(engine: Engine, week: str, statuses: tuple[str, ...] = ("reserved", "booked")) -> float:
    with Session(engine) as s:
        rows = s.exec(select(ChallengeSpendRow).where(
            ChallengeSpendRow.week == week, col(ChallengeSpendRow.status).in_(statuses))).all()
        return sum(r.amount for r in rows)


def spent(engine: Engine, now: datetime) -> float:
    """Booked plus held this week."""
    return _sum(engine, week_key(now))


_RESERVE = text(
    "INSERT INTO challenge_spend (at, week, amount, status, kind, challenge_id, job, billing) "
    "SELECT :at, :week, :amount, 'reserved', :kind, :cid, :job, :billing "
    "WHERE :amount <= 0 OR (SELECT COALESCE(SUM(amount), 0) FROM challenge_spend "
    "WHERE week = :week AND status IN ('reserved', 'booked')) + :amount <= :cap + 1e-9"
)


def reserve(
    engine: Engine, job: str, max_usd: float, cap_usd: float, now: datetime, *, kind: str = "other",
    challenge_id: int | None = None, billing: str = "api", home: Any = None,
) -> ChallengeSpendRow:
    """Hold `max_usd` of this week's cap for `job` before it starts. Raises BudgetRefused (reason `budget_cap`) when
    spent + held + max would pass the cap; `max_usd=0` (free work) always passes. The same `job` again returns its
    hold. ChallengerOff when the toggle is off."""
    _gate(home)
    _check(kind, billing)
    if max_usd < 0:
        raise refusal(422, "a reservation is negative", "reserve 0 or more")
    week = week_key(now)
    with Session(engine) as s:
        have = s.exec(select(ChallengeSpendRow).where(
            ChallengeSpendRow.job == job, col(ChallengeSpendRow.status).in_(("reserved", "booked")))).first()
        if have is not None:
            return have
    with engine.begin() as conn:
        res = conn.execute(_RESERVE, {
            "at": now.isoformat(), "week": week, "amount": float(max_usd), "kind": kind, "cid": challenge_id,
            "job": job, "billing": billing, "cap": float(cap_usd),
        })
        inserted = res.rowcount == 1
    if not inserted:
        raise BudgetRefused(429, refused_message(_sum(engine, week), cap_usd, now))
    with Session(engine) as s:
        return s.exec(select(ChallengeSpendRow).where(
            ChallengeSpendRow.job == job, ChallengeSpendRow.status == "reserved")).one()


def book(
    engine: Engine, job: str, actual_usd: float, now: datetime, *, challenge_id: int | None = None,
    billing: str | None = None, home: Any = None,
) -> ChallengeSpendRow:
    """Turn the hold of `job` into the real cost (never above the held maximum). The row stays in the week it was
    reserved in. 404 when the job holds nothing."""
    _gate(home)
    if billing is not None:
        _check("other", billing)
    with Session(engine) as s:
        row = s.exec(select(ChallengeSpendRow).where(
            ChallengeSpendRow.job == job, ChallengeSpendRow.status == "reserved")).first()
        if row is None:
            raise refusal(404, f"job {job!r} holds no reservation", "reserve before the job starts")
        row.amount = max(0.0, min(float(actual_usd), row.amount))
        row.status = "booked"
        row.at = now.isoformat()
        if challenge_id is not None:
            row.challenge_id = challenge_id
        if billing is not None:
            row.billing = billing
        s.add(row)
        s.commit()
        s.refresh(row)
        return row


def release(engine: Engine, job: str, home: Any = None) -> bool:
    """Drop the hold of a job that failed or was cancelled. True when there was one."""
    _gate(home)
    with Session(engine) as s:
        row = s.exec(select(ChallengeSpendRow).where(
            ChallengeSpendRow.job == job, ChallengeSpendRow.status == "reserved")).first()
        if row is None:
            return False
        row.status = "released"
        s.add(row)
        s.commit()
        return True


def history(engine: Engine, now: datetime, weeks: int = WEEKS) -> list[dict[str, Any]]:
    """The last `weeks` weeks, oldest first, this week last; weeks with no spend are there with 0."""
    this = week_start(now)
    out = []
    for i in range(weeks - 1, -1, -1):
        start = this - timedelta(days=7 * i)
        key = week_key(start)
        out.append({"week": key, "starts_at": start.isoformat(), "spent_usd": round(_sum(engine, key), 6)})
    return out


LEDGER_LIMIT = 100


def kinds_view(engine: Engine, rows: list[ChallengeSpendRow], total: float, now: datetime) -> list[dict[str, Any]]:
    """#1312 D20: the By kind table: count, share of the week's spend and spent, paid kinds first and the free work after
    them (fact check runs and scorecards made this week cost nothing, they are still work)."""
    out: list[dict[str, Any]] = []
    for kind in KINDS:
        mine = [r for r in rows if r.kind == kind]
        if not mine:
            continue
        spent = sum(r.amount for r in mine)
        out.append({"kind": kind, "count": len(mine), "spent_usd": round(spent, 6), "share": round(spent / total, 4) if total > 0 else 0.0, "free": False})
    start = week_start(now)
    with Session(engine) as s:
        n_runs = s.exec(select(func.count()).select_from(FactCheckRow).where(
            col(FactCheckRow.last_at) >= start.strftime("%Y-%m-%dT%H:%M:%S"))).one()
        n_cards = s.exec(select(func.count()).select_from(ScorecardRow).where(
            col(ScorecardRow.built_at) >= start)).one()
    for kind, n in (("fact_check_runs", n_runs), ("scorecards", n_cards)):
        if n:
            out.append({"kind": kind, "count": n, "spent_usd": 0.0, "share": 0.0, "free": True})
    return out


def status(engine: Engine, cap_usd: float, now: datetime, model: str = "") -> dict[str, Any]:
    """The meter: the cap, this week's spend by kind, challenge and billing, why paid work is blocked, the history. `model` is
    the model paid work runs on (the setting); the spend rows do not record one, so every paid line shows it (#1312 D20)."""
    key = week_key(now)
    with Session(engine) as s:
        rows = list(s.exec(select(ChallengeSpendRow).where(
            ChallengeSpendRow.week == key, col(ChallengeSpendRow.status).in_(("reserved", "booked")))).all())
        titles = {c.id: c.title for c in s.exec(select(ChallengeRow)).all()}
    total = sum(r.amount for r in rows)
    by_kind = {k: 0.0 for k in KINDS}
    by_billing = {b: 0.0 for b in BILLINGS}
    by_ch: dict[int | None, float] = {}
    for r in rows:
        by_kind[r.kind] = by_kind.get(r.kind, 0.0) + r.amount
        by_billing[r.billing] = by_billing.get(r.billing, 0.0) + r.amount
        by_ch[r.challenge_id] = by_ch.get(r.challenge_id, 0.0) + r.amount
    held = sum(r.amount for r in rows if r.status == "reserved")
    blocked = None
    if total >= cap_usd - 1e-9:
        blocked = {"reason": BLOCKED, "message": refused_message(total, cap_usd, now)}
    return {
        "week": key, "week_starts_at": week_start(now).isoformat(), "resets_at": week_end(now).isoformat(),
        "cap_usd": cap_usd, "spent_usd": round(total, 6), "reserved_usd": round(held, 6),
        "remaining_usd": round(max(0.0, cap_usd - total), 6),
        "by_kind": {k: round(v, 6) for k, v in by_kind.items()},
        "by_challenge": [
            {"challenge_id": cid, "title": titles.get(cid, "") if cid is not None else "", "spent_usd": round(v, 6)}
            for cid, v in sorted(by_ch.items(), key=lambda kv: -kv[1])
        ],
        "by_billing": {k: round(v, 6) for k, v in by_billing.items()},
        "kinds": kinds_view(engine, rows, total, now),
        "blocked": blocked, "weeks": history(engine, now), "cost_estimates": challenger_cost.budget_line(engine),
        "ledger": [
            {"at": r.at, "kind": r.kind, "status": r.status, "billing": r.billing, "amount_usd": round(r.amount, 6),
             "challenge_id": r.challenge_id, "title": titles.get(r.challenge_id, "") if r.challenge_id is not None else "",
             "model": model}
            for r in sorted(rows, key=lambda r: (r.at, r.id or 0), reverse=True)[:LEDGER_LIMIT]
        ],
    }
