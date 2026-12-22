"""Premortem scoring (docs/skills.md, "Premortem"; #1051): each stored risk of a ticket is checked against the signs its
runs showed, and written to the suggestion ledger (`suggestions`, role `premortem`, kind = the sign).

| | the sign happened | it did not |
|---|---|---|
| a risk named it | `hit` | `false_alarm` (`prevented?` when the ticket carried the risk's prevention) |
| no risk named it | `blind_spot` (a row with no risk) | |

Files are the truth: the signs come from `run.json` and the merge stage files, never from the `runs` table. Everything
here takes `now`, so a test runs on a fake clock. The functions are blocking (files, SQLite): call them in a thread."""

from __future__ import annotations

import json
import logging
import re
import threading
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

from . import premortem
from .config import Project
from .db import IssueRow, PremortemRiskRow, RunRow, SuggestionRow
from .runtime.paths import RuntimePaths
from .runtime.runindex import RunIndex
from .runtime.states import FINISHED
from .vcs.git import GitCli, GitError
from .schemas import PREMORTEM_SIGNS, MergeStageRecord, RunRecord

log = logging.getLogger("mifal.premortem")

ROLE = "premortem"
OUTCOMES = ("hit", "false_alarm", "blind_spot", "prevented?", "pending")
#: outcomes that count as a scored ticket (a `prevented?` row has an unknown counterfactual; `pending` is not settled)
SCORED = ("hit", "false_alarm", "blind_spot")
#: how long after the merge a revert, red main or Prod verify failure still counts as the merge's
AFTER_MERGE_DAYS = 7
BASE_LOG_LIMIT = 500  # newest base commits read for a revert or a red commit
FEW = 5  # a rate on fewer rows than this is shown as counts
TRACK_RECORD_TICKETS = 10  # the prompt gets its track record only with this many scored tickets
TRACK_RECORD_LIMIT = 1000
TRACK_RECORD_DAYS = 365


def _dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


# ---- what a ticket showed ---------------------------------------------------------------------------------------


def _ticket_records(project: Project, engine: Engine, ticket: str) -> list[RunRecord]:
    with Session(engine) as s:
        rows = list(s.exec(select(RunRow).where(
            RunRow.ticket == ticket, col(RunRow.kind).in_(("issue", "feedback")),
        ).order_by(col(RunRow.seq))).all())
    return RunIndex(project, engine)._load_rows(rows)  # noqa: SLF001 - skips unreadable run.json files


def merge_stage_signs(project: Project, ticket: str) -> set[str]:
    """`merge_conflict` when a merge stage of the ticket failed on a conflict (`merge/stages/<n>.json`)."""
    folder = RuntimePaths(project).merge_stages_dir(ticket)
    if not folder.is_dir():
        return set()
    for path in sorted(folder.glob("*.json")):
        try:
            stage = MergeStageRecord.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("unreadable merge stage %s", path)
            continue
        if stage.category == "conflict":
            return {"merge_conflict"}
    return set()


def _verify_failed(project: Project, engine: Engine, prs: set[int], merged_at: datetime) -> bool:
    """A Prod verify run of the merged PR failed (or rolled back, or opened a revert PR) within 7 days of the merge."""
    until = merged_at + timedelta(days=AFTER_MERGE_DAYS)
    with Session(engine) as s:
        rows = list(s.exec(select(RunRow).where(RunRow.kind == "verify")).all())
    for rec in RunIndex(project, engine)._load_rows(rows):  # noqa: SLF001
        info = rec.verify
        if info is None or info.pr not in prs:
            continue
        started = _dt(rec.started_at or rec.created_at)
        if started is None or not merged_at <= started <= until:
            continue
        if rec.status == "failed" or info.revert_pr is not None or info.recovery in ("toggled_off", "rolled_back"):
            return True
    return False


def _token(numbers: set[int]) -> re.Pattern[str]:
    return re.compile(r"(?<![\w#])#(?:%s)(?!\d)" % "|".join(str(n) for n in sorted(numbers)))


def _red_shas(engine: Engine) -> set[str]:
    """Base commits mifal judged red: the really-red store (`base_red`), the base health notes with failed tests, and a
    red snapshot."""
    from . import base_health, base_red

    shas = set(base_red._load(engine)["shas"])  # noqa: SLF001
    health = base_health._load(engine)  # noqa: SLF001
    shas |= {sha for sha, mine in health["commits"].items() if isinstance(mine, dict) and mine.get("failed")}
    snap = base_health.snapshot(engine)
    if snap is not None and snap.state == "red" and snap.sha:
        shas.add(snap.sha)
    return shas


def _base_commits(project: Project) -> list[tuple[str, str, str]]:
    """(sha, committed-at ISO, subject) of the newest first-parent commits of the base branch, newest first. Empty when
    the clone has no such branch."""
    from .settings import load_settings

    base = load_settings(project).base_branch or "main"
    git = GitCli(project.root)
    for ref in (f"origin/{base}", base):
        try:
            return git.recent_first_parent(ref, BASE_LOG_LIMIT)
        except GitError:
            continue
    log.info("premortem: no base branch %s to read reverts from", base)
    return []


def _base_trouble(project: Project, engine: Engine, numbers: set[int], merged_at: datetime) -> bool:
    """A revert of the merge, or main gone red on it, within 7 days of the merge. Both are read from the base branch:
    a `Revert` commit whose subject names the PR or ticket (`Revert "... (#12)"`, what `git revert` and GitHub write), or a
    commit that names it and that mifal judged red."""
    until = merged_at + timedelta(days=AFTER_MERGE_DAYS)
    token = _token(numbers)
    commits = [
        (sha, subject) for sha, at, subject in _base_commits(project)
        if (when := _dt(at)) is not None and merged_at <= when <= until and token.search(subject)
    ]
    if any(subject.startswith("Revert") for _, subject in commits):
        return True
    red = _red_shas(engine) if commits else set()
    return any(sha in red for sha, _ in commits)


def after_merge_state(project: Project, engine: Engine, records: list[RunRecord], now: datetime) -> tuple[bool, bool]:
    """(did a revert, red main or a Prod verify failure follow the merge, is that settled). Settled when it happened or
    when the 7 days after the merge are over; a ticket that was not merged is not settled."""
    merged = [(m, r.pr.number) for r in records if r.pr is not None and (m := _dt(r.pr.merged_at)) is not None]
    if not merged:
        return False, False
    merged_at = min(m for m, _ in merged)
    numbers = {n for _, n in merged} | {int(r.ticket) for r in records if r.ticket.isdigit()}
    if _verify_failed(project, engine, {n for _, n in merged}, merged_at) or _base_trouble(project, engine, numbers, merged_at):
        return True, True
    return False, now >= merged_at + timedelta(days=AFTER_MERGE_DAYS)


def _signs_of(project: Project, engine: Engine, ticket: str, records: list[RunRecord], now: datetime) -> tuple[set[str], bool]:
    """(the signs, whether the `after_merge` question is settled)."""
    signs: set[str] = set()
    for rec in records:
        signs |= premortem.run_signs(rec)
    signs |= merge_stage_signs(project, ticket)
    happened, settled = after_merge_state(project, engine, records, now)
    if happened:
        signs.add("after_merge")
    return signs, settled


def ticket_signs(project: Project, engine: Engine, ticket: str, now: datetime) -> set[str]:
    """The signs a ticket showed: the union of `premortem.run_signs` over all its runs (the first run and the feedback
    runs of a send-back count together), the merge stage's conflict, and what followed the merge. One test per sign."""
    return _signs_of(project, engine, ticket, _ticket_records(project, engine, ticket), now)[0]


# ---- the ledger rows --------------------------------------------------------------------------------------------


def _latest_risks(s: Session, issue: int) -> list[PremortemRiskRow]:
    rows = list(s.exec(select(PremortemRiskRow).where(PremortemRiskRow.issue == issue).order_by(
        col(PremortemRiskRow.created_at), col(PremortemRiskRow.id))).all())
    if not rows:
        return []
    sha = rows[-1].prompt_sha
    return [r for r in rows if r.prompt_sha == sha]


def _carried(body: str, risk: PremortemRiskRow) -> bool:
    """The ticket carried the risk's prevention: the Risks section is in the issue body with the risk's line."""
    prevention = risk.prevention.strip()
    return bool(prevention) and premortem.SECTION_HEADING in body and prevention in body


LATE_UPGRADE = ("false_alarm", "prevented?")


def _put(
    s: Session, key: str, issue: int, risk: PremortemRiskRow | None, sign: str, outcome: str, reason: str,
    model: str | None, sha: str | None, now: datetime,
) -> None:
    row = s.exec(select(SuggestionRow).where(SuggestionRow.role == ROLE, SuggestionRow.problem_key == key)).first()
    if row is not None and row.outcome != "pending":
        # settled: scoring twice changes nothing. The one exception: a sign can show up after the first run ends (a
        # merge conflict, a send-back run), so a `false_alarm` or `prevented?` turns into a `hit`, never the reverse.
        if not (outcome == "hit" and row.outcome in LATE_UPGRADE):
            return
    if row is None:
        options = [{"risk": risk.risk, "likelihood": risk.likelihood, "prevention": risk.prevention}] if risk else []
        row = SuggestionRow(
            at=now.isoformat(), role=ROLE, kind=sign, problem_key=key, ticket=issue, model=model, prompt_sha=sha,
            options_json=json.dumps(options), recommended=sign if risk else None,
        )
    row.outcome = outcome
    if outcome != "pending":
        row.outcome_at, row.outcome_reason = now.isoformat(), reason
    s.add(row)


_LOCKS: dict[tuple[str, int], threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _ticket_lock(engine: Engine, issue: int) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault((str(engine.url), issue), threading.Lock())


def score_ticket(project: Project, engine: Engine, issue: int, now: datetime) -> int:
    """Score the Premortem of `issue` once its runs have ended; returns how many rows were written or settled. Does
    nothing while a run of the ticket is queued or running, or when the ticket has no stored risks. Safe to call again:
    a settled row is never changed; an `after_merge` risk stays `pending` until the merge's 7 days are over.
    Two scorings of one ticket run one after the other (a lock per ticket), so a `(role, problem_key)` is written once."""
    with _ticket_lock(engine, issue):
        return _score_ticket(project, engine, issue, now)


def _score_ticket(project: Project, engine: Engine, issue: int, now: datetime) -> int:
    ticket = str(issue)
    with Session(engine) as s:
        risks = _latest_risks(s, issue)
        body = s.get(IssueRow, issue)
        body_text = body.body if body is not None else ""
    if not risks:
        return 0
    records = _ticket_records(project, engine, ticket)
    if not records or any(r.status not in FINISHED for r in records):
        return 0
    signs, settled = _signs_of(project, engine, ticket, records, now)
    model, sha = risks[0].model or None, risks[0].prompt_sha or None
    with Session(engine) as s:
        before = s.exec(select(SuggestionRow).where(
            SuggestionRow.role == ROLE, SuggestionRow.ticket == issue)).all()
        snapshot = {r.problem_key: r.outcome for r in before}
        named: set[str] = set()
        for r in risks:
            named.add(r.sign)
            key = f"premortem:{issue}:{r.id}"
            if r.sign in signs:
                outcome, why = "hit", f"{r.sign} happened"
            elif r.sign == "after_merge" and not settled:
                outcome, why = "pending", "the merge's 7 days are not over"
            elif _carried(body_text, r):
                outcome, why = "prevented?", f"{r.sign} did not happen and the ticket carried the prevention"
            else:
                outcome, why = "false_alarm", f"{r.sign} did not happen"
            _put(s, key, issue, r, r.sign, outcome, why, model, sha, now)
        for sign in sorted(signs - named):
            _put(s, f"premortem:{issue}:blind:{sign}", issue, None, sign, "blind_spot", f"{sign} happened, no risk named it",
                 model, sha, now)
        s.flush()
        after = s.exec(select(SuggestionRow).where(SuggestionRow.role == ROLE, SuggestionRow.ticket == issue)).all()
        changed = sum(1 for r in after if snapshot.get(r.problem_key) != r.outcome)
        s.commit()
    return changed


def settle_pending(project: Project, engine: Engine, now: datetime) -> int:
    """Re-score the tickets that have a `pending` row (an `after_merge` risk waiting for the merge's 7 days) or a
    `false_alarm` / `prevented?` row settled in the last 7 days: a merge conflict or a send-back run can come after
    the first run ended and turns such a row into a hit."""
    recent = (now - timedelta(days=AFTER_MERGE_DAYS)).isoformat()
    with Session(engine) as s:
        tickets = sorted({t for t in s.exec(select(SuggestionRow.ticket).where(
            SuggestionRow.role == ROLE,
            (SuggestionRow.outcome == "pending")
            | (col(SuggestionRow.outcome).in_(LATE_UPGRADE) & (col(SuggestionRow.outcome_at) >= recent)))).all()
            if t is not None})
    changed = 0
    for issue in tickets:
        try:
            changed += score_ticket(project, engine, issue, now)
        except Exception as exc:  # noqa: BLE001 - one broken ticket must not stop the others
            log.warning("cannot settle the premortem of #%s: %s", issue, exc)
    return changed


# ---- the scoreboard ---------------------------------------------------------------------------------------------


def _rate(n: int, k: int) -> dict[str, Any]:
    return {"n": n, "k": k, "rate": round(k / n, 2) if n else None, "few": n < FEW}


def _base_rates(project: Project, engine: Engine) -> dict[str, dict[str, Any]]:
    """Per sign: how many of the repo's last 90 finished runs showed it (`n` runs, `k` showed it)."""
    counted = premortem.sign_counts(project, engine)
    if counted is None:
        return {}
    runs, counts = counted
    return {sign: {"n": runs, "k": counts.get(sign, 0), "rate": round(counts.get(sign, 0) / runs, 2)} for sign in PREMORTEM_SIGNS}


def _sign_stats(sign: str, rows: list[SuggestionRow], base: dict[str, Any] | None) -> dict[str, Any]:
    c = Counter(r.outcome for r in rows)
    judged = c["hit"] + c["false_alarm"]
    hit_rate = _rate(judged, c["hit"])
    lift = None
    if base is not None and base["rate"] is not None and not hit_rate["few"] and hit_rate["rate"] is not None:
        lift = round(hit_rate["rate"] - base["rate"], 2)
    return {
        "sign": sign, "predicted": c["hit"] + c["false_alarm"] + c["prevented?"] + c["pending"], "hits": c["hit"],
        "false_alarms": c["false_alarm"], "prevented": c["prevented?"], "pending": c["pending"],
        "blind_spots": c["blind_spot"], "hit_rate": hit_rate, "base_rate": base, "lift": lift,
    }


def _premortem_rows(engine: Engine, since: datetime) -> list[SuggestionRow]:
    with Session(engine) as s:
        return list(s.exec(select(SuggestionRow).where(
            SuggestionRow.role == ROLE, col(SuggestionRow.at) >= since.isoformat())).all())


def scoreboard(project: Project, engine: Engine, days: int, now: datetime) -> dict[str, Any]:
    """Per sign, over the last `days` days: hits, false alarms, blind spots, the hit rate and its lift over the share of
    the repo's last 90 finished runs that showed the sign. A rate on fewer than 5 scored risks carries `few: true` and
    has no lift: show the counts."""
    rows = _premortem_rows(engine, now - timedelta(days=days))
    base = _base_rates(project, engine)
    signs = [s for s in PREMORTEM_SIGNS if any(r.kind == s for r in rows)]
    return {
        "days": days, "tickets": len({r.ticket for r in rows if r.outcome in SCORED}),
        "signs": [_sign_stats(s, [r for r in rows if r.kind == s], base.get(s)) for s in signs],
    }


# ---- back into the prompt ---------------------------------------------------------------------------------------


def track_record_section(project: Project, engine: Engine, now: datetime) -> str:
    """The Premortem's own track record in this repo, for its prompt: signs it calls well (hit rate above the repo's
    usual rate), signs it over-calls, and its most common blind spots. Empty under 10 scored tickets."""
    rows = _premortem_rows(engine, now - timedelta(days=TRACK_RECORD_DAYS))
    tickets = {r.ticket for r in rows if r.outcome in SCORED}
    if len(tickets) < TRACK_RECORD_TICKETS:
        return ""
    base = _base_rates(project, engine)
    stats = [_sign_stats(s, [r for r in rows if r.kind == s], base.get(s)) for s in PREMORTEM_SIGNS]
    good, over = [], []
    for st in stats:
        hr, b = st["hit_rate"], st["base_rate"]
        if hr["few"] or hr["rate"] is None:
            continue
        line = f"`{st['sign']}`: {st['hits']} of {hr['n']} hits" + (f", against {round(b['rate'] * 100)}% of all runs" if b else "")
        if st["false_alarms"] > st["hits"]:
            over.append(line)
        elif st["lift"] is not None and st["lift"] > 0:
            good.append(line)
    blind = Counter(r.kind for r in rows if r.outcome == "blind_spot").most_common(3)
    lines = [f"# Your track record in this repo ({len(tickets)} scored tickets)", ""]
    lines.append("Signs you call well (hit rate above the repo's usual rate): " + ("; ".join(good) if good else "none yet") + ".")
    lines.append("Signs you over-call (named, mostly did not happen): " + ("; ".join(over) if over else "none") + ".")
    if blind:
        lines.append("Your most common blind spots (it happened, you named no risk): "
                     + ", ".join(f"`{k}` x{n}" for k, n in blind) + ".")
    text = "\n".join(lines)
    return text if len(text) <= TRACK_RECORD_LIMIT else text[: TRACK_RECORD_LIMIT - 1].rstrip() + "…"
