"""The run scorecard (#1207, docs/challenger.md "Scorecard rules"): how much of a finished run was doing work again, and
where that started. Built by code with no model, from the run's files and the repo DB only.

`build` is a pure function of its inputs: the key order is fixed and nothing in the JSON is a clock reading, so building
twice gives the same JSON. A source that is missing (a run from before #1206 has no `started_by`, `rerun` or `max_turns`)
gives `"unknown"` for the fields it feeds, never an error. `ensure` stores the card in the `scorecards` table and
rebuilds it only when the row is missing or its `version` differs from `VERSION`; the files stay the truth."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from ..db import ManagerEventRow, RunRow, ScorecardRow, SettingRow, utcnow
from ..schemas import RunRecord, StepRecord
from . import finding_outcomes, states
from .paths import BRAIN_JSON, DECISIONS_JSON, RuntimePaths

log = logging.getLogger("mifal.scorecard")

#: bump it when the builder or a rule changes: every stored card is rebuilt on its next read
VERSION = 2
#: where the rework started: the first rule that matches wins (docs/challenger.md mirrors this order)
ORIGIN_RULES = ("ticket", "limit", "environment", "review_false_alarm", "plan", "code")
UNKNOWN = "unknown"
BACKFILL_DAYS = 30
BACKFILL_CAP = 500
BACKFILL_KEY = "scorecard_backfill_done"
SERIOUS = ("blocking", "should_fix")
OUTCOMES = ("fixed", "not_confirmed", "raised_again", "withdrawn", "open_at_delivery", "not_reached")
SETTLED_BY = ("owner", "coder_decides", "skipped", "manager")
_TICKET_RERUNS = ("ticket_changed", "overlap_drop")
_OWNER_ACTIONS = ("retry", "resume", "send_back")


def _read_json(path: Path) -> Any:
    """The parsed file, or None when it is missing or broken."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _parse(at: str | None) -> datetime | None:
    if not at:
        return None
    try:
        dt = datetime.fromisoformat(at.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _limit(error: Any) -> bool:
    return error is not None and str(error.reason).startswith("limit:")


def _cost(steps: list[StepRecord]) -> float:
    return round(sum(s.cost_usd or 0.0 for s in steps), 6)


# --- sections -------------------------------------------------------------------------------------------------------


def _plan(record: RunRecord, paths: RuntimePaths, planners: list[StepRecord], coders: list[StepRecord]) -> dict[str, Any]:
    questions: dict[str, Any] = {k: 0 for k in SETTLED_BY}
    asked: int | str = UNKNOWN
    decided = [p for p in planners if p.status == "succeeded"]
    if decided:  # the last plan carries every decision (earlier ones are kept by the Planner step)
        data = _read_json(paths.step_dir(record.ticket, record.seq, decided[-1].id) / DECISIONS_JSON)
        if isinstance(data, list):
            asked = 0
            for d in data:
                if not isinstance(d, dict) or d.get("source") != "ticket":
                    continue
                asked += 1
                by = d.get("settled_by")
                if by == "owner" and d.get("settled_where") == "manager":
                    by = "manager"
                if by in questions:
                    questions[str(by)] += 1
    else:
        asked = 0
    reruns: dict[str, int] = {}
    for p in planners[1:]:
        reason = p.rerun.reason if p.rerun is not None else UNKNOWN
        reruns[reason] = reruns.get(reason, 0) + 1
    return {
        "planner_steps": len(planners),
        "questions_asked": asked,
        "questions_settled_by": questions if asked != UNKNOWN else UNKNOWN,
        "planner_reruns": dict(sorted(reruns.items())),
        "coder_departures": sum(len(c.handoff.decision_changes) for c in coders if c.handoff is not None),
    }


def _code(record: RunRecord, coders: list[StepRecord], checks: list[StepRecord]) -> dict[str, Any]:
    failed: dict[str, int] = {}
    for c in checks:
        if c.status == "failed":
            target = c.check_path or c.node_id
            failed[target] = failed.get(target, 0) + 1
    limits = sum(1 for s in record.steps if _limit(s.error))
    return {
        "coder_steps": len(coders),
        "turns": sum(c.num_turns or 0 for c in coders),
        "limits_hit": limits + (1 if _limit(record.error) and not any(_limit(s.error) for s in record.steps) else 0),
        "failed_checks": dict(sorted(failed.items())),
        "repairs": sum(record.repairs.values()),
        "flake_reruns": len(record.flake_reruns),
    }


def _review(rows: list[dict[str, Any]], rounds: dict[str, int]) -> dict[str, Any]:
    by_reviewer: dict[str, dict[str, int]] = {}
    for r in rows:
        if r["severity"] not in SERIOUS:
            continue
        slot = by_reviewer.setdefault(r["reviewer"], {k: 0 for k in ("total", *OUTCOMES)})
        slot["total"] += 1
        if r["outcome"] in OUTCOMES:
            slot[r["outcome"]] += 1
    return {"rounds": max(rounds.values(), default=0), "serious_findings": dict(sorted(by_reviewer.items()))}


def _help(
    record: RunRecord, paths: RuntimePaths, engine: Engine,
) -> dict[str, Any]:
    manager: int | str = UNKNOWN
    try:
        number = int(record.ticket)
        start, end = _parse(record.created_at), _parse(record.finished_at)
        with Session(engine) as s:
            events = s.exec(
                select(ManagerEventRow).where(ManagerEventRow.ticket == number, ManagerEventRow.kind == "action")
            ).all()
        manager = 0
        for e in events:
            at = _parse(e.at)
            if at is not None and (start is None or at >= start) and (end is None or at <= end):
                manager += 1
    except Exception as exc:  # noqa: BLE001 - a DB that cannot be read: unknown, not an error
        log.debug("no manager events for %s/%s: %s", record.ticket, record.seq, exc)
    notes: int | str = UNKNOWN
    try:
        lines = paths.events(record.ticket, record.seq).read_text(encoding="utf-8").splitlines()
        notes = 0
        for line in lines:
            try:
                if json.loads(line).get("type") == "inspector.note":
                    notes += 1
            except (ValueError, AttributeError):
                continue
    except OSError:
        pass
    by = record.started_by
    owner: int | str = UNKNOWN if by is None else int(by.kind == "owner" and by.action in _OWNER_ACTIONS)
    return {"manager_actions": manager, "inspector_notes": notes, "owner_reruns": owner}


def _money(record: RunRecord, paths: RuntimePaths) -> dict[str, Any]:
    by_role: dict[str, float] = {}
    sizes: list[int] = []
    for s in record.steps:
        key = s.role or s.node_type
        by_role[key] = by_role.get(key, 0.0) + (s.cost_usd or 0.0)
        data = _read_json(paths.step_dir(record.ticket, record.seq, s.id) / BRAIN_JSON)
        if isinstance(data, dict) and isinstance(data.get("bytes"), int):
            sizes.append(data["bytes"])
    return {
        "cost_usd": round(record.cost_usd or _cost(record.steps), 6),
        "by_role": {k: round(v, 6) for k, v in sorted(by_role.items())},
        "brain_bytes_per_prompt": round(sum(sizes) / len(sizes)) if sizes else UNKNOWN,
    }


def _rework_steps(
    record: RunRecord, planners: list[StepRecord], coders: list[StepRecord], reviewers: list[StepRecord],
    checks: list[StepRecord],
) -> list[StepRecord]:
    """Every step beyond the first attempt of its node, and every repair."""
    out: dict[str, StepRecord] = {p.id: p for p in planners[1:]}
    out.update({c.id: c for c in coders[1:]})
    for group in (reviewers, checks):
        seen: set[str] = set()
        for s in group:
            if s.node_id in seen:
                out[s.id] = s
            seen.add(s.node_id)
    out.update({s.id: s for s in record.steps if s.repair is not None or s.node_type == "repair" or s.role == "repairer"})
    return sorted(out.values(), key=lambda s: s.index)


def _false_alarm(rows: list[dict[str, Any]]) -> bool:
    """A review round whose serious findings all ended not_confirmed."""
    rounds: dict[tuple[str, int], list[str | None]] = {}
    for r in rows:
        if r["severity"] in SERIOUS:
            rounds.setdefault((r["node_id"], r["round"]), []).append(r["outcome"])
    return any(outs and all(o == "not_confirmed" for o in outs) for outs in rounds.values())


def _origin(
    record: RunRecord, rework: list[StepRecord], planners: list[StepRecord], coders: list[StepRecord],
    rows: list[dict[str, Any]],
) -> str | None:
    has_rework = bool(rework) or record.seq > 1
    reruns = [s.rerun.reason for s in record.steps if s.rerun is not None]
    started = record.started_by
    matches = {
        "ticket": record.seq > 1 or any(r in _TICKET_RERUNS for r in reruns)
        or (started is not None and started.action in ("replan", "ready") and record.seq > 1),
        "limit": _limit(record.error) or any(_limit(s.error) for s in record.steps),
        "environment": any(s.failure_category == "environment" for s in record.steps) or sum(record.repairs.values()) > 0
        or any(s.repair is not None for s in record.steps),
        "review_false_alarm": has_rework and _false_alarm(rows),
        "plan": any(r not in _TICKET_RERUNS for r in reruns) or len(planners) > 1
        or any(c.handoff is not None and c.handoff.decision_changes for c in coders),
        "code": has_rework,
    }
    if not has_rework and record.status == "succeeded":
        return None  # nothing was done again
    for rule in ORIGIN_RULES:
        if matches[rule]:
            return rule
    return None


# --- the card -------------------------------------------------------------------------------------------------------


def build(paths: RuntimePaths, engine: Engine, record: RunRecord) -> dict[str, Any]:
    """The scorecard of one run. Pure: the same files and rows give the same dict."""
    steps = sorted(record.steps, key=lambda s: s.index)
    planners = [s for s in steps if s.role == "planner"]
    coders = [s for s in steps if s.role == "coder"]
    reviewers = [s for s in steps if s.role == "reviewer" and s.status != "skipped"]
    checks = [s for s in steps if s.node_type == "check"]
    try:
        rows = finding_outcomes.compute(record, paths)
    except Exception as exc:  # noqa: BLE001 - broken verdict files: no findings known, never an error
        log.debug("no finding outcomes for %s/%s: %s", record.ticket, record.seq, exc)
        rows = []
    rounds: dict[str, int] = {}
    for s in reviewers:
        rounds[s.node_id] = rounds.get(s.node_id, 0) + 1

    rework = _rework_steps(record, planners, coders, reviewers, checks)
    run_cost = round(record.cost_usd or _cost(steps), 6)
    prior = record.seq - 1 if record.seq > 1 else 0
    rework_cost = run_cost if prior else _cost(rework)
    share = round(rework_cost / run_cost, 4) if run_cost > 0 else 0.0

    plan = _plan(record, paths, planners, coders)
    code = _code(record, coders, checks)
    review = _review(rows, rounds)
    help_ = _help(record, paths, engine)
    helped = any(isinstance(v, int) and v > 0 for v in help_.values())
    clean = (
        record.status == "succeeded" and record.seq == 1 and len(planners) == 1 and len(coders) == 1
        and review["rounds"] == 1 and not code["failed_checks"] and not helped
    )
    return {
        "ticket": record.ticket,
        "seq": record.seq,
        "result": {"status": record.status, "error_reason": record.error.reason if record.error else None},
        "plan": plan,
        "code": code,
        "review": review,
        "merge": {
            "ci_reruns": sum(record.ci_reruns.values()),
            "conflict_rounds": sum(record.conflict_rounds.values()),
        },
        "help": help_,
        "money": _money(record, paths),
        "rework": {
            "steps": len(rework),
            "cost_usd": rework_cost,
            "run_cost_usd": run_cost,
            "share": share,
            "ticket_prior_runs": prior,
        },
        "clean_pass": clean,
        "rework_origin": _origin(record, rework, planners, coders, rows),
    }


# --- storage --------------------------------------------------------------------------------------------------------


def _load(paths: RuntimePaths, ticket: str, seq: int) -> RunRecord | None:
    try:
        return RunRecord.model_validate_json(paths.run_json(ticket, seq).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def ensure(paths: RuntimePaths, engine: Engine, ticket: str, seq: int) -> ScorecardRow | None:
    """The stored card of a finished run, built now when the row is missing or its version is not `VERSION`. None when
    the run is not finished (a run that parks is not done) or its `run.json` cannot be read."""
    with Session(engine) as s:
        row = s.exec(select(ScorecardRow).where(ScorecardRow.ticket == ticket, ScorecardRow.seq == seq)).first()
        if row is not None and row.version == VERSION:
            s.expunge(row)
            return row
    record = _load(paths, ticket, seq)
    if record is None or not states.is_finished(record.status):
        return None
    return _replace(paths, engine, ticket, seq, json.dumps(build(paths, engine, record), separators=(",", ":")))


def _replace(paths: RuntimePaths, engine: Engine, ticket: str, seq: int, data: str) -> ScorecardRow:
    """`_store`, and when it replaced a card with a **different** one (#1447) the Challenger computes the per-run cases of the
    run again. A failure there is logged: it never fails the scorecard."""
    with Session(engine) as s:
        old = s.exec(select(ScorecardRow.data_json).where(ScorecardRow.ticket == ticket, ScorecardRow.seq == seq)).first()
    row = _store(engine, ticket, seq, data)
    if old is not None and old != data:
        try:
            from . import challenger_recheck

            challenger_recheck.recheck_run(engine, paths, ticket, seq, datetime.now(timezone.utc), paths.project.home)
        except Exception:  # noqa: BLE001 - the card is stored; the check runs again on the next change
            log.warning("the Challenger could not check the cases of %s/%s again", ticket, seq, exc_info=True)
    return row


def _store(engine: Engine, ticket: str, seq: int, data: str) -> ScorecardRow:
    """Write `data` as the card of the run: update the stored row in place or insert one. Never deletes, so a failed
    write leaves the old card."""
    with Session(engine) as s:
        row = s.exec(select(ScorecardRow).where(ScorecardRow.ticket == ticket, ScorecardRow.seq == seq)).first()
        if row is None:
            row = ScorecardRow(ticket=ticket, seq=seq, version=VERSION, data_json=data)
        row.version, row.data_json, row.built_at = VERSION, data, utcnow()
        s.add(row)
        try:
            s.commit()
        except IntegrityError:  # another build of the same run won the insert (uq_scorecards_run): its row is the card
            s.rollback()
            row = s.exec(select(ScorecardRow).where(ScorecardRow.ticket == ticket, ScorecardRow.seq == seq)).first()
            if row is None:
                raise
            s.expunge(row)
            return row
        s.refresh(row)
        s.expunge(row)
        return row


def make(paths: RuntimePaths, engine: Engine, ticket: str, seq: int) -> ScorecardRow | None:
    """#1312 D23: build the card of a finished run now, whatever is stored for it ("Make scorecard · free": no model, no cost).
    The new card is built first and replaces the stored one in place, so a failed build keeps the old card.
    None when the run is not finished or its `run.json` cannot be read."""
    record = _load(paths, ticket, seq)
    if record is None or not states.is_finished(record.status):
        return None  # keep what is stored: nothing new can be built
    return _replace(paths, engine, ticket, seq, json.dumps(build(paths, engine, record), separators=(",", ":")))


def finished_runs(engine: Engine, since: datetime, until: datetime | None = None) -> list[RunRow]:
    """Finished runs whose `finished_at` lies in [since, until], newest first."""
    with Session(engine) as s:
        rows = s.exec(select(RunRow).where(col(RunRow.status).in_(states.FINISHED))).all()
        out = []
        for r in rows:
            at = _parse(r.finished_at)
            if at is not None and at >= since and (until is None or at <= until):
                out.append((at, r))
        out.sort(key=lambda p: p[0], reverse=True)
        for _, r in out:
            s.expunge(r)
    return [r for _, r in out]


SEEN_DAYS = 30
SEEN_LINKS = 6


def seen_before(engine: Engine, ticket: str, seq: int, now: datetime) -> dict[str, Any] | None:
    """#1312 D22: how often other failed runs of the last 30 days ended for the same reason as this one, and the newest
    6 of them as links. Runs of the same ticket count like any other. None when the run did not fail or has no reason.
    Read per request, never stored: it depends on the clock and on runs finished after the card was built."""
    with Session(engine) as s:
        me = s.exec(select(RunRow).where(RunRow.ticket == ticket, RunRow.seq == seq)).first()
        if me is None or me.status != "failed" or not me.error_reason:
            return None
        rows = s.exec(select(RunRow).where(RunRow.status == "failed", RunRow.error_reason == me.error_reason)).all()
        found = []
        for r in rows:
            at = _parse(r.finished_at)
            if (r.ticket, r.seq) != (ticket, seq) and at is not None and at >= now - timedelta(days=SEEN_DAYS) and at <= now:
                found.append((at, r))
    found.sort(key=lambda p: p[0], reverse=True)
    return {
        "count": len(found), "days": SEEN_DAYS,
        "runs": [{"ticket": r.ticket, "seq": r.seq, "finished_at": at.strftime("%Y-%m-%dT%H:%M:%SZ")} for at, r in found[:SEEN_LINKS]],
    }


def backfill(paths: RuntimePaths, engine: Engine, now: datetime, days: int = BACKFILL_DAYS, cap: int = BACKFILL_CAP) -> int:
    """Build the cards of the finished runs of the last `days` days (at most `cap`, newest first), once: it marks the
    `scorecard_backfill_done` setting. Returns the cards built."""
    with Session(engine) as s:
        if s.get(SettingRow, BACKFILL_KEY) is not None:
            return 0
    built = 0
    for r in finished_runs(engine, now - timedelta(days=days), now)[:cap]:
        try:
            row = stored(engine, r.ticket, r.seq)
            if (row is None or row.version != VERSION) and ensure(paths, engine, r.ticket, r.seq) is not None:
                built += 1
        except Exception:  # noqa: BLE001 - one broken run must not stop the rest
            log.exception("could not build the scorecard of %s/%s", r.ticket, r.seq)
    with Session(engine) as s:
        s.merge(SettingRow(key=BACKFILL_KEY, value_json=json.dumps(now.isoformat())))
        s.commit()
    return built


def stored(engine: Engine, ticket: str, seq: int) -> ScorecardRow | None:
    """The stored row of a run (any version), or None."""
    with Session(engine) as s:
        row = s.exec(select(ScorecardRow).where(ScorecardRow.ticket == ticket, ScorecardRow.seq == seq)).first()
        if row is not None:
            s.expunge(row)
        return row
