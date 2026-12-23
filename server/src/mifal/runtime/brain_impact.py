"""Whether a brain note helps: the failure it warns about, with and without it (docs/brain.md §12).

Everything here is derived from the step folders (`run.json`, each step's `brain.json`, a check's `result.json` and
output) and the note counters; nothing calls an agent and nothing edits a vault file. The measure only watches, except
for two acts: a note that was no use as filler for 30 days stops being used as filler, and a note whose warned-about
failure happened with it (or without it, twice) is queued for the librarian, whose answer goes through the pending diff.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, select

from .. import brain_index, brain_pack
from ..brain import Vault
from ..db import BrainFillerOff, BrainFillerOverride, BrainNoteUse, BrainRecheck, utcnow
from .paths import BRAIN_JSON, RESULT_JSON, STDERR_LOG, STDOUT_LOG

log = logging.getLogger("mifal.brain_impact")

FILLER_OFF_DAYS = 30  # no relevant delivery for this long (and the note itself this old): no more filler
TRIGGER_DAYS = 30  # the window of the two librarian triggers
TRIGGER_MIN = 2  # failures with the note, or missed deliveries, that queue it
SUMMARY_DAYS = 7
REASON_WITH = "failure-with-note"
REASON_MISSED = "missed-delivery"
_TAIL_BYTES = 6000
_MAX_LINES = 5  # failing lines kept as evidence

FLAGS = ("only_filler", "failure_with_it", "missed", "code_changed")


@dataclass
class FailureEvent:
    """One failed check step and the notes that warn about its output."""

    ticket: str
    run: int
    check_step: str
    node_id: str
    at: str
    tests: list[str]
    lines: list[str]
    text: str = field(repr=False, default="")
    coder_step: str | None = None  # the Coder step whose work the check tested
    coder_had: list[str] = field(default_factory=list)  # notes injected in that Coder's prompt
    fix_step: str | None = None  # the next Coder (the fix round) ...
    fix_had: list[str] = field(default_factory=list)
    fixed: bool | None = None  # ... and whether the next try of the same check passed (None: no fix round or try yet)
    warned: list[str] = field(default_factory=list)  # notes that would match this output (current note texts)
    with_note: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)

    def when(self) -> datetime | None:
        return parse_ts(self.at)

    def ref(self) -> dict[str, Any]:
        return {"ticket": self.ticket, "run": self.run, "check": self.check_step, "lines": self.lines[:_MAX_LINES], "at": self.at}


def parse_ts(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ---- scanning the step folders ------------------------------------------------------------------------------


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _tail(path: Path, limit: int = _TAIL_BYTES) -> str:
    try:
        with path.open("rb") as f:
            f.seek(0, 2)
            f.seek(max(f.tell() - limit, 0))
            return f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def _failure_text(step_dir: Path, step: dict[str, Any]) -> str:
    """What the pack matches a failed check on: the output tail of its `result.json`, else its output files, else its summary."""
    res = _read_json(step_dir / RESULT_JSON)
    details = res.get("details") if isinstance(res, dict) else None
    if isinstance(details, dict) and details.get("output_tail"):
        return str(details["output_tail"])
    files = step.get("files") if isinstance(step.get("files"), dict) else {}
    text = "\n".join(t for t in (
        _tail(step_dir / str(files.get("stdout") or STDOUT_LOG)), _tail(step_dir / str(files.get("stderr") or STDERR_LOG), 2000),
    ) if t)
    return text or str(step.get("summary") or "")


def _injected(step_dir: Path) -> list[str]:
    data = _read_json(step_dir / BRAIN_JSON)
    inj = data.get("injected") if isinstance(data, dict) else None
    return [n for n in inj if isinstance(n, str)] if isinstance(inj, list) else []


_CACHE: dict[str, tuple[tuple[int, int], list[FailureEvent]]] = {}
_CACHE_LOCK = threading.Lock()


def _run_events(runtime_root: Path, ticket: str, seq: int) -> list[FailureEvent]:
    """The failed check steps of one run, with the Coder prompts around them (cached by the run.json signature)."""
    run_dir = runtime_root / ticket / "runs" / str(seq)
    path = run_dir / "run.json"
    try:
        st = path.stat()
    except OSError:
        return []
    sig = (st.st_mtime_ns, st.st_size)
    key = str(path)
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit is not None and hit[0] == sig:
            return hit[1]
    data = _read_json(path)
    raw = data.get("steps") if isinstance(data, dict) else None
    steps = sorted((s for s in raw or [] if isinstance(s, dict) and isinstance(s.get("id"), str)), key=lambda s: s.get("index") or 0)
    out: list[FailureEvent] = []
    for i, s in enumerate(steps):
        if s.get("node_type") != "check" or s.get("outcome") != "fail":
            continue
        step_dir = run_dir / "steps" / s["id"]
        text = _failure_text(step_dir, s)
        tests, errors = brain_index.failure_query(text)
        ev = FailureEvent(
            ticket=ticket, run=seq, check_step=s["id"], node_id=str(s.get("node_id") or ""),
            at=str(s.get("finished_at") or s.get("started_at") or ""), tests=tests, lines=errors or tests, text=text,
        )
        for prev in reversed(steps[:i]):
            if prev.get("role") == "coder":
                ev.coder_step, ev.coder_had = prev["id"], _injected(run_dir / "steps" / prev["id"])
                break
        later = steps[i + 1:]
        retry = next((x for x in later if x.get("node_id") == s.get("node_id")), None)
        fix = next((x for x in later if x.get("role") == "coder"), None)
        if fix is not None and retry is not None and (fix.get("index") or 0) < (retry.get("index") or 0):
            ev.fix_step, ev.fix_had = fix["id"], _injected(run_dir / "steps" / fix["id"])
            ev.fixed = retry.get("outcome") == "pass" if retry.get("outcome") else None
        out.append(ev)
    with _CACHE_LOCK:
        _CACHE[key] = (sig, out)
    return out


def scan(runtime_root: Path, vault: Vault, repo: str) -> list[FailureEvent]:
    """Every failed check of the repo's runs, with the notes that warn about it, and which of them were in the prompt of
    the Coder whose work it tested ("with it") or were not ("missed delivery"). A note warns about a check when it would
    match its output the way the pack does (`brain_index.failure_query` and `brain_pack.failure_match`)."""
    notes = brain_index.pack_candidates(vault, repo)
    events: list[FailureEvent] = []
    if not runtime_root.is_dir():
        return events
    for ticket in sorted(p.name for p in runtime_root.iterdir() if p.is_dir() and (p.name.isdigit() or p.name == "explore")):
        runs = runtime_root / ticket / "runs"
        if not runs.is_dir():
            continue
        for seq in sorted(int(p.name) for p in runs.iterdir() if p.is_dir() and p.name.isdigit()):
            for cached in _run_events(runtime_root, ticket, seq):
                ev = FailureEvent(**{**cached.__dict__, "warned": [], "with_note": [], "missed": []})
                if cached.coder_step is not None and (cached.tests or cached.lines):
                    ev.warned = [n["id"] for n in notes if brain_pack.failure_match(n["body"], cached.tests, cached.lines)]
                had = set(cached.coder_had)
                ev.with_note = [n for n in ev.warned if n in had]
                ev.missed = [n for n in ev.warned if n not in had]
                events.append(ev)
    events.sort(key=lambda e: (e.at, e.ticket, e.run, e.check_step))
    return events


# ---- the numbers --------------------------------------------------------------------------------------------


def _in_window(ev: FailureEvent, since: datetime | None, until: datetime | None = None) -> bool:
    at = ev.when()
    if at is None:
        return since is None
    return (since is None or at >= since) and (until is None or at <= until)


def _rate(events: list[FailureEvent]) -> dict[str, int]:
    tried = [e for e in events if e.fixed is not None]
    return {"fixed": sum(1 for e in tried if e.fixed), "total": len(tried)}


def impact(
    events: list[FailureEvent], counters: dict[str, BrainNoteUse], now: datetime, window_days: int | None = None,
    lint_changed: set[str] | frozenset[str] = frozenset(), filler_off_since: dict[str, datetime] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """(per-note rows, baseline). Deliveries come from the counters; with it, missed and fixed after from `events`
    (the last `window_days` days when given). `baseline` is the fix rate of the failed checks no note warns about."""
    since = now - timedelta(days=window_days) if window_days else None
    evs = [e for e in events if _in_window(e, since)]
    ids = set(counters) | {n for e in evs for n in e.warned}
    rows: list[dict[str, Any]] = []
    for nid in sorted(ids):
        u = counters.get(nid)
        mine = [e for e in evs if nid in e.warned]
        with_it = [e for e in mine if nid in e.with_note]
        missed = [e for e in mine if nid in e.missed]
        after = [e for e in mine if nid in e.fix_had and e.fixed is not None]
        row = {
            "id": nid, "delivered": u.delivered if u else 0, "relevant": u.relevant if u else 0,
            "with_note": len(with_it), "missed": len(missed),
            "fixed_after": {"n": sum(1 for e in after if e.fixed), "m": len(after)},
            "last_delivered": _iso(u.last_delivered) if u and u.last_delivered else None,
            "filler_off_since": iso_day((filler_off_since or {}).get(nid)),
        }
        row["flags"] = flags(row, nid in lint_changed)
        rows.append(row)
    baseline = _rate([e for e in evs if not e.warned and e.fix_step is not None])
    return rows, baseline


def iso_day(dt: datetime | None) -> str | None:
    """The day of a moment, `YYYY-MM-DD`."""
    dt = _aware(dt)
    return dt.strftime("%Y-%m-%d") if dt else None


def _iso(dt: datetime | None) -> str | None:
    dt = _aware(dt)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def flags(row: dict[str, Any], code_changed: bool = False) -> list[str]:
    """The flags of an impact row: only ever filler, the failure still happens with it, a missed delivery, cites code that changed."""
    out = []
    if row["delivered"] > 0 and row["relevant"] == 0:
        out.append("only_filler")
    if row["with_note"] >= 1:
        out.append("failure_with_it")
    if row["missed"] >= 1:
        out.append("missed")
    if code_changed:
        out.append("code_changed")
    return out


def code_changed_ids(problems: list[str]) -> set[str]:
    """The note ids the lint reports as citing code that changed or went (`<path> cites missing code: ...`)."""
    return {p.split(" cites missing code", 1)[0].removesuffix(".md") for p in problems if " cites missing code" in p}


def summary(
    runtime_root: Path, vault: Vault, repo: str, events: list[FailureEvent], now: datetime, days: int = SUMMARY_DAYS,
) -> dict[str, Any]:
    """The last `days` days: agent steps with a `brain.json`, the average brain bytes per prompt, the share of the
    notes that went in as filler, and the failures a note warns about (with it / missed delivery)."""
    since = now - timedelta(days=days)
    sizes = {n["id"]: len(n["body"].encode("utf-8")) for n in brain_index.pack_candidates(vault, repo)}
    steps = total_bytes = reasoned = filler = 0
    if runtime_root.is_dir():
        for p in runtime_root.glob("*/runs/*/steps/*/" + BRAIN_JSON):
            try:
                at = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
            except OSError:
                continue
            if at < since:
                continue
            data = _read_json(p)
            if not isinstance(data, dict):
                continue
            steps += 1
            inj = [n for n in data.get("injected") or [] if isinstance(n, str)]
            total_bytes += int(data["bytes"]) if isinstance(data.get("bytes"), int) else sum(sizes.get(n, 0) for n in inj)
            reasons = data.get("reasons") if isinstance(data.get("reasons"), dict) else {}
            reasoned += sum(1 for n in inj if n in reasons)
            filler += sum(1 for n in inj if reasons.get(n) == "filler")
    evs = [e for e in events if _in_window(e, since) and e.warned]
    return {
        "steps": steps, "avg_brain_bytes": round(total_bytes / steps) if steps else 0,
        "filler_share": round(filler / reasoned, 3) if reasoned else 0.0,
        "warned": len(evs), "with_note": sum(1 for e in evs if e.with_note), "missed": sum(1 for e in evs if e.missed),
    }


def window_reached(runtime_root: Path, since: datetime, until: datetime) -> set[str]:
    """The notes that went into an agent prompt for a reason (`failure` or `paths`, not as filler) in steps that ran
    between `since` and `until` (the step's `brain.json` modification time)."""
    from .brain_usage import RELEVANT_REASONS

    out: set[str] = set()
    if not runtime_root.is_dir():
        return out
    for p in runtime_root.glob("*/runs/*/steps/*/" + BRAIN_JSON):
        try:
            at = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
        except OSError:
            continue
        if not since <= at <= until:
            continue
        data = _read_json(p)
        if not isinstance(data, dict):
            continue
        reasons = data.get("reasons") if isinstance(data.get("reasons"), dict) else {}
        out |= {n for n in data.get("injected") or [] if isinstance(n, str) and reasons.get(n) in RELEVANT_REASONS}
    return out


# ---- the filler rule ----------------------------------------------------------------------------------------


def _note_date(vault: Vault, note: brain_index.BrainNote) -> datetime | None:
    """When the note was last written: its `updated` or `verified` day, else its file's modification time."""
    for value in (note.updated, note.verified):
        dt = parse_ts(value[:10] + "T00:00:00+00:00") if value else None
        if dt is not None:
            return dt
    try:
        return datetime.fromtimestamp((vault.path / note.path).stat().st_mtime, tz=timezone.utc)
    except OSError:
        return None


def overrides(engine: Engine) -> dict[str, datetime]:
    with Session(engine) as s:
        return {r.note_id: _aware(r.on_at) or utcnow() for r in s.exec(select(BrainFillerOverride)).all()}


_MEASURED: dict[str, datetime] = {}


def measured_since(runtime_root: Path) -> datetime | None:
    """The day reasons began to be recorded: the oldest `brain.json` that has a `reasons` key. Steps before it carry no
    reason, so the 30-day filler clock cannot start earlier. None while no step has recorded one."""
    key = str(runtime_root)
    if key in _MEASURED:
        return _MEASURED[key]
    best: datetime | None = None
    if runtime_root.is_dir():
        for p in runtime_root.glob("*/runs/*/steps/*/" + BRAIN_JSON):
            data = _read_json(p)
            if not isinstance(data, dict) or "reasons" not in data:
                continue
            try:
                at = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
            except OSError:
                continue
            if best is None or at < best:
                best = at
    if best is not None:
        _MEASURED[key] = best
    return best


def filler_off(
    engine: Engine, vault: Vault, repo: str, now: datetime | None = None, notes: list[Any] | None = None,
    runtime_root: Path | None = None,
) -> dict[str, datetime]:
    """{note id: the day it stopped being used as filler}: a note with no relevant delivery for 30 days that is itself
    older than 30 days, unless the owner turned filler back on (then the 30 days count from that day)."""
    now = _aware(now) or utcnow()
    horizon = timedelta(days=FILLER_OFF_DAYS)
    use = {r.note_id: r for r in _counters(engine)}
    on = overrides(engine)
    out: dict[str, datetime] = {}
    floor: datetime | None = None
    if runtime_root is not None:
        floor = measured_since(runtime_root)
    clock_started = runtime_root is None or floor is not None  # else no step has recorded a reason: the 30 days wait
    listed = notes if notes is not None else brain_index.list_notes(vault, repo)
    for note in listed if clock_started else []:
        born = _note_date(vault, note)
        if born is None or now - born < horizon:
            continue
        u = use.get(note.id)
        last = _aware(u.last_relevant) if u is not None and u.last_relevant else None
        base = max([d for d in (last, born, on.get(note.id), floor) if d is not None])
        since = base + horizon
        if since <= now:
            out[note.id] = since
    mine = {n.id for n in listed}
    for nid, off in explicit_offs(engine).items():  # turned off by hand (#1217); a later "on" wins
        if nid in mine and nid not in out and (on.get(nid) is None or off > on[nid]):
            out[nid] = off
    return out


def filler_off_set(
    engine: Engine, vault: Vault, repo: str, now: datetime | None = None, runtime_root: Path | None = None,
) -> frozenset[str]:
    return frozenset(filler_off(engine, vault, repo, now, runtime_root=runtime_root))


def explicit_offs(engine: Engine) -> dict[str, datetime]:
    with Session(engine) as s:
        return {r.note_id: _aware(r.off_at) or utcnow() for r in s.exec(select(BrainFillerOff)).all()}


def turn_filler_off(engine: Engine, note_id: str, now: datetime | None = None, by: str = "challenger") -> None:
    """Stop using the note as filler now (#1217). A later `turn_filler_on` wins."""
    with Session(engine) as s:
        row = s.get(BrainFillerOff, note_id) or BrainFillerOff(note_id=note_id)
        row.off_at, row.by = now or utcnow(), by
        s.add(row)
        s.commit()


def turn_filler_on(engine: Engine, note_id: str, now: datetime | None = None) -> None:
    """The owner switch: the note is used as filler again, and the 30 days count from now."""
    with Session(engine) as s:
        row = s.get(BrainFillerOverride, note_id)
        if row is None:
            row = BrainFillerOverride(note_id=note_id)
        row.on_at = now or utcnow()
        s.add(row)
        s.commit()


def _counters(engine: Engine) -> list[BrainNoteUse]:
    with Session(engine) as s:
        return list(s.exec(select(BrainNoteUse)).all())


# ---- the librarian triggers ---------------------------------------------------------------------------------


def queue_actions(
    engine: Engine, vault: Vault, repo: str, events: list[FailureEvent], now: datetime | None = None,
) -> list[tuple[str, str]]:
    """Queue notes for the librarian (table `brain_recheck`, with the evidence): a note whose warned-about failure
    happened while it was in the prompt 2 times or more in 30 days, and a note with 2 or more missed deliveries in 30
    days. A note with an open row for the same reason, or queued for it in the last 30 days, is not queued again. Touches
    no vault file: the librarian's answer goes through the pending diff. Returns [(note id, reason)] newly queued."""
    now = _aware(now) or utcnow()
    since = now - timedelta(days=TRIGGER_DAYS)
    recent = [e for e in events if _in_window(e, since, now)]
    known = {n["id"] for n in brain_index.pack_candidates(vault, repo)}
    wanted: list[tuple[str, str, list[FailureEvent]]] = []
    for nid in sorted({n for e in recent for n in e.warned} & known):
        w = [e for e in recent if nid in e.with_note]
        m = [e for e in recent if nid in e.missed]
        if len(w) >= TRIGGER_MIN:
            wanted.append((nid, REASON_WITH, w))
        if len(m) >= TRIGGER_MIN:
            wanted.append((nid, REASON_MISSED, m))
    queued: list[tuple[str, str]] = []
    with Session(engine) as s:
        for nid, reason, evs in wanted:
            rows = s.exec(select(BrainRecheck).where(BrainRecheck.note_id == nid, BrainRecheck.reason == reason)).all()
            if any(r.done_at is None or (_aware(r.queued_at) or now) > since for r in rows):
                continue
            s.add(BrainRecheck(
                note_id=nid, reason=reason, queued_at=now,
                evidence=json.dumps({"failures": [e.ref() for e in evs[-5:]], "count": len(evs)}),
            ))
            queued.append((nid, reason))
        s.commit()
    return queued


def evidence_text(reason: str, evidence: str) -> str:
    """The librarian's brief for a measured reason: the runs, the check and the failing lines."""
    try:
        data = json.loads(evidence or "{}")
    except ValueError:
        return ""
    lines = [
        "The warned-about failure happened while this note was in the prompt: propose rewording the note so the agent avoids it."
        if reason == REASON_WITH else
        "The failure this note warns about happened while the note was not in the prompt (missed delivery): propose `paths` "
        "or wording that would have matched, so the note reaches that step."
    ]
    for f in data.get("failures") or []:
        shown = "; ".join(str(x) for x in f.get("lines") or [])
        lines.append(f"- run #{f.get('ticket')}/{f.get('run')}, check step {f.get('check')}: {shown[:300]}")
    return "\n".join(lines)


# ---- the daily ----------------------------------------------------------------------------------------------


def daily_numbers(
    events: list[FailureEvent], engine: Engine, vault: Vault, repo: str, since: datetime, until: datetime,
    runtime_root: Path | None = None,
) -> dict[str, int]:
    """For "Since last daily": failures a note warns about, how many with the note missing, notes flagged in the window
    (queued for a measured reason, or no longer used as filler since then)."""
    evs = [e for e in events if e.warned and _in_window(e, since, until)]
    with Session(engine) as s:
        rows = s.exec(select(BrainRecheck).where(BrainRecheck.reason.in_((REASON_WITH, REASON_MISSED)))).all()  # type: ignore[attr-defined]
    flagged = {r.note_id for r in rows if since <= (_aware(r.queued_at) or since) <= until}
    try:
        flagged |= {n for n, d in filler_off(engine, vault, repo, until, runtime_root=runtime_root).items() if since <= d <= until}
    except Exception as exc:  # noqa: BLE001 - a line of the daily is never worth failing it
        log.warning("daily: could not read the filler rule: %s", exc)
    return {"warned": len(evs), "missed": sum(1 for e in evs if e.missed), "flagged": len(flagged)}
