"""The Challenger's store (#1208, docs/challenger.md): opening a challenge with its evidence checked by code, the card
rule, the state machine, accept and dismiss, and the owner's rulings.

No FastAPI and no clock of its own: every writer takes `now`. Everything is behind the toggle `mifal-1204-challenger`:
`open_challenge` raises `ChallengerOff` and writes nothing while it is off."""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from . import challenge_ledger, features
from .db import (
    BrainRecheck, ChallengeCaseRow, ChallengeCounterRow, ChallengeDropRow, ChallengeEffectRow, ChallengeEventRow, ChallengeRow, FindingRow, RulingRow, FactCheckRow,
)
from .runtime.paths import RuntimePaths

log = logging.getLogger("mifal.challenges")

TOGGLE = "mifal-1204-challenger"
CARD_CASES = 3  # cases of one (kind, subject) ...
CARD_DAYS = 30  # ... within this many days make a card
CARD_COST_USD = 10.0  # or one case of this cost
DROPPED = "dropped_missing_evidence"
RULE_WAIT_MAX = 3  # cards made by rules that wait in `your_call` per target (#1276); the others stay `new`
WAITING_TARGETS = ("brain", "run", "setup")  # the owner cards have their own limit (`owner_cards_open_max`)
MEASURED = ("B5", "B7", "B10")  # one measurement is a card; an open card is updated, no case is added
COMES_BACK = 1.5  # a dismissed measured card comes back when its share or size is this many times what it was

#: one writer of cards at a time: the count of waiting cards and the move to `your_call` are one step
_LOCK = threading.RLock()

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
#: the one move only the rules make, never an owner or the API (#1279): a waiting rule card whose note got queued
STEP_BACK = ("your_call", "new")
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


class ClaimGone(ChallengeError):
    """The cases of a rule's card were computed again and its claim no longer holds (#1447): the card closed itself."""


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
    action: str = ""  # an `own_action` proposal as fields: one of `challenger_actions.ACTIONS` ...
    action_note: str = ""  # ... and the note it is for
    source: str = ""  # rule | look | owner; "" = `look` with `force_card`, `owner` for the owner target, else `rule`
    measure: dict[str, Any] = field(default_factory=dict)  # what a measured rule (B5, B7, B10) saw
    linked_ticket: int | None = None  # the open ticket that already fixes the cause: the card links it
    plain: dict[str, str] = field(default_factory=dict)  # #1281: the look's own summary / gain / risk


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
            if seq is None or not _inside_runs(paths, ticket, lambda: paths.run_dir(ticket, seq), ticket):
                return f"the run {ref} does not exist"
        elif kind == "step":
            ticket, seq, step = _split_step(ref)
            if seq is None or not _inside_runs(paths, ticket, lambda: paths.step_dir(ticket, seq, step), ticket, step):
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


def _inside_runs(paths: RuntimePaths, ticket: str, folder: Callable[[], Path], *names: str) -> bool:
    """The folder a reference points at exists, every name in it is one plain folder name, and it lies inside the runs folder."""
    if not all(n and n not in (".", "..") and "/" not in n and "\\" not in n for n in names):
        return False
    path = folder()
    return path.resolve().is_relative_to(paths.root.resolve()) and path.is_dir()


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


def _count_dropped(engine: Engine, draft: ChallengeDraft | None = None, reason: str = "", now: datetime | None = None) -> None:
    with Session(engine) as s:
        if draft is not None:  # #1312 D25: the drop itself, so the count can reset each week and the owner can read why
            s.add(ChallengeDropRow(at=_iso(now or datetime.now(timezone.utc)), kind=draft.kind, subject=draft.subject, title=draft.title, reason=reason))
        row = s.get(ChallengeCounterRow, DROPPED) or ChallengeCounterRow(key=DROPPED, value=0)
        row.value += 1
        s.add(row)
        s.commit()


def dropped_count(engine: Engine) -> int:
    """All drops since the start (the old counter, kept)."""
    with Session(engine) as s:
        row = s.get(ChallengeCounterRow, DROPPED)
        return row.value if row is not None else 0


def dropped_since(engine: Engine, since: datetime) -> list[ChallengeDropRow]:
    """The drops recorded since `since` (this week's Monday), newest first. Drops from before #1312 have no row: they are not in it."""
    with Session(engine) as s:
        return list(s.exec(select(ChallengeDropRow).where(ChallengeDropRow.at >= _iso(since)).order_by(col(ChallengeDropRow.id).desc())).all())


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
        _count_dropped(engine, draft, reason, now)
        log.info("challenge %s/%s dropped: %s", draft.kind, draft.subject, reason)
        return OpenResult("dropped", reason)
    with _LOCK, Session(engine) as s:
        _step_back_queued(s, now)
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
        card = _new_card(s, draft, cases, now, who, force_card)
        s.commit()
        return OpenResult("card", challenge_id=card.id, case_id=case.id)


def _new_card(
    s: Session, draft: ChallengeDraft, cases: list[ChallengeCaseRow], now: datetime, who: str, force_card: bool,
) -> ChallengeRow:
    """A new card from its cases. A card with a proposal goes to `your_call` at once (a rule card only while the target has
    a free place, #1276); one without stays `new`."""
    source = draft.source or ("look" if force_card else "owner" if draft.target == "owner" else "rule")
    card = ChallengeRow(
        target=draft.target, kind=draft.kind, subject=draft.subject,
        pattern_key=draft.pattern_key or f"{draft.kind}:{draft.subject}", title=draft.title, claim=draft.claim,
        evidence_json="[]", evidence_level=draft.evidence_level, proposal_kind=draft.proposal_kind,
        proposal_text=draft.proposal_text, trade=draft.trade, ugly=draft.ugly, cost_amount=draft.cost_amount,
        cost_unit=draft.cost_unit, state="new", created_at=_iso(now), updated_at=_iso(now), source=source,
        action=draft.action, action_note=draft.action_note, linked_ticket=draft.linked_ticket, measure_json=json.dumps(draft.measure, ensure_ascii=False),
        plain_json=json.dumps(draft.plain, ensure_ascii=False),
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
    if card.proposal_kind != "none" and (card.source != "rule" or (_has_place(s, card.target) and not _note_queued(s, card))):
        _move(s, card, "your_call", now, who, "a proposal waits for the owner", None)
    return card


def open_once(
    engine: Engine, paths: RuntimePaths, draft: ChallengeDraft, now: datetime, *, who: str = "rule", home: Any = None,
    note_exists: Callable[[str], bool] = lambda _id: False,
) -> OpenResult | None:
    """`open_challenge`, once per (kind, subject, run): a case is a run that showed the finding, not a day that passed. A
    repeated pass, or a run counted before (also by a card the owner dismissed), adds nothing: None."""
    with _LOCK:
        with Session(engine) as s:
            seen = s.exec(select(ChallengeCaseRow.id).where(
                ChallengeCaseRow.kind == draft.kind, ChallengeCaseRow.subject == draft.subject,
                ChallengeCaseRow.run_ref == draft.run_ref,
            )).first()
        if seen is not None:
            return None
        return open_challenge(engine, paths, draft, now, who=who, home=home, note_exists=note_exists)


def measure_grew(old: dict[str, Any], new: dict[str, Any]) -> bool:
    """A dismissed measured card (B5, B7, B10) comes back only when a note's text changed, or its share or size is at least
    1.5 times what it was."""
    if new.get("hash") and old.get("hash") != new.get("hash"):
        return True
    for key in ("share", "bytes"):
        was, now_ = old.get(key), new.get(key)
        if isinstance(was, (int, float)) and isinstance(now_, (int, float)) and was > 0 and now_ >= COMES_BACK * was - 1e-9:
            return True
    return False


def open_measured(
    engine: Engine, paths: RuntimePaths, draft: ChallengeDraft, now: datetime, *, who: str = "rule", home: Any = None,
    note_exists: Callable[[str], bool] = lambda _id: False,
) -> OpenResult:
    """A rule that measures many steps or two texts (B5, B7, B10): one measurement is enough for a card. While the card is
    open a later pass updates its claim and evidence and adds no case. A dismissed card is replaced only when the
    measure grew (`measure_grew`)."""
    if not enabled(home):
        raise ChallengerOff(TOGGLE)
    reason = check_evidence(engine, paths, draft.evidence, note_exists)
    if reason is not None:
        _count_dropped(engine, draft, reason, now)
        log.info("challenge %s/%s dropped: %s", draft.kind, draft.subject, reason)
        return OpenResult("dropped", reason)
    with _LOCK, Session(engine) as s:
        _step_back_queued(s, now)
        newest = s.exec(select(ChallengeRow).where(
            ChallengeRow.kind == draft.kind, ChallengeRow.subject == draft.subject,
        ).order_by(col(ChallengeRow.id).desc())).first()
        if newest is not None and newest.state != "closed":
            newest.title, newest.claim = draft.title, draft.claim
            kept = [e for e in json.loads(newest.evidence_json or "[]") if e.get("type") != "step"]  # what other rules added stays
            newest.evidence_json = json.dumps(_merge_evidence(draft.evidence, kept), ensure_ascii=False)
            newest.measure_json = json.dumps(draft.measure, ensure_ascii=False)
            newest.updated_at = _iso(now)
            s.add(newest)
            s.commit()
            return OpenResult("joined", challenge_id=newest.id)
        if newest is not None and newest.outcome == "dismissed":
            try:
                before = json.loads(newest.measure_json or "{}")
            except ValueError:
                before = {}
            if not measure_grew(before if isinstance(before, dict) else {}, draft.measure):
                s.commit()  # the step back above stays
                return OpenResult("note", "dismissed: nothing changed since", newest.id)
        case = ChallengeCaseRow(
            kind=draft.kind, subject=draft.subject, target=draft.target, run_ref=draft.run_ref or f"measure:{draft.kind}",
            evidence_json=json.dumps(draft.evidence, ensure_ascii=False), cost_usd=draft.cost_usd, at=_iso(now),
        )
        s.add(case)
        s.flush()
        draft.source = draft.source or "rule"  # a measured rule's card is a rule card: it counts toward the wait limit
        card = _new_card(s, draft, [case], now, who, False)
        s.commit()
        return OpenResult("card", challenge_id=card.id, case_id=case.id)


def add_evidence(
    engine: Engine, challenge_id: int, evidence: list[dict[str, str]], now: datetime, who: str, why: str,
) -> bool:
    """Add evidence another rule found about the same note to its card (no case). True when the card grew."""
    with _LOCK, Session(engine) as s:
        row = _get(s, challenge_id)
        old = json.loads(row.evidence_json or "[]")
        merged = _merge_evidence(old, evidence)
        if len(merged) == len(old):
            return False
        row.evidence_json = json.dumps(merged, ensure_ascii=False)
        row.updated_at = _iso(now)
        s.add(row)
        _event(s, challenge_id, now, "evidence_added", who, why)
        s.commit()
        return True


def adopt_proposal(
    engine: Engine, challenge_id: int, now: datetime, who: str, *, kind: str, text: str, trade: str = "", ugly: str = "",
    action: str = "", action_note: str = "", plain: dict[str, str] | None = None,
) -> bool:
    """A look on a card without a proposal: when the look proposes something, the card takes it (kind, text, trade, ugly)
    and goes to `your_call`, outside the queue of the rules. A proposal that is already there is never replaced."""
    if kind not in PROPOSALS or kind == "none":
        return False
    with _LOCK, Session(engine) as s:
        row = _get(s, challenge_id)
        if row.state not in ("new", "testing", "your_call") or row.proposal_kind != "none":
            return False
        waited, target = row.state == "your_call" and row.source == "rule", row.target
        row.proposal_kind, row.proposal_text = kind, text
        row.action, row.action_note = (action, action_note) if kind == "own_action" else ("", "")
        if trade:
            row.trade = trade
        if ugly:
            row.ugly = ugly
        row.source = "look"
        if plain:
            row.plain_json = json.dumps(plain, ensure_ascii=False)
        row.updated_at = _iso(now)
        s.add(row)
        _event(s, challenge_id, now, "proposal_added", who, text[:300], data={"proposal_kind": kind})
        if row.state in ("new", "testing"):
            _move(s, row, "your_call", now, who, "a look proposed a change", None)
        if waited:  # its waiting place is free now: the next card of the target moves up
            s.flush()
            _promote_waiting(s, target, now)
        s.commit()
        return True


# ---- the waiting places --------------------------------------------------------------------------


def _waiting(s: Session, target: str) -> int:
    return len(s.exec(select(ChallengeRow.id).where(
        ChallengeRow.state == "your_call", ChallengeRow.source == "rule", ChallengeRow.target == target)).all())


def _has_place(s: Session, target: str) -> bool:
    return target not in WAITING_TARGETS or _waiting(s, target) < RULE_WAIT_MAX


def _note_queued(s: Session, row: ChallengeRow) -> bool:
    """A rule card that proposes `queue_rewrite` for a note that already waits for a re-check has nothing left to propose:
    it takes no place in `your_call` (#1279). Cards of looks and of the owner are never held back."""
    if row.source != "rule" or row.proposal_kind != "own_action" or row.action != "queue_rewrite" or not row.action_note:
        return False
    return s.exec(select(BrainRecheck.id).where(
        BrainRecheck.note_id == row.action_note, BrainRecheck.done_at == None,  # noqa: E711
    )).first() is not None


def _step_back_queued(s: Session, now: datetime) -> None:
    """The rule cards waiting in `your_call` whose note got queued for a re-check since step back to `new`; the next card of
    the target moves up. When the re-check is done and a later pass still sees the finding, the card moves up as usual."""
    rows = s.exec(select(ChallengeRow).where(
        ChallengeRow.state == "your_call", ChallengeRow.source == "rule", ChallengeRow.proposal_kind == "own_action",
        ChallengeRow.action == "queue_rewrite")).all()
    targets: set[str] = set()
    for row in rows:
        if _note_queued(s, row):
            _move(s, row, "new", now, "rule", "its note already waits for a re-check", None, step_back=True)
            targets.add(row.target)
    for target in sorted(targets):
        _promote_waiting(s, target, now)


def step_back_queued(engine: Engine, now: datetime) -> None:
    with _LOCK, Session(engine) as s:
        _step_back_queued(s, now)
        s.commit()


def _promote_waiting(s: Session, target: str, now: datetime) -> None:
    """A place in `your_call` was freed: the `new` cards of rules of this target that have a proposal move up, the ones with
    the most cases first."""
    if target not in WAITING_TARGETS:
        return
    free = RULE_WAIT_MAX - _waiting(s, target)
    if free <= 0:
        return
    queued = s.exec(select(ChallengeRow).where(
        ChallengeRow.state == "new", ChallengeRow.source == "rule", ChallengeRow.target == target,
        ChallengeRow.proposal_kind != "none")).all()
    counts = {c.id: len(s.exec(select(ChallengeCaseRow.id).where(ChallengeCaseRow.challenge_id == c.id)).all()) for c in queued}
    queued = [r for r in queued if not _note_queued(s, r)]
    for row in sorted(queued, key=lambda r: (-counts[r.id], r.id or 0))[:free]:
        _move(s, row, "your_call", now, "rule", "a place to wait is free", None)


# ---- the state machine ---------------------------------------------------------------------------


def _get(s: Session, challenge_id: int) -> ChallengeRow:
    row = s.get(ChallengeRow, challenge_id)
    if row is None:
        raise refusal(404, f"there is no challenge {challenge_id}", "mifal challenger list")
    return row


def _move(
    s: Session, row: ChallengeRow, to: str, now: datetime, who: str, why: str, outcome: str | None,
    *, send_back: bool = False, step_back: bool = False,
) -> None:
    """The only writer of `state`. `send_back` (the follow-through of #1218 only) also allows `applied` -> `your_call`;
    `step_back` (the rules only, #1279) allows `your_call` -> `new`."""
    if to not in STATES:
        raise refusal(422, f"{to!r} is not a state", f"use one of {', '.join(STATES)}")
    held = ALLOWED[row.state] | (frozenset({"new"}) if step_back and (row.state, to) == STEP_BACK else frozenset())
    if to not in held and not (send_back and row.state == "applied" and to == "your_call"):
        allowed = ", ".join(sorted(held)) or "none: a closed challenge never reopens"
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
    if before == "your_call" and to != "your_call":
        _promote_waiting(s, row.target, now)


def transition(
    engine: Engine, challenge_id: int, to: str, now: datetime, *, who: str, why: str = "", outcome: str | None = None,
) -> ChallengeRow:
    """Move a challenge along the allowed transitions only. ChallengeError (409 / 422 / 404) on a refusal."""
    with _LOCK, Session(engine) as s:
        row = _get(s, challenge_id)
        _move(s, row, to, now, who, why, outcome)
        s.commit()
        s.refresh(row)
        return row


def send_back(engine: Engine, challenge_id: int, now: datetime, *, who: str, why: str) -> ChallengeRow:
    """The one way back (#1218): an `applied` card whose fix did not work waits for the owner again, in `your_call`."""
    with _LOCK, Session(engine) as s:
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
    estimate: str = "{}",
) -> ChallengeRow:
    """The owner takes the proposal: `your_call` -> `applied`. Any other state is refused. `effect` (#1219) is the
    expected effect with its baseline; it is stored in the same transaction as the move. `estimate` (#1289) is the cost estimate
    (`challenger_cost.stamp`) kept with the card; the first one stays, later runs never change it."""
    with _LOCK, Session(engine) as s:
        row = _get(s, challenge_id)
        if row.state != "your_call":
            raise refusal(409, f"challenge {row.id} is {row.state}, only a challenge in your_call can be accepted",
                          f"mifal challenger show {row.id}")
        _move(s, row, "applied", now, who, "accepted", None)
        if estimate and estimate != "{}" and (row.estimate_json or "{}") == "{}":
            row.estimate_json = estimate
            s.add(row)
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
    with _LOCK, Session(engine) as s:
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


def card_facts(engine: Engine, rows: list[ChallengeRow]) -> dict[int, dict[str, Any]]:
    """#1312: what a card list shows beyond the row, read for all cards at once (two queries, however many cards):
    `fact_check` (the newest linked fact check's id, result and time; `result` is `running` while it has no result yet)
    and `waiting_since` (when a Your call card came to Your call)."""
    ids = [r.id for r in rows if r.id is not None]
    out: dict[int, dict[str, Any]] = {i: {"fact_check": None, "waiting_since": None} for i in ids}
    wanted: dict[int, int] = {}  # fact check id -> the card that links it (the newest link wins)
    for r in rows:
        for ref in json.loads(r.linked_fact_checks_json or "[]"):
            if str(ref).isdigit() and r.id is not None:
                wanted[int(ref)] = r.id
    with Session(engine) as s:
        if wanted:
            for f in s.exec(select(FactCheckRow).where(col(FactCheckRow.id).in_(list(wanted)))).all():
                card = out[wanted[f.id or 0]]
                if card["fact_check"] is None or (f.id or 0) > card["fact_check"]["id"]:
                    card["fact_check"] = {"id": f.id, "result": f.last_result or "running", "at": f.last_at}
        waiting = [r.id for r in rows if r.state == "your_call" and r.id is not None]
        if waiting:
            events = s.exec(select(ChallengeEventRow).where(
                col(ChallengeEventRow.challenge_id).in_(waiting), ChallengeEventRow.to_state == "your_call",
            ).order_by(col(ChallengeEventRow.id))).all()
            for e in events:  # ascending: the last one is the newest
                out[e.challenge_id]["waiting_since"] = e.at
    return out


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


def cases_now(engine: Engine, rulings: list[RulingRow]) -> dict[int, int]:
    """#1312 D19: the cases the pattern of each ruling has now: those of the newest card of the pattern that is not the one the
    ruling came from (two queries for all rulings). A ruling with no such card has no entry."""
    keys = {r.pattern_key for r in rulings}
    if not keys:
        return {}
    with Session(engine) as s:
        cards = s.exec(select(ChallengeRow).where(col(ChallengeRow.pattern_key).in_(keys)).order_by(col(ChallengeRow.id))).all()
        newest: dict[str, ChallengeRow] = {}
        for c in cards:  # ascending: the last card of a pattern wins
            newest[c.pattern_key] = c
        ids = [c.id for c in newest.values() if c.id is not None]
        counts: dict[int, int] = {}
        if ids:
            for case in s.exec(select(ChallengeCaseRow).where(col(ChallengeCaseRow.challenge_id).in_(ids))).all():
                counts[case.challenge_id] = counts.get(case.challenge_id, 0) + 1
    out: dict[int, int] = {}
    for r in rulings:
        card = newest.get(r.pattern_key)
        if card is not None and card.id != r.challenge_id and r.id is not None:
            out[r.id] = counts.get(card.id or 0, 0)
    return out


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


# ---- checking a card again (#1447) ---------------------------------------------------------------


def _when(at: str) -> datetime | None:
    try:
        d = datetime.fromisoformat(at)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def meets_card_rule(kind: str, cases: list[ChallengeCaseRow]) -> bool:
    """The card rule on a card's own cases: 3 distinct runs inside any 30 days, or one case of $10 or more. A measured rule
    (B5, B7, B10) needs one case. Age alone never fails it."""
    if not cases:
        return False
    if kind in MEASURED or any((c.cost_usd or 0) >= CARD_COST_USD for c in cases):
        return True
    seen: dict[str, datetime] = {}
    for c in cases:
        at = _when(c.at)
        if at is not None and (c.run_ref not in seen or at < seen[c.run_ref]):
            seen[c.run_ref] = at
    times = sorted(seen.values())
    span = timedelta(days=CARD_DAYS)
    return any(times[i + CARD_CASES - 1] - times[i] <= span for i in range(len(times) - CARD_CASES + 1))


def _recheckable(s: Session, row: ChallengeRow) -> bool:
    if row.state not in ("new", "testing", "your_call") or row.target == "owner":
        return False
    events = s.exec(select(ChallengeEventRow).where(ChallengeEventRow.challenge_id == row.id)).all()
    if row.source == "":
        if not any(e.kind == "opened" and e.who == "rule" for e in events):
            return False
    elif row.source != "rule":
        return False
    for e in events:
        if e.to_state == "applied":
            return False  # a card sent back was accepted once
        if e.kind == "look" and json.loads(e.data_json or "{}").get("second"):
            return False
    return s.exec(select(ChallengeCaseRow.id).where(ChallengeCaseRow.challenge_id == row.id)).first() is not None


def recheckable(engine: Engine, row: ChallengeRow) -> bool:
    """A card the Challenger may compute again: unanswered, made by a rule, never accepted, never rewritten by a second look."""
    with Session(engine) as s:
        return _recheckable(s, row)


@dataclass
class Settled:
    """`status`: `closed` (the card closed as not_proven), `trimmed` (cases dropped, the claim holds) or `same`."""

    status: str
    why: str = ""
    dropped: int = 0


def _evidence_keys(cases: list[ChallengeCaseRow]) -> set[tuple[Any, Any]]:
    return {(e.get("type"), e.get("ref")) for c in cases for e in json.loads(c.evidence_json or "[]")}


def _sentence(gone: int, total: int, left: int, why: str) -> str:
    if left == 0:
        return f"None of its {total} cases is true any more: {why}."
    return f"{gone} of its {total} cases are no longer true: {why}. The {left} that are left are too few for a card."


def settle_cases(
    engine: Engine, challenge_id: int, gone: dict[int, str], now: datetime, fresh: dict[int, ChallengeDraft] | None = None,
) -> Settled:
    """Apply what a check found (`gone`: case id -> why it is no longer true). A gone case leaves `challenge_cases` and is kept
    whole in a `case_dropped` event. When the cases that are left no longer meet the card rule the card closes as `not_proven`
    with one plain sentence (its true cases are loose again and may count for a new card); else its evidence loses what only
    the gone cases carried, and its claim (and for R6 and B1 its ticket text) is taken from `fresh`, the draft that still holds
    its newest remaining case. Nothing gone, nothing written."""
    if not gone:
        return Settled("same")
    with _LOCK, Session(engine) as s:
        row = _get(s, challenge_id)
        if not _recheckable(s, row):
            return Settled("same")
        cases = list(s.exec(select(ChallengeCaseRow).where(ChallengeCaseRow.challenge_id == challenge_id)
                            .order_by(col(ChallengeCaseRow.id))).all())
        dropped = [c for c in cases if c.id in gone]
        if not dropped:
            return Settled("same")
        left = [c for c in cases if c.id not in gone]
        looked = {
            int(json.loads(e.data_json or "{}").get("case", 0)) for e in s.exec(select(ChallengeEventRow).where(
                ChallengeEventRow.challenge_id == challenge_id, ChallengeEventRow.kind == "case_added",
                ChallengeEventRow.who != "rule")).all()
        }
        own = [c for c in left if c.id not in looked]
        for c in dropped:
            _event(s, challenge_id, now, "case_dropped", "rule", gone[c.id or 0], data={
                "case": c.id, "run": c.run_ref, "cost_usd": c.cost_usd, "at": c.at,
                "evidence": json.loads(c.evidence_json or "[]"),
            })
            s.delete(c)
        s.flush()
        if meets_card_rule(row.kind, own):
            keep = _evidence_keys(left)
            lost = _evidence_keys(dropped) - keep
            old = json.loads(row.evidence_json or "[]")
            row.evidence_json = json.dumps([e for e in old if (e.get("type"), e.get("ref")) not in lost], ensure_ascii=False)
            newest = next((fresh[c.id] for c in reversed(own) if fresh and c.id in fresh), None)
            if newest is not None:
                if newest.claim:
                    row.claim = newest.claim
                if row.kind in ("R6", "B1") and row.proposal_kind == "ticket_draft" and newest.proposal_text:
                    row.proposal_text = newest.proposal_text
            row.updated_at = _iso(now)
            s.add(row)
            s.commit()
            return Settled("trimmed", dropped=len(dropped))
        why = _sentence(len(dropped), len(cases), len(own), gone[dropped[0].id or 0])
        for c in own:
            c.challenge_id = None
            s.add(c)
        _move(s, row, "closed", now, "rule", why, "not_proven")
        s.commit()
        return Settled("closed", why, len(dropped))


def closing_sentence(engine: Engine, challenge_id: int) -> str:
    """The reason the card closed itself (the `why` of its newest state event)."""
    with Session(engine) as s:
        e = s.exec(select(ChallengeEventRow).where(
            ChallengeEventRow.challenge_id == challenge_id, ChallengeEventRow.kind == "state",
        ).order_by(col(ChallengeEventRow.id).desc())).first()
        return e.why if e is not None else ""
