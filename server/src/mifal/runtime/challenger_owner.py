"""Challenger patterns about the owner's own decisions (#1211, docs/challenger.md "Owner patterns"): rules O1 to O7.

Code only, no model. A rule is a pure function of data that is already loaded plus `now`; it returns a `Pattern` only
when it has at least `MIN_CASES` cases inside the last `WINDOW_DAYS` days. The text of a pattern is counts and averages,
never a judgement, and its title is a question. `collect` loads the data (DB, scorecards, run files, the brain vault)
and runs the rules. A source that is missing gives no cases, never an error."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, select

from ..db import IssueRow, ScorecardRow, SuggestionRow, TriageRow
from . import scorecard
from .paths import RuntimePaths

log = logging.getLogger("mifal.challenger_owner")

MIN_CASES = 3
WINDOW_DAYS = 30
_RETIRE_QUICKLY_DAYS = 30


@dataclass
class Pattern:
    key: str  # stable id of the pattern, e.g. "O6:autonomy=1": rulings are kept per key
    rule: str
    title: str  # a question
    text: str  # counts and averages, no judgement
    cases: list[dict[str, str]] = field(default_factory=list)  # {ref, url, fact}

    @property
    def count(self) -> int:
        return len(self.cases)


@dataclass
class RunFacts:
    """What the rules need of one finished run in the window."""

    ticket: str
    seq: int
    at: datetime
    card: dict[str, Any]
    url: str = ""
    owner_rerun: bool = False
    status: str = ""
    error_reason: str | None = None
    failed_node: str | None = None
    limits: list[str] = field(default_factory=list)

    @property
    def ref(self) -> str:
        return f"{self.ticket}/{self.seq}"


@dataclass
class RetiredNote:
    id: str
    approved_at: datetime
    retired_at: datetime
    retired_by: str = ""
    reason: str = ""


@dataclass
class Data:
    runs: list[RunFacts] = field(default_factory=list)
    bodies: dict[str, str] = field(default_factory=dict)  # ticket -> issue body
    urls: dict[str, str] = field(default_factory=dict)  # ticket -> issue url
    priority: dict[str, str] = field(default_factory=dict)  # ticket -> triage priority
    autonomy: dict[str, int] = field(default_factory=dict)  # ticket -> autonomy level
    suggestions: list[SuggestionRow] = field(default_factory=list)
    notes: list[RetiredNote] = field(default_factory=list)


# --- helpers --------------------------------------------------------------------------------------------------------


def window(now: datetime) -> tuple[datetime, datetime]:
    return now - timedelta(days=WINDOW_DAYS), now


def _in(at: datetime | None, now: datetime) -> bool:
    lo, hi = window(now)
    return at is not None and lo <= at <= hi


_CRITERIA = re.compile(r"acceptance criteria|done when", re.IGNORECASE)
_CHECKBOX = re.compile(r"^\s*[-*]\s*\[[ xX]\]", re.MULTILINE)


def has_criteria(body: str) -> bool:
    """A ticket has acceptance criteria when it says so, or lists at least 2 checkboxes."""
    return bool(_CRITERIA.search(body or "")) or len(_CHECKBOX.findall(body or "")) >= 2


def _avg(values: list[float]) -> str:
    return f"{sum(values) / len(values):.1f}" if values else "0.0"


def _serious_open(card: dict[str, Any]) -> int:
    """Serious findings of the run that were not a false alarm."""
    total = 0
    for slot in (card.get("review", {}).get("serious_findings") or {}).values():
        total += int(slot.get("total", 0)) - int(slot.get("not_confirmed", 0)) - int(slot.get("withdrawn", 0))
    return total


def _case(run: RunFacts, fact: str) -> dict[str, str]:
    return {"ref": run.ref, "url": run.url, "fact": fact}


def _latest_per_ticket(runs: list[RunFacts]) -> dict[str, RunFacts]:
    out: dict[str, RunFacts] = {}
    for r in sorted(runs, key=lambda r: r.seq):
        out[r.ticket] = r
    return out


# --- rules ----------------------------------------------------------------------------------------------------------


def rule_o1(data: Data, now: datetime) -> list[Pattern]:
    """Planner questions the owner skipped, in a run that later had a second plan or a serious finding."""
    cases, skipped, replans, findings = [], 0, 0, 0
    for r in data.runs:
        if not _in(r.at, now):
            continue
        settled = r.card.get("plan", {}).get("questions_settled_by")
        n = int(settled.get("skipped", 0)) if isinstance(settled, dict) else 0
        again = int(r.card.get("plan", {}).get("planner_steps", 1)) > 1
        serious = _serious_open(r.card)
        if n > 0 and (again or serious > 0):
            cases.append(_case(r, f"{n} skipped, {'second plan' if again else 'no second plan'}, {serious} serious findings"))
            skipped += n
            replans += int(again)
            findings += serious
    if len(cases) < MIN_CASES:
        return []
    text = (f"{len(cases)} runs in {WINDOW_DAYS} days had Planner questions the owner skipped ({skipped} questions) and "
            f"then a second plan ({replans} runs) or a serious finding ({findings} findings).")
    return [Pattern("O1", "O1", "Do skipped Planner questions come back later as findings or a second plan?", text, cases)]


def rule_o2(data: Data, now: datetime) -> list[Pattern]:
    """Tickets without acceptance criteria that took more than one review round, against tickets that had criteria."""
    rounds: dict[str, int] = {}
    last: dict[str, RunFacts] = {}
    for r in data.runs:
        if _in(r.at, now):
            rounds[r.ticket] = rounds.get(r.ticket, 0) + int(r.card.get("review", {}).get("rounds", 0))
            last[r.ticket] = r
    without = [t for t in rounds if t in data.bodies and not has_criteria(data.bodies[t])]
    with_ = [t for t in rounds if t in data.bodies and has_criteria(data.bodies[t])]
    bad = [t for t in without if rounds[t] > 1]
    if len(bad) < MIN_CASES:
        return []
    cases = [{"ref": t, "url": data.urls.get(t, ""), "fact": f"{rounds[t]} review rounds"} for t in sorted(bad)]
    text = (f"{len(bad)} of {len(without)} tickets without acceptance criteria took more than one review round "
            f"(average {_avg([rounds[t] for t in without])} rounds). {len(with_)} tickets with criteria averaged "
            f"{_avg([rounds[t] for t in with_])} rounds.")
    return [Pattern("O2", "O2", "Do tickets without acceptance criteria take more review rounds?", text, cases)]


def rule_o3(notes: list[RetiredNote], now: datetime) -> list[Pattern]:
    """Notes the owner approved that were retired within 30 days of the approval."""
    quick = [n for n in notes if _in(n.retired_at, now) and timedelta(0) <= n.retired_at - n.approved_at <= timedelta(days=_RETIRE_QUICKLY_DAYS)]
    if len(quick) < MIN_CASES:
        return []
    cases = [{"ref": n.id, "url": "", "fact": f"retired {(n.retired_at - n.approved_at).days} days after approval"
              + (f" ({n.retired_by})" if n.retired_by else "")} for n in sorted(quick, key=lambda n: n.id)]
    days = [float((n.retired_at - n.approved_at).days) for n in quick]
    text = f"{len(quick)} notes the owner approved were retired within {_RETIRE_QUICKLY_DAYS} days (average {_avg(days)} days)."
    return [Pattern("O3", "O3", "Are approved brain notes being retired soon after approval?", text, cases)]


def rule_o4(data: Data, now: datetime) -> list[Pattern]:
    """Owner retries or send-backs that failed the same way as the run before. A run with no `started_by` is skipped."""
    by_ticket: dict[str, list[RunFacts]] = {}
    for r in data.runs:
        by_ticket.setdefault(r.ticket, []).append(r)
    cases = []
    for runs in by_ticket.values():
        runs.sort(key=lambda r: r.seq)
        for prev, cur in zip(runs, runs[1:]):
            if (
                _in(cur.at, now) and cur.owner_rerun and cur.status == "failed" and prev.status == "failed"
                and cur.error_reason and cur.error_reason == prev.error_reason and cur.failed_node == prev.failed_node
            ):
                cases.append(_case(cur, f"failed again: {cur.error_reason}"))
    if len(cases) < MIN_CASES:
        return []
    text = f"{len(cases)} manual retries or send-backs in {WINDOW_DAYS} days failed the same way as the run before."
    return [Pattern("O4", "O4", "Do manual retries fail the same way again?", text, cases)]


def rule_o5(suggestions: list[SuggestionRow], now: datetime) -> list[Pattern]:
    """Manager suggestions the owner agreed to that failed, and dismissed ones whose problem came back."""
    def when(s: SuggestionRow) -> datetime | None:
        return scorecard._parse(s.outcome_at or s.at)  # noqa: SLF001

    failed = [s for s in suggestions if s.agreed and s.outcome == "failed" and _in(when(s), now)]
    stayed = []
    for s in suggestions:
        if s.outcome != "dismissed" or not _in(when(s), now):
            continue
        t = scorecard._parse(s.at)  # noqa: SLF001
        if any(o is not s and o.problem_key == s.problem_key and (scorecard._parse(o.at) or t) > t  # noqa: SLF001
               for o in suggestions if t is not None):
            stayed.append(s)
    cases = [{"ref": f"suggestion {s.id}", "url": "", "fact": f"agreed, failed: {s.problem_key}"} for s in failed]
    cases += [{"ref": f"suggestion {s.id}", "url": "", "fact": f"dismissed, problem stayed: {s.problem_key}"} for s in stayed]
    if len(cases) < MIN_CASES:
        return []
    text = (f"{len(failed)} manager suggestions the owner agreed to failed; {len(stayed)} dismissed ones had the same "
            f"problem again later.")
    return [Pattern("O5", "O5", "Do the manager's suggestions fail when agreed to, or leave the problem when dismissed?", text, cases)]


def rule_o6(data: Data, now: datetime) -> list[Pattern]:
    """The autonomy level or priority given at triage, against how the ticket went (rework or not a clean pass)."""
    latest = _latest_per_ticket([r for r in data.runs if _in(r.at, now)])
    out: list[Pattern] = []
    for kind, values in (("autonomy", data.autonomy), ("priority", data.priority)):
        groups: dict[str, list[str]] = {}
        for t in latest:
            if t in values and values[t] not in (None, ""):
                groups.setdefault(str(values[t]), []).append(t)
        for value, tickets in sorted(groups.items()):
            bad = [t for t in sorted(tickets) if latest[t].card.get("rework", {}).get("steps", 0) > 0 or not latest[t].card.get("clean_pass", False)]
            if len(bad) < MIN_CASES:
                continue
            share = [float(latest[t].card.get("rework", {}).get("share", 0.0)) for t in tickets]
            cases = [{"ref": t, "url": data.urls.get(t, ""), "fact": f"{kind} {value}, rework {latest[t].card.get('rework', {}).get('steps', 0)} steps"} for t in bad]
            text = (f"{len(bad)} of {len(tickets)} tickets given {kind} {value} had rework or no clean pass; "
                    f"average rework share {_avg(share)}.")
            out.append(Pattern(f"O6:{kind}={value}", "O6", f"Does giving {kind} {value} at triage match how the tickets went?", text, cases))
    return out


def rule_o7(data: Data, now: datetime) -> list[Pattern]:
    """A setting that was hit often: runs that ended or stopped on a limit, per limit. ("Never mattered" has no case to count.)"""
    by_limit: dict[str, list[RunFacts]] = {}
    for r in data.runs:
        if _in(r.at, now) and int(r.card.get("code", {}).get("limits_hit", 0)) > 0:
            for name in sorted(set(r.limits) or {"unknown"}):
                by_limit.setdefault(name, []).append(r)
    out = []
    for name, runs in sorted(by_limit.items()):
        if len(runs) < MIN_CASES:
            continue
        cases = [_case(r, f"hit limit {name}") for r in runs]
        text = f"{len(runs)} runs in {WINDOW_DAYS} days hit the limit {name} (average {_avg([float(r.card.get('code', {}).get('limits_hit', 0)) for r in runs])} hits per run)."
        out.append(Pattern(f"O7:{name}", "O7", f"Is the limit {name} set too low?", text, cases))
    return out


# --- loading --------------------------------------------------------------------------------------------------------


def _run_facts(paths: RuntimePaths, row: ScorecardRow, at: datetime) -> RunFacts:
    try:
        card = json.loads(row.data_json)
    except ValueError:
        card = {}
    f = RunFacts(ticket=row.ticket, seq=row.seq, at=at, card=card if isinstance(card, dict) else {})
    help_ = f.card.get("help", {})
    f.owner_rerun = help_.get("owner_reruns") == 1
    result = f.card.get("result", {})
    f.status, f.error_reason = str(result.get("status", "")), result.get("error_reason")
    if f.status == "failed" or int(f.card.get("code", {}).get("limits_hit", 0)) > 0:
        record = scorecard._load(paths, row.ticket, row.seq)  # noqa: SLF001
        if record is not None:
            failed = [s for s in record.steps if s.status == "failed"]
            f.failed_node = failed[-1].node_id if failed else None
            names = [str(s.error.reason) for s in record.steps if scorecard._limit(s.error)]  # noqa: SLF001
            if scorecard._limit(record.error):  # noqa: SLF001
                names.append(str(record.error.reason))
            f.limits = [n.split(":", 1)[1] for n in names]
    return f


def _retired_notes(vault_dir: Path | None) -> list[RetiredNote]:
    """Retired notes of the vault (`repos/*/*/retired/*.md`). The approval is the note's first commit on the vault's main
    branch (the history follows the `git mv`). A missing or broken vault gives none."""
    from .. import brain

    if vault_dir is None or not (vault_dir / ".git").exists():
        return []
    vault = brain.Vault(vault_dir)
    out: list[RetiredNote] = []
    try:
        for path in sorted(vault_dir.glob(f"repos/*/*/{brain.RETIRED_DIR}/*.md")):
            meta, _ = brain.split_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
            retired_at = scorecard._parse(str(meta.get("retired") or ""))  # noqa: SLF001
            rel = path.relative_to(vault_dir).as_posix()
            log_out = vault.git("log", "--follow", "--format=%cI", "--", rel, check=False).split()
            approved_at = scorecard._parse(log_out[-1]) if log_out else None  # noqa: SLF001
            if retired_at is None or approved_at is None:
                continue
            out.append(RetiredNote(rel, approved_at, retired_at, str(meta.get("retired_by") or ""), str(meta.get("retired_reason") or "")))
    except Exception as exc:  # noqa: BLE001 - a vault that cannot be read gives no cases
        log.debug("no retired notes: %s", exc)
    return out


def load(paths: RuntimePaths, engine: Engine, now: datetime, vault_dir: Path | None = None) -> Data:
    data = Data()
    lo, hi = window(now)
    with Session(engine) as s:
        cards = {(c.ticket, c.seq): c for c in s.exec(select(ScorecardRow)).all()}
        for r in scorecard.finished_runs(engine, lo, hi):
            row = cards.get((r.ticket, r.seq))
            at = scorecard._parse(r.finished_at)  # noqa: SLF001
            if row is not None and at is not None:
                f = _run_facts(paths, row, at)
                data.runs.append(f)
        for issue in s.exec(select(IssueRow)).all():
            data.bodies[str(issue.number)] = issue.body or ""
            data.urls[str(issue.number)] = issue.url or ""
            if issue.autonomy is not None:
                data.autonomy[str(issue.number)] = issue.autonomy
        for t in s.exec(select(TriageRow)).all():
            if t.priority:
                data.priority[str(t.number)] = t.priority
        data.suggestions = list(s.exec(select(SuggestionRow).where(SuggestionRow.role == "manager")).all())
    for r in data.runs:
        r.url = data.urls.get(r.ticket, "")
    data.notes = _retired_notes(vault_dir)
    return data


def collect(paths: RuntimePaths, engine: Engine, now: datetime, vault_dir: Path | None = None) -> list[Pattern]:
    """Every pattern of O1 to O7 that has at least 3 cases in the window."""
    data = load(paths, engine, now, vault_dir)
    out: list[Pattern] = []
    for rule in (rule_o1, rule_o2, rule_o4, rule_o6, rule_o7):
        out += rule(data, now)
    out += rule_o3(data.notes, now)
    out += rule_o5(data.suggestions, now)
    out.sort(key=lambda p: p.key)
    return out
