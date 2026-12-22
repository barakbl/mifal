"""The merge manager's state in the repo database: review marks, merge stages, outcomes, CI recovery, notices.

Every table is keyed by the ticket, and by the run and the commit where the data belongs to one (`db/merge.py`). This is
the only module that reads or writes them. Each write is one row (an upsert, or a delete and insert in one
transaction), so two merge stages writing at the same time never overwrite each other's rows.

A task's second run starts clean by construction: an outcome carries the run it was decided in, and `merge_states`
shows only the outcomes of the task's current run (a `merged` one stays). A review mark carries the commit it was given
on, and a CI recovery row is keyed by the head commit.

Until #247 the same data lived in five JSON blobs of the `settings` table. `migrate_blobs` copies them into the
tables once at start-up, after writing a JSON backup (docs/merge-stage.md says how to restore it)."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, delete, func, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import aliased
from sqlmodel import Session, col, select

from .db import CiRecoveryRow, MergeMarkRow, MergeNoticeRow, MergeOutcomeRow, MergeStageRow, RunRow, SettingRow
from .util import atomic_write

log = logging.getLogger("mifal.merge")

#: the `settings` keys the merge state lived in before #247; only the migration and the docs name them
LEGACY_KEYS = ("merge_reviewed", "merge_state", "merge_stage", "merge_sha_notified", "ci_recovery")
BACKUP_PREFIX = "merge-state-backup-"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _upsert(session: Session, model: Any, values: dict[str, Any], keys: tuple[str, ...]) -> None:
    stmt = sqlite_insert(model).values(**values)
    rest = {k: stmt.excluded[k] for k in values if k not in keys}
    stmt = stmt.on_conflict_do_update(index_elements=list(keys), set_=rest) if rest else stmt.on_conflict_do_nothing()
    session.exec(stmt)  # type: ignore[call-overload]


def _current_runs(session: Session, numbers: Iterable[int] | None = None) -> dict[int, int]:
    """Ticket -> the seq of its latest run (a rerun of the reviews does not count)."""
    q = select(RunRow.ticket, func.max(RunRow.seq)).where(col(RunRow.kind) != "review").group_by(RunRow.ticket)
    if numbers is not None:
        q = q.where(col(RunRow.ticket).in_([str(n) for n in numbers]))
    return {int(t): int(seq) for t, seq in session.exec(q).all() if str(t).isdigit() and seq is not None}


# ---- review marks --------------------------------------------------------------------------------


def review_marks(engine: Engine) -> dict[int, dict[str, Any]]:
    """Ticket -> {"pr", "sha", "run"}: the mark the task has (it has one at most)."""
    with Session(engine) as s:
        rows = list(s.exec(select(MergeMarkRow).order_by(col(MergeMarkRow.at))).all())
    return {r.ticket: {"pr": r.pr, "sha": r.head_sha, "run": r.run_seq} for r in rows}


def write_mark(engine: Engine, number: int, pr: int, run_seq: int, head_sha: str, who: str = "owner") -> None:
    """The task is reviewed on this commit of this PR: replaces the task's earlier mark."""
    with Session(engine) as s:
        s.exec(delete(MergeMarkRow).where(col(MergeMarkRow.ticket) == number))  # type: ignore[call-overload]
        s.add(MergeMarkRow(ticket=number, run_seq=run_seq, pr=pr, head_sha=head_sha, who=who, at=_now()))
        s.commit()


def clear_mark(engine: Engine, number: int) -> None:
    with Session(engine) as s:
        s.exec(delete(MergeMarkRow).where(col(MergeMarkRow.ticket) == number))  # type: ignore[call-overload]
        s.commit()


def move_mark(engine: Engine, number: int, pr: int, run_seq: int, new_head: str) -> None:
    """A rebase without conflict changed the head: the mark moves to the new head (docs/merge-stage.md)."""
    write_mark(engine, number, pr, run_seq, new_head, who="mifal")


# ---- outcomes ------------------------------------------------------------------------------------


def merge_states(engine: Engine) -> dict[int, str]:
    """Ticket -> the latest outcome of its current run (a `merged` one of an earlier run stays)."""
    with Session(engine) as s:
        runs = _current_runs(s)
        rows = list(s.exec(select(MergeOutcomeRow).order_by(col(MergeOutcomeRow.at))).all())
    out: dict[int, str] = {}
    for r in rows:  # oldest first: the latest wins
        if r.run_seq == runs.get(r.ticket, 0) or r.outcome == "merged":
            out[r.ticket] = r.outcome
    return out


def outcome_details(engine: Engine) -> dict[int, dict[str, Any]]:
    """Ticket -> {"outcome", "detail", "at", "pr", "run_seq"} of the same row `merge_states` reads."""
    with Session(engine) as s:
        runs = _current_runs(s)
        rows = list(s.exec(select(MergeOutcomeRow).order_by(col(MergeOutcomeRow.at))).all())
    out: dict[int, dict[str, Any]] = {}
    for r in rows:
        if r.run_seq == runs.get(r.ticket, 0) or r.outcome == "merged":
            out[r.ticket] = {"outcome": r.outcome, "detail": r.detail, "at": r.at, "pr": r.pr, "run_seq": r.run_seq}
    return out


def remember_outcomes(engine: Engine, outcomes: list[Any], head: str = "") -> None:
    """Replace the stored outcome of these tasks (`MergeOutcome`s) for the task's current run."""
    if not outcomes:
        return
    with Session(engine) as s:
        runs = _current_runs(s, [o.number for o in outcomes])
        for o in outcomes:
            _upsert(s, MergeOutcomeRow, {
                "ticket": o.number, "run_seq": runs.get(o.number, 0), "pr": o.pr or 0, "head_sha": head,
                "outcome": o.outcome, "detail": o.detail or "", "at": _now(),
            }, ("ticket", "run_seq", "pr", "head_sha"))
        s.commit()


def forget_outcome(engine: Engine, number: int) -> None:
    with Session(engine) as s:
        s.exec(delete(MergeOutcomeRow).where(col(MergeOutcomeRow.ticket) == number))  # type: ignore[call-overload]
        s.commit()


def clear_merge_state(engine: Engine, number: int) -> None:
    """A new run starts for the task: drop the card's merge state and latest stage view of the earlier PR. A merged PR
    stays merged. The stage rows and files stay as history."""
    if merge_states(engine).get(number) == "merged":
        return
    with Session(engine) as s:
        s.exec(delete(MergeOutcomeRow).where(  # type: ignore[call-overload]
            col(MergeOutcomeRow.ticket) == number, col(MergeOutcomeRow.outcome) != "merged"))
        s.commit()
    write_stage(engine, number, None)


# ---- merge stages --------------------------------------------------------------------------------


def _stage_values(number: int, record: dict[str, Any]) -> dict[str, Any]:
    n = record.get("n") if isinstance(record.get("n"), int) else 0
    run_seq = record.get("run_seq")
    pr = record.get("pr")
    return {
        "ticket": number, "n": n, "run_seq": run_seq if isinstance(run_seq, int) else 0,
        "pr": pr if isinstance(pr, int) else 0, "head": str(record.get("head") or ""),
        "status": str(record.get("status") or ""), "category": record.get("category"), "cause": record.get("cause"),
        "summary": record.get("summary"), "detail": str(record.get("detail") or ""),
        "started_at": record.get("started_at"), "finished_at": record.get("finished_at"),
        "file": f"merge/stages/{n}.json" if n else "", "shown": True, "record_json": json.dumps(record),
    }


def _latest_stage_query() -> Any:
    """The latest stage row of each task: the queued one (n 0) when there is one, else the highest n."""
    other = aliased(MergeStageRow)
    top = select(func.max(other.n)).where(other.ticket == MergeStageRow.ticket).correlate(MergeStageRow).scalar_subquery()
    return select(MergeStageRow).where((col(MergeStageRow.n) == 0) | (col(MergeStageRow.n) == top))


def stage_records(engine: Engine) -> dict[int, dict[str, Any]]:
    """Ticket -> the task's latest merge stage: {"status": running|succeeded|failed, "pr", "head" (the PR head it started
    on), "detail", "category" (conflict|tests|checks|timeout|error), "steps": [{"name", "status", "detail", "started_at",
    "finished_at"}], "started_at", "finished_at", "n" (its file `merge/stages/<n>.json`)}. A task whose latest-stage view
    was cleared has none; `stage_history` has every stage."""
    with Session(engine) as s:
        rows = list(s.exec(_latest_stage_query()).all())
    out: dict[int, dict[str, Any]] = {}
    for r in sorted(rows, key=lambda r: (r.ticket, r.n == 0, r.n)):  # a queued row (n 0) last: it wins
        if r.shown:
            out[r.ticket] = _record_of(r)
        else:
            out.pop(r.ticket, None)
    return out


def _record_of(row: MergeStageRow) -> dict[str, Any]:
    try:
        rec = json.loads(row.record_json)
    except ValueError:
        rec = None
    return rec if isinstance(rec, dict) else {"status": row.status, "pr": row.pr, "head": row.head, "detail": row.detail}


def stage_history(engine: Engine, number: int) -> list[dict[str, Any]]:
    """Every stage row of the task, oldest first (the queued one, which has no file yet, last)."""
    with Session(engine) as s:
        rows = list(s.exec(select(MergeStageRow).where(MergeStageRow.ticket == number)).all())
    return [_record_of(r) for r in sorted(rows, key=lambda r: (r.n == 0, r.n))]


def running_stage_rows(engine: Engine) -> list[tuple[int, dict[str, Any], bool]]:
    """Every stage row that says it is running, shown or not: (ticket, record, shown)."""
    with Session(engine) as s:
        rows = list(s.exec(select(MergeStageRow).where(MergeStageRow.status == "running")).all())
    return [(r.ticket, _record_of(r), r.shown) for r in rows]


def running_stages(engine: Engine) -> list[tuple[int, dict[str, Any]]]:
    """Every stage row that says it is running, shown or not."""
    return [(t, rec) for t, rec, _ in running_stage_rows(engine)]


def write_stage(engine: Engine, number: int, record: dict[str, Any] | None, shown: bool = True) -> None:
    """Save the task's stage `record` (its own row, by `n`), or with None clear the card's latest-stage view: the rows
    stay as history, the queued one (no file yet) goes."""
    with Session(engine) as s:
        if record is None:
            s.exec(delete(MergeStageRow).where(  # type: ignore[call-overload]
                col(MergeStageRow.ticket) == number, col(MergeStageRow.n) == 0))
            top = s.exec(select(func.max(MergeStageRow.n)).where(MergeStageRow.ticket == number)).first()
            if top is not None:
                s.exec(update(MergeStageRow).where(  # type: ignore[call-overload]
                    col(MergeStageRow.ticket) == number, col(MergeStageRow.n) == top).values(shown=False))
        else:
            values = {**_stage_values(number, record), "shown": shown}
            if values["n"]:
                s.exec(delete(MergeStageRow).where(  # type: ignore[call-overload]
                    col(MergeStageRow.ticket) == number, col(MergeStageRow.n) == 0))
            _upsert(s, MergeStageRow, values, ("ticket", "n"))
        s.commit()


def next_stage_number(engine: Engine, ticket: int, on_disk: int = 0) -> int:
    """One more than the highest stage of the task, in the rows and on disk."""
    with Session(engine) as s:
        top = s.exec(select(func.max(MergeStageRow.n)).where(MergeStageRow.ticket == ticket)).first()
    return max(int(top or 0), on_disk) + 1


# ---- notices and CI recovery ---------------------------------------------------------------------


def note_mismatch(engine: Engine, number: int, head: str) -> bool:
    """Record that a mismatch notice goes out for this head. True the first time (the caller posts it), False after."""
    with Session(engine) as s:
        result = s.exec(sqlite_insert(MergeNoticeRow).values(  # type: ignore[call-overload]
            ticket=number, head_sha=head, at=_now()).on_conflict_do_nothing())
        s.commit()
        return bool(result.rowcount)


def ci_state(engine: Engine, number: int, head: str) -> dict[str, Any]:
    """The CI recovery of this head: {head, rerun, feedback, failed: {test id: attempts}, commented, warned_time}."""
    with Session(engine) as s:
        row = s.get(CiRecoveryRow, (number, head))
    if row is None:
        return {"head": head, "rerun": 0, "feedback": 0, "failed": {}, "commented": False, "warned_time": False}
    try:
        failed = json.loads(row.failed_json)
    except ValueError:
        failed = {}
    return {"head": head, "rerun": row.rerun, "feedback": row.feedback, "failed": failed if isinstance(failed, dict) else {},
            "commented": row.commented, "warned_time": row.warned_time}


def ci_feedback_total(engine: Engine, number: int) -> int:
    """The automatic Coder feedback runs sent for this task across all its heads (a Coder commit is a new head)."""
    with Session(engine) as s:
        rows = s.exec(select(CiRecoveryRow.feedback).where(CiRecoveryRow.ticket == number)).all()
    return sum(int(r or 0) for r in rows)


def save_ci_state(engine: Engine, number: int, st: dict[str, Any]) -> None:
    with Session(engine) as s:
        _upsert(s, CiRecoveryRow, {
            "ticket": number, "head_sha": str(st.get("head") or ""), "rerun": int(st.get("rerun") or 0),
            "feedback": int(st.get("feedback") or 0), "failed_json": json.dumps(st.get("failed") or {}),
            "commented": bool(st.get("commented")), "warned_time": bool(st.get("warned_time")),
        }, ("ticket", "head_sha"))
        s.commit()


# ---- the migration out of the settings blobs -----------------------------------------------------


def _blobs(engine: Engine) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with Session(engine) as s:
        for row in s.exec(select(SettingRow).where(col(SettingRow.key).in_(LEGACY_KEYS))).all():
            try:
                out[row.key] = json.loads(row.value_json)
            except ValueError:
                out[row.key] = None  # unreadable: nothing to copy, the key still goes
    return out


def migrate_blobs(engine: Engine, backup_dir: Path) -> Path | None:
    """Copy the five old `settings` blobs into the tables and delete them (once: with no blob left it does nothing).
    The raw values go to `<backup_dir>/merge-state-backup-<utc time>.json` first; when that write fails nothing else
    happens. Rows already in the tables win over the blobs. Returns the backup file, or None when there was nothing to do."""
    blobs = _blobs(engine)
    if not blobs:
        return None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = backup_dir / f"{BACKUP_PREFIX}{stamp}.json"
    atomic_write(backup, json.dumps(blobs, indent=2, sort_keys=True))  # an OSError ends the start-up, nothing was changed
    at = _now()
    with Session(engine) as s:
        runs = _current_runs(s)
        for k, v in _dict(blobs.get("merge_reviewed")).items():
            if str(k).isdigit() and isinstance(v, dict) and isinstance(v.get("pr"), int) and isinstance(v.get("run"), int):
                _upsert(s, MergeMarkRow, {"ticket": int(k), "run_seq": v["run"], "pr": v["pr"],
                                          "head_sha": str(v.get("sha") or ""), "who": "migrated", "at": at},
                        ("ticket", "run_seq", "pr", "head_sha"))
        stages = {int(k): v for k, v in _dict(blobs.get("merge_stage")).items() if str(k).isdigit() and isinstance(v, dict)}
        for number, record in stages.items():
            _upsert(s, MergeStageRow, _stage_values(number, record), ("ticket", "n"))
        for k, state in _dict(blobs.get("merge_state")).items():
            if str(k).isdigit() and isinstance(state, str):
                number = int(k)
                rec = stages.get(number, {})
                pr = rec.get("pr") if isinstance(rec.get("pr"), int) else 0
                _upsert(s, MergeOutcomeRow, {"ticket": number, "run_seq": runs.get(number, 0), "pr": pr, "head_sha": "",
                                             "outcome": state, "detail": "", "at": at},
                        ("ticket", "run_seq", "pr", "head_sha"))
        for k, head in _dict(blobs.get("merge_sha_notified")).items():
            if str(k).isdigit() and isinstance(head, str):
                _upsert(s, MergeNoticeRow, {"ticket": int(k), "head_sha": head, "at": at}, ("ticket", "head_sha"))
        for k, st in _dict(blobs.get("ci_recovery")).items():
            if str(k).isdigit() and isinstance(st, dict) and isinstance(st.get("head"), str):
                _upsert(s, CiRecoveryRow, {
                    "ticket": int(k), "head_sha": st["head"], "rerun": int(st.get("rerun") or 0),
                    "feedback": int(st.get("feedback") or 0), "failed_json": json.dumps(st.get("failed") or {}),
                    "commented": bool(st.get("commented")), "warned_time": bool(st.get("warned_time")),
                }, ("ticket", "head_sha"))
        s.exec(delete(SettingRow).where(col(SettingRow.key).in_(LEGACY_KEYS)))  # type: ignore[call-overload]
        s.commit()  # rows and deletes together: a failure leaves the blobs for the next start
    log.info("merge: moved %s into the merge tables, backup %s", ", ".join(sorted(blobs)), backup)
    return backup


def _dict(value: Any) -> dict[Any, Any]:
    return value if isinstance(value, dict) else {}
