"""Owner cards of the Challenger (#1211, docs/challenger.md "Owner patterns"): the rulings gate, the cap and the queue.

An owner card is a `challenges` row with `target="owner"`, so the Inbox, accept and dismiss (which writes the ruling) work on it.

`sweep` is the entry point. With the toggle `mifal-1204-challenger` off it returns at once and writes nothing."""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timedelta
from typing import Sequence

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from .. import brain, challenges, features
from ..db import ChallengeCaseRow, ChallengeEventRow, ChallengeRow, RulingRow
from ..home import load_global_settings
from ..settings import load_settings
from . import challenger_owner
from .challenger_owner import Pattern
from .paths import RuntimePaths

log = logging.getLogger("mifal.challenger_cards")

TOGGLE = "mifal-1204-challenger"

# One sweep at a time: raise_cards and promote read, then write, so parallel sweeps could double a card or pass the cap.
_SWEEP_LOCK = threading.Lock()


def active_rulings(engine: Engine) -> dict[str, RulingRow]:
    """The newest ruling per pattern key that is not revoked. A revoked ruling stops counting."""
    with Session(engine) as s:
        rows = s.exec(
            select(RulingRow).where(col(RulingRow.revoked_at).is_(None))
            .order_by(col(RulingRow.id))
        ).all()
        out = {r.pattern_key: r for r in rows}
        for r in out.values():
            s.expunge(r)
    return out


def gate(patterns: Sequence[Pattern], rulings: dict[str, RulingRow]) -> list[Pattern]:
    """Drop the patterns a ruling covers, unless the cases have doubled since the ruling."""
    out = []
    for p in patterns:
        ruling = rulings.get(p.key)
        if ruling is None or p.count >= 2 * max(ruling.case_count, 1):
            out.append(p)
    return out


QUEUE = "queued"  # run_ref of a queue marker: a case with no card, one per waiting pattern, `at` = when it first waited
WINDOW_DAYS = 30
OPEN = ("new", "testing", "your_call")  # unanswered: `applied` and `closed` are answered and free their slot


def _iso(at: datetime) -> str:
    return at.isoformat()


def _evidence(p: Pattern) -> list[dict[str, str]]:
    kind = "note" if p.rule == "O3" else "run"
    return [{"type": kind, "ref": c["ref"], "fact": (c["fact"] + (f" ({c['url']})" if c.get("url") else ""))} for c in p.cases]


def _set_cases(s: Session, card: ChallengeRow, p: Pattern, now: datetime) -> None:
    """The card's cases are the pattern's cases: a ruling stores their count."""
    for old in s.exec(select(ChallengeCaseRow).where(ChallengeCaseRow.challenge_id == card.id)).all():
        s.delete(old)
    ev = _evidence(p)
    for e in ev:
        s.add(ChallengeCaseRow(kind=p.rule, subject=p.key, target="owner", run_ref=e["ref"],
                               evidence_json=json.dumps([e], ensure_ascii=False), at=_iso(now), challenge_id=card.id))
    card.evidence_json = json.dumps(ev, ensure_ascii=False)


def _case_count(s: Session, card: ChallengeRow) -> int:
    return len(s.exec(select(ChallengeCaseRow.id).where(ChallengeCaseRow.challenge_id == card.id)).all())


def _owner_cards(s: Session, key: str):
    return select(ChallengeRow).where(ChallengeRow.target == "owner", ChallengeRow.pattern_key == key)


def _answered_already(s: Session, p: Pattern, now: datetime) -> bool:
    """True when the owner answered a card of this pattern inside the window (accepted, applied, or closed without a
    ruling) and its cases have not grown since. A dismissal is not looked at here: the rulings gate decides that, so a
    revoked ruling still lets the pattern through."""
    since = _iso(now - timedelta(days=WINDOW_DAYS))
    rows = s.exec(_owner_cards(s, p.key).where(ChallengeRow.created_at >= since).order_by(col(ChallengeRow.id).desc())).all()
    for row in rows:
        if row.state == "closed" and row.outcome == "dismissed":
            continue
        return p.count <= _case_count(s, row)
    return False


def raise_cards(engine: Engine, patterns: Sequence[Pattern], now: datetime) -> None:
    """A pattern with an open card refreshes it. A pattern the owner already answered, with no new cases, is skipped.
    Any other joins the queue (a marker, no card yet). Markers of patterns no longer raised are dropped."""
    keys = {p.key for p in patterns}
    with Session(engine) as s:
        for marker in s.exec(select(ChallengeCaseRow).where(ChallengeCaseRow.run_ref == QUEUE, ChallengeCaseRow.target == "owner")).all():
            if marker.subject not in keys:
                s.delete(marker)
        for p in patterns:
            card = s.exec(_owner_cards(s, p.key).where(col(ChallengeRow.state).in_(OPEN))).first()
            if card is not None:
                card.title, card.claim, card.updated_at = p.title, p.text, _iso(now)
                _set_cases(s, card, p, now)
                s.add(card)
            elif not _answered_already(s, p, now):
                queued = s.exec(select(ChallengeCaseRow).where(
                    ChallengeCaseRow.run_ref == QUEUE, ChallengeCaseRow.target == "owner", ChallengeCaseRow.subject == p.key,
                )).first()
                if queued is None:
                    s.add(ChallengeCaseRow(kind=p.rule, subject=p.key, target="owner", run_ref=QUEUE, at=_iso(now)))
        s.commit()


def promote(engine: Engine, patterns: Sequence[Pattern], cap: int, now: datetime) -> int:
    """Open the oldest queued patterns as owner cards (Inbox items) until `cap` owner cards are open. Returns how many."""
    by_key = {p.key: p for p in patterns}
    with Session(engine) as s:
        open_n = len(s.exec(select(ChallengeRow.id).where(ChallengeRow.target == "owner", col(ChallengeRow.state).in_(OPEN))).all())
        queue = s.exec(select(ChallengeCaseRow).where(ChallengeCaseRow.run_ref == QUEUE, ChallengeCaseRow.target == "owner")
                       .order_by(col(ChallengeCaseRow.at), col(ChallengeCaseRow.id))).all()
        opened = 0
        for marker in queue:
            p = by_key.get(marker.subject)
            if p is None:
                continue
            if open_n + opened >= cap:
                break
            card = ChallengeRow(
                target="owner", kind=p.rule, subject=p.key, pattern_key=p.key, title=p.title, claim=p.text,
                state="new", created_at=_iso(now), updated_at=_iso(now), source="owner",
            )
            s.add(card)
            s.flush()
            _set_cases(s, card, p, now)
            s.add(ChallengeEventRow(challenge_id=card.id or 0, at=_iso(now), kind="opened", to_state="new", who="rule",
                                    why=p.text, data_json=json.dumps({"cases": p.count})))
            s.delete(marker)
            opened += 1
            _ask_owner(s, card, now, "an owner pattern waits for your answer")
        s.commit()
    return opened


def _ask_owner(s: Session, card: ChallengeRow, now: datetime, why: str) -> None:
    """#1281: an owner card has no proposal, so it goes to `your_call` at once: the owner answers it with "Agree" (records the
    answer, changes nothing else) or "Dismiss" (a ruling). The cap of `owner_cards_open_max` counts it as it did in `new`."""
    challenges._move(s, card, "your_call", now, "rule", why, None)  # noqa: SLF001 - the one writer of `state`


def ask_waiting(engine: Engine, now: datetime) -> int:
    """Move the owner cards that still wait in `new` (made before #1281) to `your_call`. Idempotent. Returns how many moved."""
    with Session(engine) as s:
        rows = s.exec(select(ChallengeRow).where(
            ChallengeRow.target == "owner", ChallengeRow.state == "new", ChallengeRow.proposal_kind == "none",
        ).order_by(col(ChallengeRow.id))).all()
        for card in rows:
            _ask_owner(s, card, now, "an owner pattern waits for your answer")
        s.commit()
    return len(rows)


def sweep(paths: RuntimePaths, engine: Engine, home, now: datetime) -> list[Pattern]:
    """Find the owner patterns, drop the ruled ones, queue the cards and open up to the cap. Off: `[]`, nothing written."""
    if not features.is_on(TOGGLE, home):
        return []
    cap = load_global_settings(home).challenger.owner_cards_open_max
    vault = brain.brain_dir(load_settings(paths.project).brain_dir)
    with _SWEEP_LOCK:
        found = challenger_owner.collect(paths, engine, now, vault)
        raised = gate(found, active_rulings(engine))
        raise_cards(engine, raised, now)
        promote(engine, raised, cap, now)
        ask_waiting(engine, now)
    return raised
