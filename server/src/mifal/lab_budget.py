"""The Lab's money ledger and its jobs (#1386, docs/lab.md "Budget"). Like `challenge_budget.py`, with the experiment's own
`budget_usd` as the limit.

A job `begin_job`s: ONE conditional INSERT holds its maximum, and only when a row went in does the job turn `running`, in
the same transaction, so two jobs cannot pass the limit together (across threads and processes) and a crash cannot leave
a hold without a running job. `finish_job` / `fail_job` book the real cost, `give_back` releases the hold and puts the job
back to `open`. No clock of its own: every function takes `now`. No toggle here: the loop that calls it checks that."""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import Engine, text
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlmodel import Session, col, func, select

from .db import LabExperimentRow, LabJobRow, LabSpendRow

if TYPE_CHECKING:
    from .lab_runner import JobSpec

BILLINGS = ("api", "subscription")
JOB_STATUSES = ("open", "running", "done", "failed")
EPS = 1e-9


def _check_billing(billing: str) -> str:
    if billing not in BILLINGS:
        raise ValueError(f"unknown billing {billing!r}; use one of {', '.join(BILLINGS)}")
    return billing


# the reservation: one statement, so SQLite's write lock makes it atomic. It goes in only when the job is open, holds nothing
# yet, its experiment is running and the held + booked money plus the job's maximum stays within the experiment's budget.
_RESERVE = text(
    "INSERT INTO lab_spend (at, experiment_id, job_id, status, amount, billing) "
    "SELECT :at, j.experiment_id, j.id, 'reserved', j.max_usd, :billing "
    "FROM lab_jobs j JOIN lab_experiments e ON e.id = j.experiment_id "
    "WHERE j.id = :job AND j.status = 'open' AND e.state = 'running' "
    "AND NOT EXISTS (SELECT 1 FROM lab_spend h WHERE h.job_id = j.id AND h.status = 'reserved') "
    "AND (SELECT COALESCE(SUM(s.amount), 0) FROM lab_spend s WHERE s.experiment_id = j.experiment_id "
    "AND s.status IN ('reserved', 'booked')) + j.max_usd <= COALESCE(e.budget_usd, 0) + 1e-9"
)


def begin_job(engine: Engine, job_id: int, billing: str, now: datetime) -> bool:
    """Hold the job's maximum and turn it `running`, in one transaction. False when it does not fit the budget, the job is
    not open, it already holds a reservation or its experiment is not running. Nothing changes then."""
    _check_billing(billing)
    at = now.isoformat()
    with engine.begin() as conn:
        res = conn.execute(_RESERVE, {"at": at, "billing": billing, "job": job_id})
        if res.rowcount != 1:
            return False
        conn.execute(
            text("UPDATE lab_jobs SET status = 'running', attempts = attempts + 1, started = :at, finished = NULL WHERE id = :job"),
            {"at": at, "job": job_id})
        return True


def _held(s: Session, job_id: int) -> LabSpendRow | None:
    return s.exec(select(LabSpendRow).where(LabSpendRow.job_id == job_id, LabSpendRow.status == "reserved")).first()


def _close(
    engine: Engine, job_id: int, now: datetime, *, status: str, cost: float | None, billing: str | None,
    result: Any = None, error: str = "",
) -> bool:
    """The hold of `job_id` becomes the real cost (`cost` None: the whole maximum, the cost is unknown) and the job ends."""
    if billing is not None:
        _check_billing(billing)
    with Session(engine) as s:
        job = s.get(LabJobRow, job_id)
        held = _held(s, job_id)
        if job is None or held is None or job.status != "running":
            return False
        held.status = "booked"
        held.at = now.isoformat()
        if cost is not None:
            held.amount = max(0.0, float(cost))  # a real cost above the maximum is booked in full: the ledger shows what was spent
        if billing is not None:
            held.billing = billing
        job.status = status
        job.cost_usd = held.amount
        job.billing = held.billing
        job.finished = now.isoformat()
        job.error = error
        if status == "done":
            job.result_json = json.dumps(result, ensure_ascii=False)
        s.add(held)
        s.add(job)
        s.commit()
        return True


def finish_job(engine: Engine, job_id: int, result: Any, cost: float, billing: str, now: datetime) -> bool:
    """The job ended well: book its real cost, keep its result. False when it was not running with a hold (nothing changes)."""
    return _close(engine, job_id, now, status="done", cost=cost, billing=billing, result=result)


def fail_job(engine: Engine, job_id: int, error: str, cost: float | None, billing: str | None, now: datetime) -> bool:
    """The job ended with an error and is not run again by itself. `cost` None books the whole maximum."""
    return _close(engine, job_id, now, status="failed", cost=cost, billing=billing, error=error)


def give_back(engine: Engine, job_id: int, now: datetime, spent: float = 0.0, billing: str | None = None) -> bool:
    """The job was cut off (a stop, a shutdown, the usage limit): release the hold and put the job back to `open`. A cost the
    runner already reported stays in the ledger as a `booked` line of its own. False when there was nothing to give back."""
    if billing is not None:
        _check_billing(billing)
    with Session(engine) as s:
        job = s.get(LabJobRow, job_id)
        held = _held(s, job_id)
        if job is None or held is None:
            return False
        held.status = "released"
        held.at = now.isoformat()
        if spent > 0:
            s.add(LabSpendRow(
                at=now.isoformat(), experiment_id=held.experiment_id, job_id=job_id, status="booked", amount=float(spent),
                billing=billing or held.billing))
        if job.status == "running":
            job.status = "open"
        s.add(held)
        s.add(job)
        s.commit()
        return True


def resize_job(engine: Engine, job_id: int, max_usd: float) -> bool:
    """An open job that was given back asks for what is left now (#1464): its maximum changes, and nothing else. False when the job
    is not open (a running job holds its maximum)."""
    with Session(engine) as s:
        job = s.get(LabJobRow, job_id)
        if job is None or job.status != "open":
            return False
        job.max_usd = float(max_usd)
        s.add(job)
        s.commit()
        return True


def drop_job(engine: Engine, job_id: int, result: Any, now: datetime) -> bool:
    """An open job that must not run again (nothing left to pay it with) is `done` with `result`, at no cost, so that the
    experiment concludes (#1464). False when the job is not open."""
    with Session(engine) as s:
        job = s.get(LabJobRow, job_id)
        if job is None or job.status != "open":
            return False
        job.status, job.result_json, job.finished, job.cost_usd = "done", json.dumps(result, ensure_ascii=False), now.isoformat(), 0.0
        s.add(job)
        s.commit()
        return True


def book_extra(engine: Engine, experiment_id: int, job_id: int, usd: float, billing: str, now: datetime) -> None:
    """Book money a killed process spent that no job closed (an estimate), as a `booked` line of its own (#1464)."""
    _check_billing(billing)
    if usd <= 0:
        return
    with Session(engine) as s:
        s.add(LabSpendRow(at=now.isoformat(), experiment_id=experiment_id, job_id=job_id, status="booked", amount=float(usd), billing=billing))
        s.commit()


def recover(engine: Engine, now: datetime) -> list[int]:
    """After a start: every job a killed process left `running` goes back to `open` with its hold released. Returns their
    ids. A finished job is never touched, so it never runs twice."""
    with Session(engine) as s:
        ids = [j.id for j in s.exec(select(LabJobRow).where(LabJobRow.status == "running")).all() if j.id is not None]
        stale = [h.job_id for h in s.exec(select(LabSpendRow).where(LabSpendRow.status == "reserved")).all()]
    out = []
    for job_id in dict.fromkeys([*ids, *stale]):
        if give_back(engine, job_id, now):
            out.append(job_id)
    return out


def add_jobs(engine: Engine, experiment_id: int, jobs: Iterable[JobSpec], now: datetime) -> int:
    """Plan jobs. A key that exists already is ignored (a done job is never planned again). Returns how many were added."""
    added = 0
    with engine.begin() as conn:
        for j in jobs:
            stmt = sqlite_insert(LabJobRow.__table__).values(  # type: ignore[attr-defined]
                experiment_id=experiment_id, key=j.key, title=j.title, payload_json=json.dumps(j.payload, ensure_ascii=False),
                max_usd=float(j.max_usd), status="open", attempts=0, created=now.isoformat(), result_json="null", error="",
            ).prefix_with("OR IGNORE")
            added += conn.execute(stmt).rowcount
    return added


def jobs_of(engine: Engine, experiment_id: int) -> list[LabJobRow]:
    with Session(engine) as s:
        return list(s.exec(select(LabJobRow).where(LabJobRow.experiment_id == experiment_id).order_by(col(LabJobRow.id))).all())


def next_open(engine: Engine, experiment_id: int) -> LabJobRow | None:
    """The first job still open: one cheap read."""
    with Session(engine) as s:
        return s.exec(select(LabJobRow).where(LabJobRow.experiment_id == experiment_id, LabJobRow.status == "open")
                      .order_by(col(LabJobRow.id)).limit(1)).first()


def get_job(engine: Engine, job_id: int) -> LabJobRow | None:
    with Session(engine) as s:
        return s.get(LabJobRow, job_id)


def in_flight(engine: Engine) -> list[LabJobRow]:
    """The jobs running now, in any experiment of this database."""
    with Session(engine) as s:
        return list(s.exec(select(LabJobRow).where(LabJobRow.status == "running")).all())


def money(engine: Engine, experiment_id: int) -> tuple[float, float, dict[str, float]]:
    """(booked, held, booked by billing) of an experiment."""
    with Session(engine) as s:
        rows = s.exec(select(LabSpendRow).where(
            LabSpendRow.experiment_id == experiment_id, col(LabSpendRow.status).in_(("reserved", "booked")))).all()
    by = {b: 0.0 for b in BILLINGS}
    held = 0.0
    for r in rows:
        if r.status == "booked":
            by[r.billing] = by.get(r.billing, 0.0) + r.amount
        else:
            held += r.amount
    return sum(by.values()), held, by


def spent_by(engine: Engine, ids: Iterable[int]) -> dict[int, float]:
    """The money booked per experiment, in one query (the list page shows it on every row). Money held by a running job is
    not in it; an experiment with nothing booked is missing from the answer."""
    wanted = list(ids)
    if not wanted:
        return {}
    with Session(engine) as s:
        rows = s.exec(select(LabSpendRow.experiment_id, func.sum(LabSpendRow.amount)).where(
            col(LabSpendRow.experiment_id).in_(wanted), LabSpendRow.status == "booked").group_by(LabSpendRow.experiment_id)).all()
    return {int(i): _r(float(total or 0.0)) for i, total in rows}


def left(engine: Engine, row: LabExperimentRow) -> float:
    spent, held, _ = money(engine, row.id or 0)
    return max(0.0, (row.budget_usd or 0.0) - spent - held)


def _r(v: float) -> float:
    return round(v, 6)


def summary(engine: Engine, row: LabExperimentRow) -> dict[str, Any]:
    """The `budget` and `jobs` objects of the contract (docs/api/1386-lab-budget). `budget` is None while there is no budget."""
    spent, held, by = money(engine, row.id or 0)
    budget = None
    if row.budget_usd is not None:
        budget = {
            "limit_usd": row.budget_usd, "spent_usd": _r(spent), "held_usd": _r(held),
            "left_usd": _r(max(0.0, row.budget_usd - spent - held)), "by_billing": {b: _r(v) for b, v in by.items()},
        }
    jobs = jobs_of(engine, row.id or 0)
    return {"budget": budget, "jobs": {
        **{st: sum(1 for j in jobs if j.status == st) for st in JOB_STATUSES},
        "items": [
            {"key": j.key, "title": j.title, "status": j.status, "max_usd": j.max_usd, "cost_usd": j.cost_usd, "billing": j.billing,
             "error": j.error, "attempts": j.attempts}
            for j in jobs
        ],
    }}
