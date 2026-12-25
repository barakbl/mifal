"""The Challenger's rules about runs and the agent setup (#1209, docs/challenger.md "Run and setup rules"): code only, no
model. They read the stored scorecards, `run.json`, the `findings` and `suggestions` tables, and open cases through
`challenges.open_challenge`.

Two entry points, both taking `now` (a fake clock in tests):

- `after_scorecard`: one finished run's card -> R1, R3, R4, R5, R6, R10, R12.
- `weekly`: the last `WINDOW_DAYS` days, at most once per ISO week -> R7, R11, S1, S2, S8, S9.

Every threshold is a constant below and is listed in docs/challenger.md. Everything is behind the toggle
`mifal-1204-challenger`: Off, nothing is read and nothing is written. This module imports no agent code."""

from __future__ import annotations

import json
import logging
import re
import statistics
import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from .. import challenges
from ..challenges import ChallengeDraft, ChallengerOff
from ..db import FindingRow, SettingRow, SuggestionRow
from ..schemas import RunRecord
from . import challenger_proposals as proposals, challenger_tickets as tickets, scorecard
from .finding_outcomes import ACCEPTED_OUTCOMES
from .paths import RuntimePaths

log = logging.getLogger("mifal.challenger_runs")

# ---- thresholds: all of them, in one place (docs/challenger.md lists the same numbers) ----------------------------
WINDOW_DAYS = 30
R1_REWORK_SHARE = 0.40  # R1: rework cost / run cost at or above this ...
R1_COST_MULT = 2.0  # ... or the run costs this many times the median passed run
R1_MIN_PASSED = 5  # the median needs at least this many passed runs in the window
R10_MIN_RUNS = 3  # R10: the run is the ticket's 3rd or later
LIMIT_MIN_HITS = 3  # R7, S8: the same limit hit in this many runs of the window
R11_MIN_RUNS = 20  # R11: a check that ran this often and never failed
R11_MIN_NOISE_FAILS = 3  # R11: or failed this often for a flake or the environment
S1_MIN_RUNS = 20  # S1: a reviewer in this many runs and never blocking
S2_MIN_SERIOUS = 10  # S2: a reviewer with this many serious findings ...
S2_NOT_CONFIRMED_SHARE = 0.25  # ... of which this share (or more) ended not confirmed
S9_MIN_ACTIONS = 10  # S9: a suggestion kind with this many scored actions ...
S9_FAILED_SHARE = 0.5  # ... of which this share (or more) failed
CARDS_CAP = 500  # runs read per weekly pass

WEEK_KEY = "challenger_runs_last_week"
SERIOUS = ("blocking", "should_fix")

#: the "ugly" line of each rule: how the challenge itself may be wrong
UGLY = {
    "R1": "A costly run can be a hard ticket: the extra rounds may have been worth it.",
    "R3": "The reviewer may have been right and the Coder argued its way out.",
    "R4": "The fix may have been complete, and the reviewer only repeated itself.",
    "R5": "Open at delivery may be a finding the owner chose to leave.",
    "R6": "The first cause is read from the step records; the real cause may sit before it.",
    "R7": "The tickets may be too big, not the limit too low.",
    "R10": "Some tickets are rightly sent back, and a rerun by the owner is not a fault.",
    "R11": "A check that never fails may be the one that keeps the others honest.",
    "R12": "A cancelled run may be a ticket that was closed or replaced, which is no fault.",
    "S1": "A reviewer that never blocks may be the last guard for a rare, costly mistake.",
    "S2": "Not confirmed may also mean the Coder argued its way out.",
    "S8": "A limit hit often may be doing its job: stopping runs that were lost anyway.",
    "S9": "A failed action may be an outcome window that closed before the fix showed.",
}


def _week(now: datetime) -> str:
    iso = now.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def _usd(x: float) -> str:
    return f"${x:,.2f}"


def _ev(ticket: str, seq: int, fact: str) -> dict[str, str]:
    return {"type": "run", "ref": f"{ticket}/{seq}", "fact": fact}


def _norm(message: str) -> str:
    """A failure text without the numbers and ids that change between runs, to tell whether it happened before."""
    return re.sub(r"[0-9a-f]{7,40}|\d+", "#", (message or "").lower()).strip()[:300]


# ---- opening --------------------------------------------------------------------------------------------------------


def _open(
    engine: Engine, paths: RuntimePaths, draft: ChallengeDraft, now: datetime, home: Any,
) -> challenges.OpenResult | None:
    """Open one case, once per (kind, subject, run): a rebuilt card or a repeated pass adds no second case."""
    return challenges.open_once(engine, paths, draft, now, who="rule", home=home)


def _draft(
    rule: str, target: str, subject: str, title: str, claim: str, evidence: list[dict[str, str]], run_ref: str,
    cost: float, cost_unit: str, proposal: str = "none", amount: float | None = None, text: str = "",
    trade: str = "",
) -> ChallengeDraft:
    return ChallengeDraft(
        target=target, kind=rule, subject=subject, title=title, claim=claim, evidence=evidence, run_ref=run_ref,
        cost_usd=round(cost, 6), proposal_kind=proposal, ugly=UGLY[rule], cost_amount=round(cost if amount is None else amount, 2),
        cost_unit=cost_unit,
        proposal_text=text, trade=trade,
    )


# ---- window data ---------------------------------------------------------------------------------------------------


def _window_cards(engine: Engine, now: datetime) -> list[dict[str, Any]]:
    """The stored scorecards of the runs that finished in the window, newest first (at most `CARDS_CAP`)."""
    out: list[dict[str, Any]] = []
    for r in scorecard.finished_runs(engine, now - timedelta(days=WINDOW_DAYS), now)[:CARDS_CAP]:
        row = scorecard.stored(engine, r.ticket, r.seq)
        if row is None:
            continue
        try:
            out.append(json.loads(row.data_json))
        except ValueError:
            log.debug("broken scorecard of %s/%s", r.ticket, r.seq)
    return out


def _cost(card: dict[str, Any]) -> float:
    return float((card.get("rework") or {}).get("run_cost_usd") or 0.0)


def _median_passed(cards: list[dict[str, Any]]) -> float | None:
    costs = [_cost(c) for c in cards if (c.get("result") or {}).get("status") == "succeeded"]
    return statistics.median(costs) if len(costs) >= R1_MIN_PASSED else None


def _findings(engine: Engine, ticket: str, seq: int) -> list[FindingRow]:
    with Session(engine) as s:
        rows = s.exec(select(FindingRow).where(FindingRow.run_ticket == ticket, FindingRow.run_seq == seq)).all()
        for r in rows:
            s.expunge(r)
    return list(rows)


# ---- per-run rules --------------------------------------------------------------------------------------------------


def _r1(card: dict[str, Any], median: float | None) -> list[ChallengeDraft]:
    t, n = card["ticket"], card["seq"]
    if (card.get("result") or {}).get("status") != "succeeded":
        return []
    rework = card.get("rework") or {}
    share, cost = float(rework.get("share") or 0.0), _cost(card)
    reasons = []
    # a rerun's whole cost counts as rework in the card (scorecard.build); R10 covers reruns, so only review rounds count here
    if share >= R1_REWORK_SHARE and not int(rework.get("ticket_prior_runs") or 0):
        reasons.append(f"{share:.0%} of the cost was doing work again")
    if median is not None and median > 0 and cost >= R1_COST_MULT * median:
        reasons.append(f"it cost {_usd(cost)}, {cost / median:.1f}x the median passed run ({_usd(median)})")
    if not reasons:
        return []
    return [_draft(
        "R1", "run", str(card.get("rework_origin") or "none"), "Did these runs really pass?",
        f"Run {t}/{n} passed but was wasteful: {'; '.join(reasons)}.", [_ev(t, n, "; ".join(reasons))], f"{t}/{n}",
        cost, "USD in this run",
    )]


def _false_alarm_rounds(rows: list[FindingRow]) -> dict[str, list[FindingRow]]:
    rounds: dict[tuple[str, int], list[FindingRow]] = {}
    for f in rows:
        if f.severity in SERIOUS:
            rounds.setdefault((f.node_id, f.round), []).append(f)
    return {
        (rs[0].reviewer or rs[0].node_id): rs for rs in rounds.values() if all(f.outcome == "not_confirmed" for f in rs)
    }


def _entry(kind: str, reviewer: str, card: dict[str, Any], rows: list[FindingRow]) -> tickets.Entry:
    """The one run of a card's draft: its findings of this rule, or the count of the scorecard when there are no rows."""
    mine = tickets.selected(kind, reviewer, rows)
    count = 0 if kind == "R3" else _by_outcome(card, "raised_again" if kind == "R4" else "open_at_delivery").get(reviewer, 0)
    return tickets.Entry(f"{card['ticket']}/{card['seq']}", mine, 0 if mine else count)


def _r3(card: dict[str, Any], rows: list[FindingRow]) -> list[ChallengeDraft]:
    t, n = card["ticket"], card["seq"]
    out = []
    for reviewer, fs in sorted(_false_alarm_rounds(rows).items()):
        if fs[0].id is None:
            continue
        claim, text = tickets.build("R3", reviewer, [_entry("R3", reviewer, card, rows)])
        out.append(_draft(
            "R3", "run", reviewer, "Was this review round a false alarm?", claim,
            [{"type": "finding", "ref": str(fs[0].id), "fact": f"{len(fs)} serious finding(s), none confirmed"}],
            f"{t}/{n}", _cost(card), "USD in this run", "ticket_draft", text=text,
        ))
    return out


def _by_outcome(card: dict[str, Any], outcome: str) -> dict[str, int]:
    found = (card.get("review") or {}).get("serious_findings") or {}
    return {r: int(v.get(outcome) or 0) for r, v in sorted(found.items()) if int(v.get(outcome) or 0) > 0}


def _r4(card: dict[str, Any], rows: list[FindingRow]) -> list[ChallengeDraft]:
    t, n = card["ticket"], card["seq"]
    out = []
    for reviewer in _by_outcome(card, "raised_again"):
        entry = _entry("R4", reviewer, card, rows)
        claim, text = tickets.build("R4", reviewer, [entry])
        out.append(_draft(
            "R4", "run", reviewer, "Why was this finding raised again?", claim,
            [_ev(t, n, f"{entry.n} serious finding(s) of {reviewer} raised again")], f"{t}/{n}", _cost(card),
            "USD in this run", "ticket_draft", text=text,
        ))
    return out


def _r5(card: dict[str, Any], rows: list[FindingRow]) -> list[ChallengeDraft]:
    t, n = card["ticket"], card["seq"]
    if (card.get("result") or {}).get("status") != "succeeded":
        return []
    out = []
    for reviewer in _by_outcome(card, "open_at_delivery"):
        entry = _entry("R5", reviewer, card, rows)
        claim, text = tickets.build("R5", reviewer, [entry])
        out.append(_draft(
            "R5", "run", reviewer, "Why was this PR delivered with serious findings open?", claim,
            [_ev(t, n, f"{entry.n} serious finding(s) of {reviewer} open at delivery")], f"{t}/{n}", _cost(card),
            "USD in this run", "ticket_draft", text=text,
        ))
    return out


def _r6(
    card: dict[str, Any], record: RunRecord | None, earlier: Callable[[str, str], bool],
) -> list[ChallengeDraft]:
    t, n = card["ticket"], card["seq"]
    result = card.get("result") or {}
    if result.get("status") != "failed":
        return []
    reason = str(result.get("error_reason") or "unknown")
    first = next((s for s in (record.steps if record else []) if s.status == "failed"), None)
    cause = "unknown"
    if first is not None:
        cause = f"step {first.id}" + (f" ({first.error.reason})" if first.error else "")
    message = record.error.message if record and record.error else ""
    before = bool(message) and earlier(reason, _norm(message))
    fact = f"failed with {reason}; first cause: {cause}; the same failure text before: {'yes' if before else 'no'}"
    extra: dict[str, Any] = {}
    if first is not None:  # a first cause in the step records is something to fix; without one there is nothing to name
        p = proposals.ticket(
            f"Fix why run {t}/{n} failed at {first.id}", f"Run {t}/{n} {fact}." + (f" Failure text: {message[:200]}" if message else ""),
            [f"{t}/{n}"], "the same ticket's run no longer fails with this reason.",
        )
        extra = {"proposal": p["proposal_kind"], "text": p["proposal_text"]}
    return [_draft(
        "R6", "run", reason, "Why did this run fail, and has it failed this way before?",
        f"Run {t}/{n} {fact}.", [_ev(t, n, fact)], f"{t}/{n}", _cost(card), "USD in this run", **extra,
    )]


def _r10(card: dict[str, Any]) -> list[ChallengeDraft]:
    t, n = card["ticket"], card["seq"]
    if n < R10_MIN_RUNS or not str(t).isdigit():  # explore runs share one ticket id that is not a ticket
        return []
    return [_draft(
        "R10", "run", "multi_run", "Why did this ticket need three runs or more?",
        f"Ticket {t} is on its run {n}.", [_ev(t, n, f"run {n} of ticket {t}")], f"{t}/{n}", _cost(card),
        "USD in this run",
    )]


def _r12(card: dict[str, Any], record: RunRecord | None) -> list[ChallengeDraft]:
    t, n = card["ticket"], card["seq"]
    if (card.get("result") or {}).get("status") != "cancelled":
        return []
    by = record.cancelled_by if record else None
    who = f"{by.kind}:{by.actor}" if by is not None else "unknown"
    return [_draft(
        "R12", "run", who, "Why was this run cancelled?", f"Run {t}/{n} was cancelled by {who}.",
        [_ev(t, n, f"cancelled by {who}")], f"{t}/{n}", _cost(card), "USD in this run",
    )]


def _run_drafts(paths: RuntimePaths, engine: Engine, card: dict[str, Any], now: datetime) -> list[ChallengeDraft]:
    """What the per-run rules say about one finished run's card, as of `now`. Pure: it opens and writes nothing."""
    t, n = str(card["ticket"]), int(card["seq"])
    record = scorecard._load(paths, t, n)
    window = _window_cards(engine, now)

    def earlier(error_reason: str, text: str) -> bool:
        for c in window:
            if (c["ticket"], c["seq"]) == (t, n) or (c.get("result") or {}).get("error_reason") != error_reason:
                continue
            old = scorecard._load(paths, str(c["ticket"]), int(c["seq"]))
            if old is not None and old.finished_at and record is not None and old.finished_at < (record.finished_at or ""):
                if old.error is not None and _norm(old.error.message) == text:
                    return True
        return False

    rows = _findings(engine, t, n)
    drafts: list[ChallengeDraft] = []
    drafts += _r1(card, _median_passed(window))
    drafts += _r3(card, rows)
    drafts += _r4(card, rows) + _r5(card, rows) + _r6(card, record, earlier) + _r10(card) + _r12(card, record)
    return drafts


def after_scorecard(
    paths: RuntimePaths, engine: Engine, card: dict[str, Any], now: datetime, home: Any = None,
) -> int:
    """The per-run rules for one finished run's card. Returns the cases opened (0 with the toggle Off)."""
    if not challenges.enabled(home):
        return 0
    return _open_all(engine, paths, _run_drafts(paths, engine, card, now), now, home)


def _refresh(engine: Engine, challenge_id: int) -> None:
    """The ticket text of a card that got a case: written again from all its cases (never fails the pass)."""
    try:
        tickets.refresh(engine, challenge_id)
    except Exception as exc:  # noqa: BLE001 - the card is made; its text is the draft's
        log.warning("challenger: ticket text of card %s could not be refreshed: %s", challenge_id, exc)


def _open_all(engine: Engine, paths: RuntimePaths, drafts: list[ChallengeDraft], now: datetime, home: Any) -> int:
    opened = 0
    try:  # a pass that opens nothing still gives back the place of a card whose note is queued (#1279)
        challenges.step_back_queued(engine, now)
    except Exception as exc:  # noqa: BLE001 - the drafts below do not depend on it
        log.warning("challenger: waiting cards could not step back: %s", exc)
    for d in drafts:
        try:
            res = _open(engine, paths, d, now, home)
            if res is not None:
                opened += 1
                if res.challenge_id is not None:
                    _refresh(engine, res.challenge_id)
        except ChallengerOff:
            return opened
    return opened


# ---- weekly rules ---------------------------------------------------------------------------------------------------


def _limit_hits(cards: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    hits: dict[str, list[dict[str, Any]]] = {}
    for c in cards:
        reason = str((c.get("result") or {}).get("error_reason") or "")
        if reason.startswith("limit:"):
            hits.setdefault(reason, []).append(c)
    return hits


def _limit_drafts(cards: list[dict[str, Any]], week: str) -> list[ChallengeDraft]:
    out: list[ChallengeDraft] = []
    for name, runs in sorted(_limit_hits(cards).items()):
        if len(runs) < LIMIT_MIN_HITS:
            continue
        cost = sum(_cost(c) for c in runs)
        fact = f"{name} ended {len(runs)} runs in {WINDOW_DAYS} days, {_usd(cost)} spent"
        ev = [_ev(c["ticket"], c["seq"], fact) for c in runs[:3]]
        for rule, target, title in (
            ("R7", "run", "Is this limit too low, or the tickets too big?"),
            ("S8", "setup", "Is this limit or cap hit often?"),
        ):
            out.append(_draft(
                rule, target, name, title, f"{fact}.", ev, f"week:{week}", cost, f"USD in {WINDOW_DAYS} days",
                "setting_change" if rule == "S8" else "none",
                text=(
                    f"{name} ended {len(runs)} runs in {WINDOW_DAYS} days. Raise this limit or cap, or split the tickets "
                    f"that reach it." if rule == "S8" else ""
                ),
                trade=(
                    f"A higher limit lets a run spend more (the {len(runs)} runs cost {_usd(cost)}); a lower one stops more runs."
                    if rule == "S8" else ""
                ),
            ))
    return out


def _check_stats(paths: RuntimePaths, cards: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    stats: dict[str, dict[str, Any]] = {}
    for c in cards:
        record = scorecard._load(paths, str(c["ticket"]), int(c["seq"]))
        if record is None:
            continue
        for s in record.steps:
            if s.node_type != "check" or s.status in ("skipped", "cancelled"):
                continue
            slot = stats.setdefault(s.check_path or s.node_id, {"runs": 0, "fails": 0, "noise": 0, "ref": c})
            slot["runs"] += 1
            if s.status == "failed":
                slot["fails"] += 1
                if s.failure_category == "environment" or s.flaky_known or s.node_id in record.flake_reruns:
                    slot["noise"] += 1
                    slot["ref"] = c
    return stats


def _r11(paths: RuntimePaths, cards: list[dict[str, Any]], week: str) -> list[ChallengeDraft]:
    out: list[ChallengeDraft] = []
    for target, st in sorted(_check_stats(paths, cards).items()):
        if st["runs"] >= R11_MIN_RUNS and st["fails"] == 0:
            fact = f"{target} ran {st['runs']} times in {WINDOW_DAYS} days and never failed"
        elif st["noise"] >= R11_MIN_NOISE_FAILS:
            fact = f"{target} failed {st['noise']} times in {WINDOW_DAYS} days for a flake or the environment"
        else:
            continue
        ref = st["ref"]
        out.append(_draft(
            "R11", "run", target, "Does this check ever fail, and when it does, is it noise?", f"{fact}.",
            [_ev(ref["ticket"], ref["seq"], fact)], f"week:{week}", 0.0, f"runs in {WINDOW_DAYS} days",
            amount=st["runs"],
        ))
    return out


def _reviewer_steps(paths: RuntimePaths, cards: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Per reviewer name over the window: runs it was in, request_changes verdicts, step cost, one run to cite."""
    out: dict[str, dict[str, Any]] = {}
    for c in cards:
        record = scorecard._load(paths, str(c["ticket"]), int(c["seq"]))
        if record is None:
            continue
        seen: set[str] = set()
        for s in record.steps:
            if s.role != "reviewer" or s.status == "skipped":
                continue
            slot = out.setdefault(s.node_name, {"runs": 0, "changes": 0, "cost": 0.0, "ref": c})
            slot["cost"] += s.cost_usd or 0.0
            slot["changes"] += s.verdict == "request_changes"
            if s.node_name not in seen:
                seen.add(s.node_name)
                slot["runs"] += 1
    return out


def _window_findings(engine: Engine, cards: list[dict[str, Any]]) -> list[FindingRow]:
    keys = {(str(c["ticket"]), int(c["seq"])) for c in cards}
    if not keys:
        return []
    with Session(engine) as s:
        rows = s.exec(select(FindingRow).where(col(FindingRow.run_ticket).in_({t for t, _ in keys}))).all()
        found = [r for r in rows if (r.run_ticket, r.run_seq) in keys]
        for r in found:
            s.expunge(r)
    return found


def _s1_s2(
    engine: Engine, paths: RuntimePaths, cards: list[dict[str, Any]], week: str,
) -> list[ChallengeDraft]:
    reviewers = _reviewer_steps(paths, cards)
    rows = _window_findings(engine, cards)
    by_name: dict[str, list[FindingRow]] = {}
    for f in rows:
        by_name.setdefault(f.reviewer, []).append(f)
    out: list[ChallengeDraft] = []
    for name, st in sorted(reviewers.items()):
        mine = by_name.get(name, [])
        blocking = sum(1 for f in mine if f.severity == "blocking")
        ref = st["ref"]
        if st["runs"] >= S1_MIN_RUNS and blocking == 0 and st["changes"] == 0:
            fact = f"{name} was in {st['runs']} runs in {WINDOW_DAYS} days and never blocked"
            out.append(_draft(
                "S1", "setup", name, "Why is this reviewer in every run?", f"{fact}.",
                [_ev(ref["ticket"], ref["seq"], fact)], f"week:{week}", st["cost"], f"USD in {WINDOW_DAYS} days",
                "setting_change",
                text=(
                    f"{name} ran in {st['runs']} runs in {WINDOW_DAYS} days and never blocked. Run it only for the files it "
                    f"is about (set `paths` on its node), or take it out of the workflow."
                ),
                trade=(
                    f"It costs {_usd(st['cost'])} in {WINDOW_DAYS} days. With `paths` or out of the workflow it may miss a "
                    f"blocking finding in files it no longer sees."
                ),
            ))
        serious = [f for f in mine if f.severity in SERIOUS]
        if len(serious) < S2_MIN_SERIOUS:
            continue
        others: dict[tuple[str, int], set[str | None]] = {}
        for f in rows:
            if f.severity in SERIOUS and f.reviewer != name:
                others.setdefault((f.run_ticket, f.run_seq), set()).add(f.file)
        only = sum(1 for f in serious if f.file is None or f.file not in others.get((f.run_ticket, f.run_seq), set()))
        unconfirmed = sum(1 for f in serious if f.outcome == "not_confirmed")
        kept = sum(1 for f in serious if f.outcome in ACCEPTED_OUTCOMES)
        share = unconfirmed / len(serious)
        if share < S2_NOT_CONFIRMED_SHARE:
            continue
        per_kept = f"{_usd(st['cost'] / kept)} per kept finding" if kept else "no finding kept"
        fact = (
            f"{name} raised {len(serious)} serious findings in {WINDOW_DAYS} days: {only} no other reviewer raised, "
            f"{share:.0%} not confirmed, {per_kept}"
        )
        out.append(_draft(
            "S2", "setup", name, "What does this reviewer catch that no other does, and how often is it wrong?",
            f"{fact}.", [_ev(ref["ticket"], ref["seq"], fact)], f"week:{week}", st["cost"],
            f"USD in {WINDOW_DAYS} days", "setting_change",
            text=(
                f"{name} raised {len(serious)} serious findings in {WINDOW_DAYS} days and {share:.0%} were not confirmed. "
                f"Tighten its prompt, run it only for the files it is about (set `paths` on its node), or take it out of the workflow."
            ),
            trade=(
                f"It costs {_usd(st['cost'])} in {WINDOW_DAYS} days ({per_kept}). Narrowing it may miss the {only} "
                f"findings no other reviewer raised."
            ),
        ))
    return out


def _s9(engine: Engine, now: datetime, week: str, ref: dict[str, Any] | None) -> list[ChallengeDraft]:
    since, until = (now - timedelta(days=WINDOW_DAYS)).isoformat(), now.isoformat()
    with Session(engine) as s:
        rows = s.exec(select(SuggestionRow).where(
            SuggestionRow.role == "manager", col(SuggestionRow.outcome).in_(("worked", "failed")),
        )).all()
    kinds: dict[str, list[int]] = {}
    for r in rows:
        if since <= r.at <= until:
            kinds.setdefault(r.kind, [0, 0])[r.outcome == "failed"] += 1
    out: list[ChallengeDraft] = []
    for kind, (worked, failed) in sorted(kinds.items()):
        total = worked + failed
        if ref is None or total < S9_MIN_ACTIONS or failed / total < S9_FAILED_SHARE:
            continue
        fact = f"the manager's {kind} action worked {worked} times and failed {failed} times in {WINDOW_DAYS} days"
        out.append(_draft(
            "S9", "setup", kind, "Do the manager's actions help?", f"{fact}.", [_ev(ref["ticket"], ref["seq"], fact)],
            f"week:{week}", 0.0, f"actions in {WINDOW_DAYS} days", "setting_change",
            amount=total,
            text=(
                f"The manager's {kind} action failed {failed} of {total} times in {WINDOW_DAYS} days. Turn that action "
                f"down to ask first, or off, in the manager's settings."
            ),
            trade=f"The manager asks more or does less on its own: the {kind} problems it fixed alone wait for a person.",
        ))
    return out


_WEEKLY_LOCK = threading.Lock()  # one weekly pass at a time: the case dedupe is a check, then an insert


def weekly(paths: RuntimePaths, engine: Engine, now: datetime, home: Any = None) -> int:
    """The window rules, at most once per ISO week (the key is written after the pass: a crash repeats it, and the case
    dedupe makes that harmless). Returns the cases opened; 0 when the toggle is Off or the week was done."""
    if not challenges.enabled(home):
        return 0
    with _WEEKLY_LOCK:
        return _weekly_locked(paths, engine, now, home)


def _window_drafts(paths: RuntimePaths, engine: Engine, now: datetime, week: str) -> list[ChallengeDraft]:
    """What the window rules say as of `now` (R7, R11, S1, S2, S8, S9). Pure: it opens and writes nothing."""
    cards = _window_cards(engine, now)
    drafts: list[ChallengeDraft] = _limit_drafts(cards, week)
    drafts += _r11(paths, cards, week) + _s1_s2(engine, paths, cards, week) + _s9(engine, now, week, cards[0] if cards else None)
    return drafts


def _weekly_locked(paths: RuntimePaths, engine: Engine, now: datetime, home: Any) -> int:
    week = _week(now)
    with Session(engine) as s:
        row = s.get(SettingRow, WEEK_KEY)
        if row is not None and json.loads(row.value_json) == week:
            return 0
    opened = _open_all(engine, paths, _window_drafts(paths, engine, now, week), now, home)
    with Session(engine) as s:
        s.merge(SettingRow(key=WEEK_KEY, value_json=json.dumps(week)))
        s.commit()
    return opened
