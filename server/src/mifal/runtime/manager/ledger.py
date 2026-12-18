"""The manager's suggestion ledger (docs/manager.md, "Scoring").

One row per decision that was shown in the Inbox or applied automatically (`SuggestionRow`). A row is scored later on two
separate signals: **agreement** (did the person who decides take the recommendation) and **outcome** (did the applied
option remove the cause). The outcome rules are code only, no model call. The store, apply and sweep hooks call the
`on_*` functions at the moments they already see; every function takes `at`, so a test runs on a fake clock.

This module does not import `store` (the store calls it)."""

from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Iterable

from sqlalchemy import Engine
from sqlmodel import Session, col, delete, select

from ...db import ManagerEventRow, SuggestionRow
from ...util import atomic_write, utc_now_iso

if TYPE_CHECKING:
    from ...config import Project

log = logging.getLogger("mifal.manager")

ROLE = "manager"
#: an applied option has this long to remove the cause (`wait`: its minutes plus WAIT_GRACE)
WINDOW = timedelta(minutes=60)
WAIT_GRACE = timedelta(minutes=15)
#: a problem of the same kind on the same ticket within this long of an applied option means the cause was not removed
RECURRENCE = timedelta(hours=24)
#: a row nobody settled is `expired` after this long
EXPIRE_AFTER = timedelta(days=7)
#: rows are kept this long (the activity log has 90 days; the ledger is the track record)
RETENTION_DAYS_LEDGER = 365
MARKER = "suggestions"  # .mifal/.migrations/suggestions: the backfill ran
OUTCOMES = ("pending", "worked", "failed", "undone", "dismissed", "resolved_alone", "expired")
SETTLED_APPLIED = ("worked", "failed", "undone")  # outcomes of an applied option that say if it helped
FEW = 5  # a rate built on fewer rows than this is shown as counts
BRIEF_MIN_ROWS = 3
BRIEF_DAYS = 30
BRIEF_LIMIT = 1000
BUCKETS = ("<0.6", "0.6-0.8", ">0.8")


# ---- small helpers -------------------------------------------------------------------------------


def _dt(value: str | datetime | None) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _stamp(at: datetime) -> str:
    return at.isoformat()


def _data(row: ManagerEventRow) -> dict[str, Any]:
    try:
        data = json.loads(row.data_json or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _options_of(data: dict[str, Any]) -> list[dict[str, Any]]:
    options = data.get("options")
    if not isinstance(options, list):
        return []
    return [
        {
            "action": o.get("action"), "params": o.get("params") or {}, "label": o.get("label") or "", "why": o.get("why") or "",
            **{k: [str(x) for x in o[k]] for k in ("good", "bad", "ugly") if isinstance(o.get(k), list) and o[k]},
            **({"expect": o["expect"]} if isinstance(o.get("expect"), dict) else {}),
        }
        for o in options if isinstance(o, dict)
    ]


def _expect_of(data: dict[str, Any]) -> tuple[int, str] | None:
    """The recommended option's forecast `(within_min, sign)`, when it made one."""
    options, rec = _options_of(data), data.get("recommended")
    if not isinstance(rec, int) or isinstance(rec, bool) or not 0 <= rec < len(options) or data.get("recommended_dropped"):
        return None
    expect = options[rec].get("expect")
    within = expect.get("within_min") if isinstance(expect, dict) else None
    if not isinstance(within, int) or isinstance(within, bool) or within < 1:
        return None
    return within, str(expect.get("sign") or "")


def _recommended_name(data: dict[str, Any]) -> str | None:
    options, rec = _options_of(data), data.get("recommended")
    if isinstance(rec, int) and not isinstance(rec, bool) and 0 <= rec < len(options) and not data.get("recommended_dropped"):
        return str(options[rec]["action"])
    return None


def _minutes(params: Any) -> int | None:
    value = params.get("minutes") if isinstance(params, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def window_of(row: SuggestionRow) -> timedelta:
    if row.applied_action == "wait":
        return timedelta(minutes=row.wait_minutes or 0) + WAIT_GRACE
    return max(WINDOW, _forecast(row) or WINDOW)


def _forecast(row: SuggestionRow) -> timedelta | None:
    """The forecast window, when the option applied is the recommended one that made it (`wait` has its own rule)."""
    if row.expect_within_min is None or row.applied_action in (None, "wait") or row.applied_action != row.recommended:
        return None
    return timedelta(minutes=row.expect_within_min)


def _ugly_of(row: SuggestionRow) -> list[str]:
    """The ugly lines of the option that was applied (the recommended one when two share the action)."""
    try:
        options = json.loads(row.options_json or "[]")
    except ValueError:
        return []
    same = [o for o in options if isinstance(o, dict) and o.get("action") == row.applied_action]
    same.sort(key=lambda o: o.get("action") != row.recommended)
    return [str(x) for x in (same[0].get("ugly") or [])] if same else []


def _mins(delta: timedelta) -> int:
    return max(0, round(delta.total_seconds() / 60))


# ---- the outcome rules (pure: a row and a time) ----------------------------------------------------


def _settle(row: SuggestionRow, outcome: str, at: datetime, reason: str) -> None:
    row.outcome, row.outcome_at, row.outcome_reason = outcome, _stamp(at), reason
    if outcome in ("failed", "undone") and row.applied_at is not None:  # kept for the harness review; no model judges them
        row.ugly_json = json.dumps(_ugly_of(row))


def _applied_at(row: SuggestionRow) -> datetime | None:
    return _dt(row.applied_at)


def _chosen(row: SuggestionRow, action: str, params: Any, source: str, person: str | None, at: datetime) -> bool:
    """The option `action` was applied. False (nothing changes) when the row has a choice already."""
    if row.chosen is not None or row.outcome != "pending":
        return False
    row.chosen, row.source, row.person = action, source, person
    row.agreed = action == row.recommended if row.recommended is not None else False
    row.applied_at, row.applied_action = _stamp(at), action
    row.wait_minutes = _minutes(params) if action == "wait" else None
    return True


def _resolved(row: SuggestionRow, at: datetime) -> None:
    """The cause went away."""
    if row.outcome != "pending":
        return
    applied = _applied_at(row)
    if applied is None:
        _settle(row, "resolved_alone", at, "the cause went away with nothing applied")
        return
    elapsed, window = at - applied, window_of(row)
    forecast = _forecast(row)
    if elapsed <= window:
        late = forecast is not None and elapsed > forecast
        if forecast is not None:
            row.on_time = not late
        note = f" (late: forecast {_mins(forecast)} min)" if late and forecast is not None else ""
        _settle(row, "worked", at, f"cause gone {_mins(elapsed)} min after {row.applied_action}{note}")
    else:
        if forecast is not None:
            row.on_time = False
        _settle(row, "failed", at, f"cause gone only {_mins(elapsed)} min after {row.applied_action} (window {_mins(window)} min)")


def _back(row: SuggestionRow, at: datetime, ticket: int) -> None:
    """A problem of the row's kind came up on its ticket: an applied option did not remove the cause for good."""
    applied = _applied_at(row)
    if row.outcome not in ("pending", "worked") or applied is None or at - applied > RECURRENCE:
        return
    _settle(row, "failed", at, f"a {row.kind} problem came up on #{ticket} {_mins(at - applied)} min after {row.applied_action}")


def _undone(row: SuggestionRow, at: datetime) -> None:
    if row.applied_at is not None and row.outcome in ("pending", "worked", "failed"):
        _settle(row, "undone", at, f"{row.applied_action} was undone")


def _dismissed(row: SuggestionRow, at: datetime, source: str | None, person: str | None) -> None:
    if row.outcome == "pending" and row.chosen is None:
        row.source, row.person = source, person
        _settle(row, "dismissed", at, "the item was dismissed")


def _redecided(row: SuggestionRow, at: datetime) -> None:
    """The manager decided again for the same cause: this row is settled first."""
    if row.outcome != "pending":
        return
    if row.applied_at is not None:
        _settle(row, "failed", at, f"the cause was still there when the manager decided again after {row.applied_action}")
    else:
        _settle(row, "expired", at, "the manager decided again before anything was chosen")


def _sweep(row: SuggestionRow, at: datetime) -> None:
    """Time passed: an applied option whose window ended with the cause still there failed; an old row expires."""
    if row.outcome != "pending":
        return
    applied = _applied_at(row)
    if applied is not None and at - applied > window_of(row):
        if _forecast(row) is not None:
            row.on_time = False
        _settle(row, "failed", at, f"the cause was still there {_mins(at - applied)} min after {row.applied_action}")
        return
    made = _dt(row.at)
    if made is not None and at - made >= EXPIRE_AFTER:
        _settle(row, "expired", at, "still pending after 7 days")


# ---- writing rows ---------------------------------------------------------------------------------


def _row_from(event: ManagerEventRow, data: dict[str, Any], *, first_opinion: str | None, escalated: bool) -> SuggestionRow:
    confidence = data.get("confidence")
    expect = _expect_of(data)
    return SuggestionRow(
        expect_within_min=expect[0] if expect else None, expect_sign=expect[1] if expect else None,
        at=event.at, role=ROLE, kind=str(data.get("kind") or ""), problem_key=event.problem_key or "", ticket=event.ticket,
        decision_event_id=event.id, model=data.get("model"), effort=data.get("effort"), prompt_sha=data.get("prompt_sha"),
        escalated=escalated, first_opinion=first_opinion, options_json=json.dumps(_options_of(data), default=str),
        recommended=_recommended_name(data), confidence=float(confidence) if isinstance(confidence, (int, float)) else None,
    )


def _unsettled(s: Session, key: str) -> list[SuggestionRow]:
    return list(s.exec(select(SuggestionRow).where(SuggestionRow.problem_key == key, SuggestionRow.outcome == "pending")).all())


def record_decision(
    engine: Engine, problem: Any, decision_event_id: int, at: datetime, first_event_id: int | None = None,
    escalated: bool = False,
) -> None:
    """A decision is shown (or about to be applied automatically): settle the earlier row of the cause, then write this
    one. `first_event_id` is Sonnet's decision when Opus took over; its recommendation is kept as `first_opinion`."""
    with Session(engine) as s:
        event = s.get(ManagerEventRow, decision_event_id)
        if event is None:
            return
        if s.exec(select(SuggestionRow).where(SuggestionRow.decision_event_id == decision_event_id)).first() is not None:
            return
        for earlier in _unsettled(s, problem.key):
            _redecided(earlier, at)
            s.add(earlier)
        first = s.get(ManagerEventRow, first_event_id) if first_event_id is not None else None
        data = {**_data(event), "kind": problem.kind}
        s.add(_row_from(event, data, first_opinion=_recommended_name(_data(first)) if first is not None else None, escalated=escalated))
        s.commit()


USUAL_WINDOW = 10
USUAL_MIN = 3


def usual_choice(engine: Engine, kind: str, exclude_key: str | None = None) -> str | None:
    """"You picked <option> in N of the last M items of this kind", computed from the ledger (never by the model).
    Counts the last `USUAL_WINDOW` items of the kind where the owner picked an option (not auto, not dismissed);
    None below `USUAL_MIN` items. Shown as a separate hint: it is never a reason for an option."""
    with Session(engine) as s:
        rows = s.exec(
            select(SuggestionRow).where(SuggestionRow.kind == kind, col(SuggestionRow.chosen).is_not(None))
            .order_by(col(SuggestionRow.id).desc())
        ).all()
    mine = [r for r in rows if r.source != "auto" and r.outcome != "dismissed" and r.problem_key != exclude_key][:USUAL_WINDOW]
    if len(mine) < USUAL_MIN:
        return None
    action, n = Counter(str(r.applied_action or r.chosen) for r in mine).most_common(1)[0]
    return f"You picked {action} in {n} of the last {len(mine)} items of this kind"


def _by_decision(s: Session, decision_id: int | None) -> SuggestionRow | None:
    if decision_id is None:
        return None
    return s.exec(select(SuggestionRow).where(SuggestionRow.decision_event_id == decision_id)).first()


def record_choice(
    engine: Engine, decision_id: int | None, action: str, params: Any, source: str, person: str | None, at: datetime,
) -> None:
    """An option was applied (by a person, or by the manager when `source` is `auto`)."""
    with Session(engine) as s:
        row = _by_decision(s, decision_id)
        if row is not None and _chosen(row, action, params, source, person, at):
            s.add(row)
            s.commit()


def on_dismissed(engine: Engine, decision_id: int | None, at: datetime, source: str, person: str | None) -> None:
    with Session(engine) as s:
        row = _by_decision(s, decision_id)
        if row is not None:
            _dismissed(row, at, source, person)
            s.add(row)
            s.commit()


def on_resolved(engine: Engine, keys: Iterable[str], at: datetime) -> None:
    """The causes behind `keys` are gone."""
    with Session(engine) as s:
        for key in keys:
            for row in _unsettled(s, key):
                _resolved(row, at)
                s.add(row)
        s.commit()


def on_back(engine: Engine, kind: str, ticket: int | None, at: datetime) -> None:
    """A problem of `kind` came up on `ticket` (new, or back after it was resolved)."""
    if ticket is None:
        return
    with Session(engine) as s:
        rows = s.exec(select(SuggestionRow).where(
            SuggestionRow.kind == kind, SuggestionRow.ticket == ticket, col(SuggestionRow.applied_at).is_not(None),
            col(SuggestionRow.outcome).in_(("pending", "worked")),
        )).all()
        for row in rows:
            _back(row, at, ticket)
            s.add(row)
        s.commit()


def on_undone(engine: Engine, action_event_id: int, at: datetime) -> None:
    """Undo reverted the `action` or `owner_choice` event."""
    with Session(engine) as s:
        event = s.get(ManagerEventRow, action_event_id)
        if event is None:
            return
        decision = _data(event).get("decision")
        row = _by_decision(s, decision if isinstance(decision, int) else None)
        if row is None and event.problem_key:
            row = s.exec(select(SuggestionRow).where(
                SuggestionRow.problem_key == event.problem_key, col(SuggestionRow.applied_at).is_not(None),
            ).order_by(col(SuggestionRow.id).desc())).first()
        if row is not None:
            _undone(row, at)
            s.add(row)
            s.commit()


def sweep(engine: Engine, at: datetime, project: Project | None = None) -> None:
    """Every pass: windows that ended, rows that are old, rows past retention (their stored briefs go with them)."""
    old = col(SuggestionRow.at) < _stamp(at - timedelta(days=RETENTION_DAYS_LEDGER))
    with Session(engine) as s:
        for row in s.exec(select(SuggestionRow).where(SuggestionRow.role == ROLE, SuggestionRow.outcome == "pending")).all():
            _sweep(row, at)  # other roles (premortem, #1051) settle their own rows
            s.add(row)
        gone = [i for i in s.exec(select(SuggestionRow.id).where(old)).all() if i is not None]
        s.exec(delete(SuggestionRow).where(old))
        s.commit()
    if project is not None and gone:
        from . import track

        track.delete_briefs(project, gone)


# ---- backfill ------------------------------------------------------------------------------------


def backfill(engine: Engine, project: Project, at: datetime) -> int:
    """Once per repo (a marker in `.mifal/.migrations`): build rows from the kept events, so the scoreboard is not empty
    on day one. `prompt_sha` and `person` stay null. Returns the number of rows written."""
    marker = project.mifal_dir / ".migrations" / MARKER
    if marker.exists():
        return 0
    with Session(engine) as s:
        events = list(s.exec(select(ManagerEventRow).order_by(col(ManagerEventRow.id))).all())
        known = set(s.exec(select(SuggestionRow.decision_event_id)).all())
        rows = _rows_from_events(events, known, at)
        for row in rows:
            s.add(row)
        s.commit()
    marker.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(marker.parent / ".gitignore", "*\n")
    atomic_write(marker, utc_now_iso() + "\n")
    return len(rows)


def _rows_from_events(events: list[ManagerEventRow], known: set[int | None], now: datetime) -> list[SuggestionRow]:
    rows: list[SuggestionRow] = []
    by_key: dict[str, SuggestionRow] = {}
    by_decision: dict[int, SuggestionRow] = {}
    by_action: dict[int, SuggestionRow] = {}
    kinds: dict[str, str] = {}
    for ev in events:
        data, when = _data(ev), _dt(ev.at)
        key = ev.problem_key or ""
        if when is None:
            continue
        if ev.kind == "decision":
            if not data.get("valid") or not _options_of(data) or ev.id in known or ev.id is None:
                continue
            kind = str(data.get("kind") or kinds.get(key) or key.split(":", 1)[0])
            prev = by_key.get(key)
            first, escalated = None, False
            if prev is not None and prev.chosen is None and prev.outcome == "pending" and prev.at == ev.at and prev.model != data.get("model"):
                first, escalated = prev.recommended, True  # Sonnet and Opus answered in the same pass: Opus is the shown one
                rows.remove(prev)
                by_decision.pop(prev.decision_event_id or 0, None)
            elif prev is not None:
                _redecided(prev, when)
                escalated = prev.applied_at is not None  # Opus alone: the earlier choice did not remove the cause
            row = _row_from(ev, {**data, "kind": kind}, first_opinion=first, escalated=escalated)
            rows.append(row)
            by_key[key], by_decision[ev.id] = row, row
        elif ev.kind in ("owner_choice", "action"):
            if data.get("promoted") or (ev.kind == "action" and not data.get("auto")):
                continue
            row = by_decision.get(data.get("decision") or 0) or by_key.get(key)
            if row is None:
                continue
            if data.get("dismissed"):
                _dismissed(row, when, "inbox", None)
            else:
                source = "auto" if data.get("auto") else "chat" if data.get("source") == "chat" else "inbox"
                if _chosen(row, str(data.get("action")), data.get("params"), source, None, when) and ev.id is not None:
                    by_action[ev.id] = row
        elif ev.kind == "undo":
            row = by_action.get(data.get("of") or 0)
            if row is not None:
                _undone(row, when)
        elif ev.kind == "resolved":
            row = by_key.get(key)
            if row is not None:
                _resolved(row, when)
        elif ev.kind == "detected":
            if data.get("kind"):
                kinds[key] = str(data["kind"])
            if ev.ticket is None:
                continue
            for row in rows:
                if row.kind == data.get("kind") and row.ticket == ev.ticket:
                    _back(row, when, ev.ticket)
    for row in rows:
        _sweep(row, now)
    return rows


# ---- the scoreboard ------------------------------------------------------------------------------


def _rate(n: int, k: int) -> dict[str, Any]:
    return {"n": n, "k": k, "rate": round(k / n, 2) if n else None, "few": n < FEW}


def _bucket(confidence: float) -> str:
    return BUCKETS[0] if confidence < 0.6 else BUCKETS[1] if confidence <= 0.8 else BUCKETS[2]


def _worked(rows: list[SuggestionRow]) -> dict[str, Any]:
    scored = [r for r in rows if r.applied_at is not None and r.outcome in SETTLED_APPLIED]
    return _rate(len(scored), sum(1 for r in scored if r.outcome == "worked"))


def _streak(rows: list[SuggestionRow]) -> dict[str, Any]:
    """Consecutive agreed (or overruled) rows, newest first; a new prompt breaks it. Rows nobody chose are skipped."""
    decided = [r for r in sorted(rows, key=lambda r: (r.at, r.id or 0), reverse=True) if r.agreed is not None]
    if not decided:
        return {"agreed": None, "count": 0}
    head, count = decided[0], 0
    for r in decided:
        if r.agreed != head.agreed or r.prompt_sha != head.prompt_sha:
            break
        count += 1
    return {"agreed": head.agreed, "count": count}


def _opus_vs_sonnet(rows: list[SuggestionRow]) -> dict[str, Any]:
    changed = [r for r in rows if r.escalated and r.first_opinion is not None and r.first_opinion != r.recommended]
    sonnet = [r for r in changed if r.chosen == r.first_opinion]
    opus = [r for r in changed if r.chosen is not None and r.chosen == r.recommended]
    return {"changed": len(changed), "sonnet_worked": _worked(sonnet), "opus_worked": _worked(opus)}


def _people(rows: list[SuggestionRow]) -> list[dict[str, Any]]:
    names = sorted({r.person for r in rows if r.person})
    if len(names) < 2:
        return []
    out = []
    for name in names:
        mine = [r for r in rows if r.person == name]
        out.append({
            "person": name, "shown": len(mine), "agreed": sum(1 for r in mine if r.agreed is True),
            "overruled": sum(1 for r in mine if r.agreed is False), "dismissed": sum(1 for r in mine if r.outcome == "dismissed"),
            "worked_applied": _worked(mine),
        })
    return out


def _stats(kind: str, model: str | None, rows: list[SuggestionRow]) -> dict[str, Any]:
    counts = Counter(r.outcome for r in rows)
    applied = [r for r in rows if r.applied_at is not None and r.outcome in SETTLED_APPLIED]
    calibration = []
    for bucket in BUCKETS:
        mine = [r for r in applied if r.confidence is not None and _bucket(r.confidence) == bucket]
        calibration.append({"bucket": bucket, **_rate(len(mine), sum(1 for r in mine if r.outcome == "worked"))})
    return {
        "kind": kind, "model": model, "shown": len(rows), "agreed": sum(1 for r in rows if r.agreed is True),
        "overruled": sum(1 for r in rows if r.agreed is False), "dismissed": counts["dismissed"],
        "outcomes": {o: counts[o] for o in OUTCOMES}, "worked_applied": _worked(rows),
        "worked_recommended": _worked([r for r in rows if r.agreed is True]), "calibration": calibration,
        "streak": _streak(rows), "opus_vs_sonnet": _opus_vs_sonnet(rows), "people": _people(rows),
    }


def scoreboard(engine: Engine, days: int, now: datetime) -> dict[str, Any]:
    """Per kind, and per kind and model, over the last `days` days. A rate on fewer than 5 rows carries `few: true`."""
    since = _stamp(now - timedelta(days=days))
    with Session(engine) as s:
        rows = list(s.exec(select(SuggestionRow).where(SuggestionRow.role == ROLE, col(SuggestionRow.at) >= since)).all())
    out: list[dict[str, Any]] = []
    for kind in sorted({r.kind for r in rows}):
        of_kind = [r for r in rows if r.kind == kind]
        out.append(_stats(kind, None, of_kind))
        for model in sorted({r.model for r in of_kind if r.model}):
            out.append(_stats(kind, model, [r for r in of_kind if r.model == model]))
    return {"days": days, "kinds": out}


# ---- the brief -----------------------------------------------------------------------------------


def track_record_section(engine: Engine, kind: str, now: datetime) -> list[str]:
    """"Your track record for <kind>" for the brief: the last 30 days, only with 3 or more rows, cut to 1,000 characters."""
    since = _stamp(now - timedelta(days=BRIEF_DAYS))
    with Session(engine) as s:
        rows = list(s.exec(select(SuggestionRow).where(
            SuggestionRow.role == ROLE, SuggestionRow.kind == kind, col(SuggestionRow.at) >= since,
        ).order_by(col(SuggestionRow.at), col(SuggestionRow.id))).all())
    if len(rows) < BRIEF_MIN_ROWS:
        return []
    decided = [r for r in rows if r.agreed is not None]
    taken = [r for r in decided if r.agreed]
    overruled = [r for r in decided if not r.agreed]
    lines = [f"## Your track record for {kind} (last {BRIEF_DAYS} days)", ""]
    lines.append(f"- Your recommendation was taken {len(taken)} of {len(decided)} times it was decided ({len(rows)} suggestions).")
    if overruled:
        instead = ", ".join(f"{name} x{n}" for name, n in Counter(r.chosen for r in overruled).most_common())
        lines.append(f"- Chosen instead: {instead}.")
    applied = [r for r in rows if r.applied_at is not None and r.outcome in SETTLED_APPLIED]
    if applied:
        lines.append(f"- Applied options that worked: {sum(1 for r in applied if r.outcome == 'worked')} of {len(applied)}.")
    for r in overruled[-3:][::-1]:
        lines.append(f"- Overruled on {r.at[:10]}: {r.recommended} -> {r.chosen} -> {r.outcome}")
    text = "\n".join(lines)
    if len(text) > BRIEF_LIMIT:
        text = text[: BRIEF_LIMIT - 1].rstrip() + "…"
    return text.split("\n")
