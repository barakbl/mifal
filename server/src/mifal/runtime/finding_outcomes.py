"""What happened to every reviewer finding (docs/phase2.md "Findings and their outcomes").

`compute` is a pure function of a run folder: `run.json`, the `verdict.json` of every reviewer step and the
`diff.patch` of every coder step. `record_run` upserts its rows into the repo's `findings` table. The engine calls it
after each reviewer verdict and when the run finishes; the one-time backfill (`findings_backfill`) calls the same
function for the run folders that exist, so live and backfilled rows agree and running it again changes nothing.

Outcomes, per reviewer node and round (a round is a succeeded step of that node; the next round is the node's next one):
- `nice_to_have`: the state of its follow-up: `follow_up` (pending), `ticket` or `closed`.
- blocking / should-fix with a next round of the same reviewer: it is repeated -> `raised_again` (a next finding names
  it in `repeats`, or has the same file and text, or the same file and a close text once an opening like "Still not
  fixed:" is removed); else a coder step between the two rounds changed any file -> `fixed`; else the reviewer dropped
  it: `withdrawn` (neither fixed nor open).
- no next round, once the run ended: `open_at_delivery` (delivered) or `not_reached` (ended before a fix round).
  A run that is still active leaves the outcome empty."""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from ..db import FindingRow, FollowUp, utcnow
from ..schemas import RunRecord, StepRecord
from . import states
from .paths import DIFF_PATCH, FINDINGS_JSON, VERDICT_JSON, RuntimePaths

log = logging.getLogger("mifal.finding_outcomes")

FOLLOW_UP_MAX = 2000  # the same cap `RunExecutor._save_follow_ups` puts on a follow-up summary
SUMMARY_KEY_MAX = 120
_FOLLOW_UP_OUTCOME = {"pending": "follow_up", "ticket": "ticket", "closed": "closed"}
_DIFF_FILE = re.compile(r"^diff --git a/(?:.+?) b/(.+)$", re.MULTILINE)

#: what counts as "accepted" in the Reviewers table
ACCEPTED_OUTCOMES = ("fixed", "ticket")


def follow_up_state(status: str, ticket_number: int | None) -> str:
    """A follow-up that became a ticket stays `ticket` when that ticket closes; only one closed without a ticket is `closed`."""
    return "ticket" if status == "closed" and ticket_number is not None else status


def normalise(summary: str) -> str:
    """Lowercase, punctuation to spaces, whitespace collapsed, the first ~120 characters."""
    return " ".join(re.sub(r"[^\w]+", " ", (summary or "").lower()).split())[:SUMMARY_KEY_MAX]


def _norm_file(file: str | None) -> str:
    f = (file or "").strip().replace("\\", "/")
    while f.startswith("./"):
        f = f[2:]
    return f.lstrip("/")


def changed_files(diff_patch: str) -> set[str]:
    """The paths a `git show` patch changed (the `b/` side of each `diff --git` header)."""
    return {_norm_file(m.group(1)) for m in _DIFF_FILE.finditer(diff_patch or "")}


_SEVERITY_RANK = {"blocking": 0, "should_fix": 1, "nice_to_have": 2}
_NOT_FIXED_OPENING = re.compile(
    r"^\W*(?:still\s+(?:not\s+fixed|open|unfixed|not\s+addressed|missing|broken)|not\s+fixed|"
    r"(?:partly|partially)\s+fixed|unfixed|not\s+addressed|remains?|still)\b(?:\s*\([^)]*\))?\s*[:\-\u2013\u2014]?\s*",
    re.IGNORECASE,
)


def review_order(severities: Iterable[str]) -> list[int]:
    """The indexes of a verdict's findings in the order "Your previous review" numbers them (a stable severity sort):
    number n of that list is `findings[review_order(...)[n - 1]]`."""
    sev = list(severities)
    return sorted(range(len(sev)), key=lambda i: _SEVERITY_RANK.get(sev[i], 3))


def _strip_opening(summary: str) -> tuple[str, bool]:
    """The summary without an opening such as "Still not fixed:", and whether it had one."""
    rest = _NOT_FIXED_OPENING.sub("", summary or "", count=1)
    return rest, rest != (summary or "")


def _text_close(a: str, b: str) -> bool:
    from . import finding_merge  # imports this module

    ia, ib = finding_merge.item_of(a)[0], finding_merge.item_of(b)[0]
    if ia and ib and ia != ib:  # two different spec requirements are different problems
        return False
    if finding_merge.similar(a, b):
        return True
    wa, wb = finding_merge._content_words(a), finding_merge._content_words(b)
    if wa and wb:
        shared = len(wa & wb)
        if (shared >= finding_merge.ACCEPTED_MIN_SHARED
                and shared / min(len(wa), len(wb)) >= finding_merge.ACCEPTED_OVERLAP
                and shared / max(len(wa), len(wb)) >= finding_merge.ACCEPTED_OVERLAP_LARGER):
            return True
    return bool(ia and ia == ib)


def _repeated(findings: list[dict[str, Any]], nxt: list[dict[str, Any]]) -> set[int]:
    """The indexes of `findings` that a finding of the next round repeats."""
    order = review_order(str(f.get("severity") or "") for f in findings)
    hit: set[int] = set()
    for g in nxt:
        gfile, gsum = _norm_file(g.get("file")), str(g.get("summary") or "")
        rep = g.get("repeats")
        if isinstance(rep, int) and not isinstance(rep, bool) and 1 <= rep <= len(order):
            hit.add(order[rep - 1])
            continue
        gkey = normalise(gsum)
        gtext, opened = _strip_opening(gsum)
        matched = False
        for i, f in enumerate(findings):
            fsum = str(f.get("summary") or "")
            if _norm_file(f.get("file")) != gfile:
                continue
            if normalise(fsum) == gkey or (_text_close(_strip_opening(fsum)[0], gtext)):
                hit.add(i)
                matched = True
        if opened and not matched:  # "still not fixed" about something we cannot match: unsure means raised again
            for i, f in enumerate(findings):
                if _norm_file(f.get("file")) == gfile and str(f.get("severity") or "") != "nice_to_have":
                    hit.add(i)
    return hit


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def _read_findings(path: Path) -> list[dict[str, Any]] | None:
    """The findings of a verdict file; None when the file is missing or unreadable (old runs)."""
    raw = _read_text(path)
    if raw is None:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    items = data.get("findings") if isinstance(data, dict) else None
    return [f for f in items if isinstance(f, dict)] if isinstance(items, list) else []


def _end_outcome(status: str) -> str | None:
    if status == "succeeded":
        return "open_at_delivery"
    if states.is_failed_or_cancelled(status) or states.is_cancelled_or_interrupted(status):
        return "not_reached"
    return None  # queued / running / waiting: the run may still act on it


def compute(
    record: RunRecord, paths: RuntimePaths, follow_ups: dict[tuple[str, str], tuple[int, str]] | None = None,
) -> list[dict[str, Any]]:
    """The finding rows of one run (dicts of `FindingRow` columns, `outcome` included). Missing verdict or diff files
    are skipped without an error. `follow_ups` maps (reviewer, summary) to (follow-up id, status)."""
    follow_ups = follow_ups or {}
    steps = sorted(record.steps, key=lambda s: s.index)
    coder_changes: list[tuple[int, set[str]]] = []
    for s in steps:
        if s.role == "coder":
            patch = _read_text(paths.step_dir(record.ticket, record.seq, s.id) / DIFF_PATCH)
            coder_changes.append((s.index, changed_files(patch) if patch else set()))

    rounds: dict[str, list[tuple[StepRecord, list[dict[str, Any]]]]] = defaultdict(list)
    for s in steps:
        if s.role != "reviewer" or s.status != "succeeded":
            continue
        findings = _read_findings(paths.step_dir(record.ticket, record.seq, s.id) / VERDICT_JSON)
        if findings is not None:
            rounds[s.node_id].append((s, findings))

    end = _end_outcome(record.status)
    rows: list[dict[str, Any]] = []
    for node_rounds in rounds.values():
        seen_nice: set[tuple[str, str]] = set()
        for n, (step, findings) in enumerate(node_rounds):
            nxt = node_rounds[n + 1] if n + 1 < len(node_rounds) else None
            repeated = _repeated(findings, nxt[1]) if nxt else set()
            changed = bool(nxt) and any(c for idx, c in coder_changes if step.index < idx < nxt[0].index)
            for ordinal, f in enumerate(findings):
                severity = str(f.get("severity") or "")
                summary = str(f.get("summary") or "").strip()
                file = _norm_file(f.get("file"))
                key = (file, normalise(summary))
                follow_up_id: int | None = None
                if severity == "nice_to_have":
                    if key in seen_nice:  # a loop reports the same suggestion each round: one row, the first
                        continue
                    seen_nice.add(key)
                    hit = follow_ups.get((step.node_name, summary[:FOLLOW_UP_MAX]))
                    follow_up_id = hit[0] if hit else None
                    outcome = _FOLLOW_UP_OUTCOME.get(hit[1], "follow_up") if hit else "follow_up"
                elif nxt is not None:
                    outcome = "raised_again" if ordinal in repeated else ("fixed" if changed else "withdrawn")
                else:
                    outcome = end  # type: ignore[assignment]
                line = f.get("line")
                rows.append({
                    "run_ticket": record.ticket, "run_seq": record.seq, "round": n + 1, "step_id": step.id,
                    "node_id": step.node_id, "reviewer": step.node_name, "ordinal": ordinal, "severity": severity,
                    "summary": summary, "file": str(f.get("file") or "") or None,
                    "line": line if isinstance(line, int) else None, "outcome": outcome,
                    "follow_up_id": follow_up_id, "workflow_id": record.workflow_id, "duplicate_of": None,
                })
    _apply_join_decisions(record, paths, steps, rows)
    return rows


def _apply_join_decisions(record: RunRecord, paths: RuntimePaths, steps: list[StepRecord], rows: list[dict[str, Any]]) -> None:
    """What a failed join decided (its `findings.json`): a finding merged into another gets outcome `duplicate_of`,
    one the checker did not confirm gets `not_confirmed`. Blocking and should-fix findings only; runs without the
    file keep their computed outcomes."""
    by_key = {(r["step_id"], r["ordinal"]): r for r in rows}
    for s in steps:
        if s.node_type != "join":
            continue
        raw = _read_text(paths.step_dir(record.ticket, record.seq, s.id) / FINDINGS_JSON)
        try:
            groups = json.loads(raw).get("groups") if raw else None
        except (ValueError, AttributeError):
            groups = None
        for g in groups if isinstance(groups, list) else []:
            members = [tuple(m) for m in g.get("members") or [] if isinstance(m, list) and len(m) == 2]
            if not members:
                continue
            check = (g.get("finding") or {}).get("check") or {}
            primary = by_key.get(members[0])  # type: ignore[arg-type]
            if primary is not None and check.get("status") == "not_confirmed" and primary["severity"] != "nice_to_have":
                primary["outcome"] = "not_confirmed"
            for m in members[1:]:
                row = by_key.get(m)  # type: ignore[arg-type]
                if row is not None and row["severity"] != "nice_to_have":
                    row["outcome"] = "duplicate_of"
                    row["duplicate_of"] = f"{members[0][0]}:{members[0][1]}"


def _follow_up_map(session: Session, record: RunRecord) -> dict[tuple[str, str], tuple[int, str]]:
    stmt = select(FollowUp).where(FollowUp.run_ticket == record.ticket, FollowUp.run_seq == record.seq)
    return {(r.reviewer, r.summary): (r.id, follow_up_state(r.status, r.ticket_number))
            for r in session.exec(stmt).all() if r.id is not None}


def record_run(engine: Engine, paths: RuntimePaths, record: RunRecord) -> int:
    """Upsert the run's finding rows (and drop rows of steps that no longer exist). Returns the number of rows.
    `outcome_at` moves only when the outcome changes. Safe to repeat."""
    for attempt in (1, 2):
        try:
            return _record_run_once(engine, paths, record)
        except IntegrityError:  # a second writer inserted the same (step, ordinal) between our read and insert
            if attempt == 2:
                raise
    raise AssertionError("unreachable")


def _record_run_once(engine: Engine, paths: RuntimePaths, record: RunRecord) -> int:
    now: datetime = utcnow()
    with Session(engine) as s:
        wanted = compute(record, paths, _follow_up_map(s, record))
        existing = {
            (r.step_id, r.ordinal): r
            for r in s.exec(select(FindingRow).where(
                FindingRow.run_ticket == record.ticket, FindingRow.run_seq == record.seq)).all()
        }
        keep: set[tuple[str, int]] = set()
        for w in wanted:
            k = (w["step_id"], w["ordinal"])
            keep.add(k)
            row = existing.get(k)
            if row is None:
                s.add(FindingRow(**w, outcome_at=now if w["outcome"] else None))
                continue
            changed_outcome = row.outcome != w["outcome"]
            for col_name, value in w.items():
                setattr(row, col_name, value)
            if changed_outcome:
                row.outcome_at = now if w["outcome"] else None
            s.add(row)
        for k, row in existing.items():
            if k not in keep:
                s.delete(row)
        s.commit()
    return len(wanted)


def sync_follow_up_outcomes(engine: Engine, follow_up_ids: Iterable[int] | None = None) -> None:
    """Copy follow-up states onto their findings. Never raises: a follow-up change must not fail on bookkeeping."""
    try:
        now = utcnow()
        with Session(engine) as s:
            stmt = select(FindingRow).where(col(FindingRow.follow_up_id).is_not(None))
            if follow_up_ids is not None:
                ids = list(follow_up_ids)
                if not ids:
                    return
                stmt = stmt.where(col(FindingRow.follow_up_id).in_(ids))
            rows = list(s.exec(stmt).all())
            states = {
                fid: follow_up_state(st, tn) for fid, st, tn in s.exec(
                    select(FollowUp.id, FollowUp.status, FollowUp.ticket_number).where(
                    col(FollowUp.id).in_({r.follow_up_id for r in rows}))).all()
            } if rows else {}
            for r in rows:
                outcome = _FOLLOW_UP_OUTCOME.get(states.get(r.follow_up_id, ""), None)
                if outcome and outcome != r.outcome:
                    r.outcome, r.outcome_at = outcome, now
                    s.add(r)
            s.commit()
    except Exception:  # noqa: BLE001
        log.warning("could not sync finding outcomes with follow-ups", exc_info=True)
