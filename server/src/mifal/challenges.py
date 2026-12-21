"""The Challenger's store (#1208, docs/challenger.md): opening a challenge with its evidence checked by code, the card
rule, the state machine, accept and dismiss, and the owner's rulings.

No FastAPI and no clock of its own: every writer takes `now`. Everything is behind the toggle `mifal-1204-challenger`:
`open_challenge` raises `ChallengerOff` and writes nothing while it is off."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from . import challenge_ledger, features
from .db import (
    ChallengeCaseRow, ChallengeCounterRow, ChallengeEffectRow, ChallengeEventRow, ChallengeRow, FindingRow, RulingRow,
)
from .runtime.paths import RuntimePaths

log = logging.getLogger("mifal.challenges")

TOGGLE = "mifal-1204-challenger"
CARD_CASES = 3  # cases of one (kind, subject) ...
CARD_DAYS = 30  # ... within this many days make a card
CARD_COST_USD = 10.0  # or one case of this cost
DROPPED = "dropped_missing_evidence"

TARGETS = ("brain", "run", "setup", "owner")
STATES = ("new", "testing", "your_call", "applied", "closed")
OUTCOMES = ("worked", "did_not_work", "dismissed", "not_proven")
EVIDENCE_TYPES = ("run", "step", "finding", "note")
PROPOSALS = ("ticket_draft", "setting_change", "own_action", "none")

#: the only moves a challenge may make (docs/challenger.md, "States"); nothing leaves `closed`
ALLOWED: dict[str, frozenset[str]] = {
    "new": frozenset({"testing", "your_call", "closed"}),
    "testing": frozenset({"your_call", "closed"}),
    "your_call": frozenset({"applied", "closed"}),
    "applied": frozenset({"closed"}),
    "closed": frozenset(),
}
#: the outcomes a challenge may close with, from each state
CLOSE_OUTCOMES: dict[str, frozenset[str]] = {
    "new": frozenset({"dismissed", "not_proven"}),
    "testing": frozenset({"dismissed", "not_proven"}),
    "your_call": frozenset({"dismissed", "not_proven"}),
    "applied": frozenset({"worked", "did_not_work"}),
}


class ChallengerOff(Exception):
    """The toggle `mifal-1204-challenger` is off."""


class ChallengeError(Exception):
    """A refusal: `status` is the HTTP status, `message` is the `error: ... next: ...` line."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def refusal(status: int, what: str, next_: str) -> ChallengeError:
    return ChallengeError(status, f"error: {what.rstrip('.')}. next: {next_}")


def enabled(home: Any = None) -> bool:
    return features.is_on(TOGGLE, home)


def _iso(at: datetime) -> str:
    return at.isoformat()


@dataclass
class ChallengeDraft:
    """What a rule or the agent hands to `open_challenge`."""

    target: str
    kind: str
    subject: str
    title: str
    claim: str = ""
    evidence: list[dict[str, str]] = field(default_factory=list)  # {type, ref, fact}
    run_ref: str = ""  # the run the case came from ("ticket/seq"), for the scorecard
    cost_usd: float | None = None  # what this case cost: $10 or more makes a card at once
    evidence_level: int = 1
    proposal_kind: str = "none"
    proposal_text: str = ""
    trade: str = ""
    ugly: str = ""
    cost_amount: float | None = None
    cost_unit: str = ""
    pattern_key: str = ""


@dataclass
class OpenResult:
    """`outcome`: `dropped` (a reference does not exist), `joined` (a case added to the open card), `card` (a new card)
    or `note` (a case that did not reach the card rule: a note on the run's scorecard)."""

    outcome: str
    reason: str = ""
    challenge_id: int | None = None
    case_id: int | None = None


# ---- the evidence gate ---------------------------------------------------------------------------


def check_evidence(
    engine: Engine, paths: RuntimePaths, evidence: list[dict[str, str]], note_exists: Callable[[str], bool],
) -> str | None:
    """None when every reference exists, else why the challenge cannot stand. Code decides, not the agent."""
    if not evidence:
        return "it has no evidence"
    for i, item in enumerate(evidence, 1):
        kind = str(item.get("type", ""))
        ref = str(item.get("ref", "")).strip()
        if kind not in EVIDENCE_TYPES:
            return f"evidence {i} has the unknown type {kind!r}"
        if not ref:
            return f"evidence {i} ({kind}) has no reference"
        if kind == "run":
            ticket, seq = _split_run(ref)
            if seq is None or not paths.run_dir(ticket, seq).is_dir():
                return f"the run {ref} does not exist"
        elif kind == "step":
            ticket, seq, step = _split_step(ref)
            if seq is None or not paths.step_dir(ticket, seq, step).is_dir():
                return f"the step {ref} does not exist"
        elif kind == "finding":
            if not ref.isdigit():
                return f"the finding {ref} does not exist"
            with Session(engine) as s:
                if s.get(FindingRow, int(ref)) is None:
                    return f"the finding {ref} does not exist"
        elif kind == "note" and not note_exists(ref):
            return f"the note {ref} does not exist"
    return None


def _split_run(ref: str) -> tuple[str, int | None]:
    ticket, _, seq = ref.partition("/")
    return ticket, int(seq) if seq.isdigit() else None


def _split_step(ref: str) -> tuple[str, int | None, str]:
    """`ticket/seq/step` -> (ticket, seq, step)."""
    ticket, _, rest = ref.partition("/")
    seq, _, step = rest.partition("/")
    return ticket, int(seq) if seq.isdigit() and step else None, step


def _merge_evidence(old: list[dict[str, str]], new: list[dict[str, str]]) -> list[dict[str, str]]:
    seen = {(e.get("type"), e.get("ref")) for e in old}
    out = list(old)
    for e in new:
        key = (e.get("type"), e.get("ref"))
        if key not in seen:
            seen.add(key)
            out.append(e)
    return out


# ---- opening -------------------------------------------------------------------------------------


def _count_dropped(engine: Engine) -> None:
    with Session(engine) as s:
        row = s.get(ChallengeCounterRow, DROPPED) or ChallengeCounterRow(key=DROPPED, value=0)
        row.value += 1
        s.add(row)
        s.commit()


def dropped_count(engine: Engine) -> int:
    with Session(engine) as s:
        row = s.get(ChallengeCounterRow, DROPPED)
        return row.value if row is not None else 0


def _event(
    s: Session, challenge_id: int, now: datetime, kind: str, who: str, why: str = "", *,
    from_state: str | None = None, to_state: str | None = None, data: dict[str, Any] | None = None,
) -> None:
    s.add(ChallengeEventRow(
        challenge_id=challenge_id, at=_iso(now), kind=kind, from_state=from_state, to_state=to_state, who=who,
        why=why, data_json=json.dumps(data or {}, ensure_ascii=False),
    ))


def add_event(
    engine: Engine, challenge_id: int, now: datetime, kind: str, who: str, why: str = "", data: dict[str, Any] | None = None,
) -> None:
    """Add one event to a challenge's history (a look, a refused look). 404 for an unknown challenge."""
    with Session(engine) as s:
        _get(s, challenge_id)
        _event(s, challenge_id, now, kind, who, why, data=data)
        s.commit()


def open_challenge(
    engine: Engine, paths: RuntimePaths, draft: ChallengeDraft, now: datetime, *, who: str = "rule",
    home: Any = None, note_exists: Callable[[str], bool] = lambda _id: False, force_card: bool = False,
) -> OpenResult:
    """Record one case of (kind, subject). The evidence is checked first (a miss drops the challenge and counts it);
    then the case joins the open card of its kind and subject, or the card rule decides: 3 cases in 30 days, or one
    of $10 or more, makes a card, else the case stays a note on the run's scorecard. `force_card` (a paid look, #1213)
    skips the count: a case with checked evidence makes a card at once, or joins the open one."""
    if not enabled(home):
        raise ChallengerOff(TOGGLE)
    if draft.target not in TARGETS:
        raise refusal(422, f"unknown target {draft.target!r}", f"use one of {', '.join(TARGETS)}")
    reason = check_evidence(engine, paths, draft.evidence, note_exists)
    if reason is not None:
        _count_dropped(engine)
        log.info("challenge %s/%s dropped: %s", draft.kind, draft.subject, reason)
        return OpenResult("dropped", reason)
    with Session(engine) as s:
        case = ChallengeCaseRow(
            kind=draft.kind, subject=draft.subject, target=draft.target, run_ref=draft.run_ref,
            evidence_json=json.dumps(draft.evidence, ensure_ascii=False), cost_usd=draft.cost_usd, at=_iso(now),
        )
        s.add(case)
        s.flush()
        open_card = s.exec(
            select(ChallengeRow).where(
                ChallengeRow.kind == draft.kind, ChallengeRow.subject == draft.subject, ChallengeRow.state != "closed",
            ).order_by(col(ChallengeRow.id))
        ).first()
        if open_card is not None:
            case.challenge_id = open_card.id
            open_card.evidence_json = json.dumps(
                _merge_evidence(json.loads(open_card.evidence_json), draft.evidence), ensure_ascii=False)
            open_card.updated_at = _iso(now)
            s.add(open_card)
            _event(s, open_card.id or 0, now, "case_added", who, draft.claim or draft.title,
                   data={"case": case.id, "run": draft.run_ref})
            s.commit()
            return OpenResult("joined", challenge_id=open_card.id, case_id=case.id)
        since = _iso(now - timedelta(days=CARD_DAYS))
        cases = [
            c for c in s.exec(select(ChallengeCaseRow).where(
                ChallengeCaseRow.kind == draft.kind, ChallengeCaseRow.subject == draft.subject,
                ChallengeCaseRow.challenge_id == None,  # noqa: E711 - SQL IS NULL
            )).all()
            if c.at >= since  # one clock, one format: ISO strings of the same zone sort as time
        ]
        if not force_card and len(cases) < CARD_CASES and not any((c.cost_usd or 0) >= CARD_COST_USD for c in cases):
            s.commit()
            return OpenResult("note", "a note on the run's scorecard: not enough cases for a card", case_id=case.id)
        card = ChallengeRow(
            target=draft.target, kind=draft.kind, subject=draft.subject,
            pattern_key=draft.pattern_key or f"{draft.kind}:{draft.subject}", title=draft.title, claim=draft.claim,
            evidence_json="[]", evidence_level=draft.evidence_level, proposal_kind=draft.proposal_kind,
            proposal_text=draft.proposal_text, trade=draft.trade, ugly=draft.ugly, cost_amount=draft.cost_amount,
            cost_unit=draft.cost_unit, state="new", created_at=_iso(now), updated_at=_iso(now),
        )
        s.add(card)
        s.flush()
        merged: list[dict[str, str]] = []
        for c in cases:
            c.challenge_id = card.id
            s.add(c)
            merged = _merge_evidence(merged, json.loads(c.evidence_json))
        card.evidence_json = json.dumps(merged, ensure_ascii=False)
        _event(s, card.id or 0, now, "opened", who, draft.claim or draft.title, to_state="new",
               data={"cases": len(cases)})
        challenge_ledger.opened(s, card, now)
        s.commit()
        return OpenResult("card", challenge_id=card.id, case_id=case.id)


# ---- the state machine ---------------------------------------------------------------------------


def _get(s: Session, challenge_id: int) -> ChallengeRow:
    row = s.get(ChallengeRow, challenge_id)
    if row is None:
        raise refusal(404, f"there is no challenge {challenge_id}", "mifal challenger list")
    return row


def _move(
    s: Session, row: ChallengeRow, to: str, now: datetime, who: str, why: str, outcome: str | None,
    *, send_back: bool = False,
) -> None:
    """The only writer of `state`. `send_back` (the follow-through of #1218 only) also allows `applied` -> `your_call`."""
    if to not in STATES:
        raise refusal(422, f"{to!r} is not a state", f"use one of {', '.join(STATES)}")
    if to not in ALLOWED[row.state] and not (send_back and row.state == "applied" and to == "your_call"):
        allowed = ", ".join(sorted(ALLOWED[row.state])) or "none: a closed challenge never reopens"
        raise refusal(409, f"challenge {row.id} cannot go from {row.state} to {to}", f"allowed from {row.state}: {allowed}")
    if to == "closed":
        if outcome not in OUTCOMES:
            raise refusal(422, "closing needs an outcome", f"use one of {', '.join(OUTCOMES)}")
        if outcome not in CLOSE_OUTCOMES[row.state]:
            allowed = ", ".join(sorted(CLOSE_OUTCOMES[row.state]))
            raise refusal(409, f"challenge {row.id} cannot close as {outcome} from {row.state}", f"close it as {allowed}")
        if outcome == "dismissed" and not why.strip():
            raise refusal(422, "a dismissal needs a reason", 'say why, e.g. --reason "already decided"')
    elif outcome is not None:
        raise refusal(422, "only a closed challenge has an outcome", "leave the outcome out")
    before = row.state
    row.state = to
    row.outcome = outcome if to == "closed" else None
    row.updated_at = _iso(now)
    s.add(row)
    if to == "closed" and outcome is not None:
        challenge_ledger.settle(s, row, outcome, now, why.strip())
    _event(s, row.id or 0, now, "state", who, why.strip(), from_state=before, to_state=to,
           data={"outcome": outcome} if outcome else None)


def transition(
    engine: Engine, challenge_id: int, to: str, now: datetime, *, who: str, why: str = "", outcome: str | None = None,
) -> ChallengeRow:
    """Move a challenge along the allowed transitions only. ChallengeError (409 / 422 / 404) on a refusal."""
    with Session(engine) as s:
        row = _get(s, challenge_id)
        _move(s, row, to, now, who, why, outcome)
        s.commit()
        s.refresh(row)
        return row


def send_back(engine: Engine, challenge_id: int, now: datetime, *, who: str, why: str) -> ChallengeRow:
    """The one way back (#1218): an `applied` card whose fix did not work waits for the owner again, in `your_call`."""
    with Session(engine) as s:
        row = _get(s, challenge_id)
        _move(s, row, "your_call", now, who, why, None, send_back=True)
        old = s.exec(select(ChallengeEffectRow).where(ChallengeEffectRow.challenge_id == challenge_id)).first()
        if old is not None and old.status == "pending":  # the old expectation ends: a second accept sets a new one
            old.status = "ended"
            s.add(old)
        s.commit()
        s.refresh(row)
        return row


def close_in(s: Session, row: ChallengeRow, outcome: str, now: datetime, who: str, why: str = "") -> None:
    """Close an applied challenge as `worked` or `did_not_work` inside the caller's session (#1219): the effect sweep
    writes its own row in the same transaction. The caller commits."""
    _move(s, row, "closed", now, who, why, outcome)


def accept(
    engine: Engine, challenge_id: int, now: datetime, who: str, effect: ChallengeEffectRow | None = None,
) -> ChallengeRow:
    """The owner takes the proposal: `your_call` -> `applied`. Any other state is refused. `effect` (#1219) is the
    expected effect with its baseline; it is stored in the same transaction as the move."""
    with Session(engine) as s:
        row = _get(s, challenge_id)
        if row.state != "your_call":
            raise refusal(409, f"challenge {row.id} is {row.state}, only a challenge in your_call can be accepted",
                          f"mifal challenger show {row.id}")
        _move(s, row, "applied", now, who, "accepted", None)
        if effect is not None:
            effect.challenge_id = row.id or 0
            old = s.exec(select(ChallengeEffectRow).where(ChallengeEffectRow.challenge_id == effect.challenge_id)).first()
            if old is not None:  # a card sent back and accepted again: one row per card, the newest expectation
                for f in ("metric", "direction", "size", "window_days", "baseline", "baseline_n", "applied_at", "due_at", "text"):
                    setattr(old, f, getattr(effect, f))
                old.status, old.result, old.result_n, old.checked_at = "pending", None, 0, None
                old.undo_offered_at = old.undone_at = old.undone_by = None
                s.add(old)
            else:
                s.add(effect)
        challenge_ledger.applied(
            s, row, now, who, window_days=effect.window_days if effect else None,
            direction=effect.direction if effect else None)
        s.commit()
        s.refresh(row)
        return row


def dismiss(engine: Engine, challenge_id: int, now: datetime, who: str, reason: str) -> ChallengeRow:
    """Close a challenge as dismissed; the reason is required. Dismissing an owner card makes a ruling."""
    if not reason or not reason.strip():
        raise refusal(422, "a dismissal needs a reason", 'say why, e.g. --reason "already decided"')
    with Session(engine) as s:
        row = _get(s, challenge_id)
        _move(s, row, "closed", now, who, reason, "dismissed")
        if row.target == "owner":
            cases = len(s.exec(select(ChallengeCaseRow).where(ChallengeCaseRow.challenge_id == row.id)).all())
            ruling = RulingRow(
                pattern_key=row.pattern_key, kind=row.kind, subject=row.subject, reason=reason.strip(),
                created_at=_iso(now), case_count=cases, challenge_id=row.id,
            )
            s.add(ruling)
            s.flush()
            _event(s, row.id or 0, now, "ruling", who, reason.strip(), data={"ruling": ruling.id})
        s.commit()
        s.refresh(row)
        return row


def revoke_ruling(engine: Engine, ruling_id: int, now: datetime, who: str) -> RulingRow:
    """Take a ruling back: the pattern may be raised again. The card it came from stays closed."""
    with Session(engine) as s:
        ruling = s.get(RulingRow, ruling_id)
        if ruling is None:
            raise refusal(404, f"there is no ruling {ruling_id}", "mifal challenger list --target owner")
        if ruling.revoked_at is not None:
            raise refusal(409, f"ruling {ruling_id} was already revoked", "nothing to do")
        ruling.revoked_at = _iso(now)
        ruling.revoked_by = who
        s.add(ruling)
        if ruling.challenge_id is not None:
            _event(s, ruling.challenge_id, now, "ruling_revoked", who, data={"ruling": ruling.id})
        s.commit()
        s.refresh(ruling)
        return ruling


# ---- reads ---------------------------------------------------------------------------------------


def list_challenges(engine: Engine, target: str | None = None, state: str | None = None) -> list[ChallengeRow]:
    """Newest first. A filter that names no target or state is a usage error (422)."""
    if target is not None and target not in TARGETS:
        raise refusal(422, f"unknown target {target!r}", f"use one of {', '.join(TARGETS)}")
    if state is not None and state not in STATES:
        raise refusal(422, f"unknown state {state!r}", f"use one of {', '.join(STATES)}")
    stmt = select(ChallengeRow)
    if target is not None:
        stmt = stmt.where(ChallengeRow.target == target)
    if state is not None:
        stmt = stmt.where(ChallengeRow.state == state)
    with Session(engine) as s:
        return list(s.exec(stmt.order_by(col(ChallengeRow.id).desc())).all())


def get_challenge(engine: Engine, challenge_id: int) -> ChallengeRow:
    with Session(engine) as s:
        return _get(s, challenge_id)


def events_of(engine: Engine, challenge_id: int) -> list[ChallengeEventRow]:
    with Session(engine) as s:
        return list(s.exec(select(ChallengeEventRow).where(ChallengeEventRow.challenge_id == challenge_id)
                           .order_by(col(ChallengeEventRow.id))).all())


def cases_of(engine: Engine, challenge_id: int) -> list[ChallengeCaseRow]:
    with Session(engine) as s:
        return list(s.exec(select(ChallengeCaseRow).where(ChallengeCaseRow.challenge_id == challenge_id)
                           .order_by(col(ChallengeCaseRow.id))).all())


def list_rulings(engine: Engine, include_revoked: bool = False) -> list[RulingRow]:
    stmt = select(RulingRow)
    if not include_revoked:
        stmt = stmt.where(RulingRow.revoked_at == None)  # noqa: E711 - SQL IS NULL
    with Session(engine) as s:
        return list(s.exec(stmt.order_by(col(RulingRow.id).desc())).all())


def active_ruling(engine: Engine, pattern_key: str) -> RulingRow | None:
    """The ruling in force for a pattern (the rules read it before they raise anything), or None."""
    with Session(engine) as s:
        return s.exec(select(RulingRow).where(RulingRow.pattern_key == pattern_key, RulingRow.revoked_at == None)  # noqa: E711
                      .order_by(col(RulingRow.id).desc())).first()


def attention_cards(engine: Engine) -> list[ChallengeRow]:
    """The cards that wait for the owner: `your_call`, and an owner card that is not closed."""
    with Session(engine) as s:
        rows = s.exec(select(ChallengeRow).where(ChallengeRow.state != "closed").order_by(col(ChallengeRow.id))).all()
        return [r for r in rows if r.state == "your_call" or r.target == "owner"]
