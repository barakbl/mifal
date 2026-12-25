"""The Challenger checks a card's claim again (#1447, docs/challenger.md "Checked again"): code only, no model, no cost.

The cases of a card made by a rule are computed again by the **same rule functions** that opened them. Each case gets a
verdict: true, gone (with a reason) or unknown. Missing data (no `run.json`, no verdict file, no scorecard, no brain index,
too few steps) is always unknown, and unknown counts as true: missing data never closes a card. A B3 note with fewer than
`B3_MIN` fix rounds is not missing data: its cases are untrue.

`challenges.settle_cases` applies the verdicts in one locked step. Four things start a check:

- `recheck_run`: a stored scorecard was replaced by a different one (per-run rules, cards and loose cases);
- `before_accept`: Accept on a card (page, CLI, daily), and `POST /check` before the page makes the GitHub issue;
- `clean_up`: once now, and once after each recount of the findings.

Cards the owner answered, cards of a look or about the owner, cards sent back after an accept and cards a second look rewrote
are never touched (`challenges.recheckable`)."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from .. import brain, brain_index, challenges
from ..db import ChallengeCaseRow, ChallengeRow
from . import challenger_brain, challenger_runs, challenger_tickets, finding_outcomes, scorecard, states
from .paths import VERDICT_JSON, RuntimePaths

log = logging.getLogger("mifal.challenger_recheck")

PER_RUN = ("R1", "R3", "R4", "R5", "R6", "R10", "R12")
WINDOW = ("R7", "R11", "S1", "S2", "S8", "S9")
IMPACT = ("B3", "B4", "B8")
MEASURED = challenges.MEASURED
LOOSE_DAYS = challenges.CARD_DAYS  # the loose cases that can still count for a card
ORDER = ("new", "testing", "your_call")  # a stale card never moves up into the Inbox on its way out

#: why a case of each rule is no longer true (plain words: no run numbers, paths or file names)
REASON = {
    "R1": "the run was not wasteful when it was counted again",
    "R3": "no round of this reviewer had only findings that ended not confirmed",
    "R4": "no serious finding of this reviewer was raised again",
    "R5": "no serious finding was open when the work was delivered",
    "R6": "the run did not fail for this reason",
    "R10": "the run is not a third run or later of its ticket",
    "R12": "the run was not cancelled",
    "R7": "the limit was hit fewer times than a card needs when counted again",
    "S8": "the limit was hit fewer times than a card needs when counted again",
    "R11": "the check no longer shows the pattern when counted again",
    "S1": "the reviewer was not in as many runs, or it did block, when counted again",
    "S2": "the reviewer's findings no longer show the pattern when counted again",
    "S9": "the manager's actions no longer show the pattern when counted again",
    "B1": "the note was not restated or logged again in that run",
    "B4": "the failure the note warns about did not happen with the note in the prompt",
    "B8": "the failure did not happen without the note",
    "B5": "the note is delivered in fewer steps than before",
    "B7": "the two notes no longer say the same",
    "B10": "the brain in a prompt is lighter now",
}
NOTE_GONE = "the note is no longer in the brain"

BrainLoader = Callable[[], "tuple[brain.Vault, str] | None"]


@dataclass
class Ctx:
    """What a check reads: the repo's database and runs, `now`, and (only for the brain rules) a loader of its vault and name."""

    engine: Engine
    paths: RuntimePaths
    home: Any
    now: datetime
    brain: BrainLoader | None = None
    cache: dict[Any, Any] = field(default_factory=dict)
    fresh: dict[int, challenges.ChallengeDraft] = field(default_factory=dict)  # case id -> the draft that still holds it

    def cached(self, key: Any, make: Callable[[], Any]) -> Any:
        if key not in self.cache:
            self.cache[key] = make()
        return self.cache[key]


def _when(at: str, fallback: datetime) -> datetime:
    return challenges._when(at) or fallback  # noqa: SLF001


def _ref(case: ChallengeCaseRow) -> tuple[str, int] | None:
    ticket, _, seq = case.run_ref.partition("/")
    return (ticket, int(seq)) if ticket and seq.isdigit() else None


# ---- the verdict of one case: a reason when it is gone, None when it is true or unknown -------------------------------


def _missing_verdicts(ctx: Ctx, record: Any) -> bool:
    """A reviewer step that succeeded has no readable verdict file: `finding_outcomes.compute` skips it without a word."""
    return any(
        s.role == "reviewer" and s.status == "succeeded"
        and finding_outcomes._read_findings(ctx.paths.step_dir(record.ticket, record.seq, s.id) / VERDICT_JSON) is None  # noqa: SLF001
        for s in record.steps
    )


def _run_check(ctx: Ctx, case: ChallengeCaseRow) -> str | None:
    ref = _ref(case)
    if ref is None:
        return None
    record = scorecard._load(ctx.paths, *ref)  # noqa: SLF001
    if record is None or not states.is_finished(record.status):
        return None
    if case.kind in ("R4", "R5") and _missing_verdicts(ctx, record):
        return None
    if case.kind == "R3" and not challenger_runs._findings(ctx.engine, *ref):  # noqa: SLF001
        return None
    card = ctx.cached(("card", ref), lambda: scorecard.build(ctx.paths, ctx.engine, record))  # not stored: no second check
    now = _when(case.at, ctx.now)
    drafts = ctx.cached(("run", ref, case.at), lambda: challenger_runs._run_drafts(ctx.paths, ctx.engine, card, now))  # noqa: SLF001
    return _hold(ctx, case, next((d for d in drafts if d.kind == case.kind and (case.kind == "R1" or d.subject == case.subject)), None))


def _hold(ctx: Ctx, case: ChallengeCaseRow, draft: challenges.ChallengeDraft | None) -> str | None:
    """None when `draft` (what the rule says now) holds the case, and the draft is kept for the card's corrected claim; else why not."""
    if draft is None:
        return REASON[case.kind]
    if case.id is not None:
        ctx.fresh[case.id] = draft
    return None


def _window_check(ctx: Ctx, case: ChallengeCaseRow) -> str | None:
    now = _when(case.at, ctx.now)
    found = ctx.cached(("window", case.at), lambda: (
        challenger_runs._window_cards(ctx.engine, now),  # noqa: SLF001
        challenger_runs._window_drafts(ctx.paths, ctx.engine, now, challenger_runs._week(now)),  # noqa: SLF001
    ))
    cards, drafts = found
    if not cards:
        return None
    if case.kind in ("R11", "S1", "S2") and any(
        scorecard._load(ctx.paths, str(c.get("ticket")), int(c.get("seq") or 0)) is None for c in cards  # noqa: SLF001
    ):
        return None  # these rules skip a run whose run.json is missing: the counts are then too small to judge
    return _hold(ctx, case, next((d for d in drafts if d.kind == case.kind and d.subject == case.subject), None))


def _brain(ctx: Ctx) -> Any | None:
    """The vault's notes as the rules read them; None when there is no loader, no repo name or no readable index."""
    def load() -> Any | None:
        if ctx.brain is None:
            return None
        try:
            got = ctx.brain()
            if got is None:
                return None
            vault, repo = got
            cands = brain_index.pack_candidates(vault, repo)
        except Exception as exc:  # noqa: BLE001 - no index: nothing to judge
            log.info("recheck: no brain index: %s", exc)
            return None
        if not cands:
            return None
        bodies = {n["id"]: n["body"] for n in cands}
        return SimpleNamespace(
            vault=vault, repo=repo, cands=cands, known=set(bodies), bodies=bodies,
            sizes={i: len(b.encode("utf-8")) for i, b in bodies.items()},
        )
    return ctx.cached("brain", load)


def _readable(ctx: Ctx, ref: tuple[str, int]) -> bool:
    """The brain rules read `run.json` as plain JSON: a run counts when the file is there and parses."""
    try:
        return isinstance(json.loads(ctx.paths.run_json(*ref).read_text(encoding="utf-8")), dict)
    except (OSError, ValueError):
        return False


def _impact_check(ctx: Ctx, case: ChallengeCaseRow, days: int, siblings: list[ChallengeCaseRow]) -> str | None:
    b = _brain(ctx)
    ref = _ref(case)
    if b is None or ref is None:  # no index, or a case that names no run: nothing to compare with
        return None
    if not _readable(ctx, ref):  # no run.json: the run reads as empty, which is not "gone"
        return None
    if case.kind == "B3" and any(
        o.kind == "B3" and o.subject == case.subject and (r := _ref(o)) is not None and not _readable(ctx, r)
        for o in siblings
    ):
        return None  # the tries of this note are incomplete
    if case.subject not in b.known:
        return NOTE_GONE

    def scan() -> tuple[list[Any], dict[str, int]]:
        tries: dict[str, int] = {}
        return challenger_brain._impact_drafts(ctx.engine, ctx.paths.root, b.vault, b.repo, b.known, ctx.now, days, tries), tries  # noqa: SLF001

    drafts, tries = ctx.cached(("impact", days), scan)
    mine = next((d for d in drafts if d.kind == case.kind and d.subject == case.subject and d.run_ref == case.run_ref), None)
    if mine is not None:
        return _hold(ctx, case, mine)
    if case.kind == "B3":
        m = tries.get(case.subject, 0)
        if m < challenger_brain.B3_MIN:
            return f"the note was there for only {m} tries, too few to say"
        return "the fix rate with the note is above the rate without it"
    return REASON[case.kind]


def _b1_check(ctx: Ctx, case: ChallengeCaseRow) -> str | None:
    b = _brain(ctx)
    if b is None:
        return None
    if case.subject not in b.known:
        return NOTE_GONE
    if case.run_ref.startswith("note:") or _ref(case) is None:
        return None  # B11: the note exists

    def scan() -> list[Any]:
        now = _when(case.at, ctx.now)
        notes = brain_index.list_notes(b.vault, b.repo)
        out = challenger_brain._restated_drafts(b.vault, b.repo, now, set(), b.known)  # noqa: SLF001
        return out + challenger_brain._env_drafts(ctx.engine, b.vault, notes, b.bodies, set(), now)  # noqa: SLF001

    drafts = ctx.cached(("b1", case.at), scan)
    return _hold(ctx, case, next((d for d in drafts if d.subject == case.subject and d.run_ref == case.run_ref), None))


def _measured_check(ctx: Ctx, case: ChallengeCaseRow) -> str | None:
    b = _brain(ctx)
    if b is None:
        return None
    ids = case.subject.removeprefix("pair:").split("|") if case.kind == "B7" else [case.subject]
    if case.kind != "B10" and any(i not in b.known for i in ids):
        return NOTE_GONE
    if case.kind == "B7":
        drafts = ctx.cached("b7", lambda: challenger_brain._twice_drafts(b.cands))  # noqa: SLF001
    else:
        steps = ctx.cached("steps", lambda: challenger_brain._brain_json_steps(  # noqa: SLF001
            ctx.paths.root, ctx.now - timedelta(days=challenger_brain.B5_DAYS)))
        if len(steps) < challenger_brain.B5_MIN_STEPS:
            return None  # a smaller sample says nothing, either way
        drafts = ctx.cached(("measured", case.kind), lambda: (
            challenger_brain._everywhere_drafts(steps, b.known, b.bodies) if case.kind == "B5"  # noqa: SLF001
            else challenger_brain._weight_drafts(steps, b.sizes)))  # noqa: SLF001
    held = any(d.kind == case.kind and d.subject == case.subject for d in drafts)
    return None if held else REASON[case.kind]


def judge(ctx: Ctx, cases: list[ChallengeCaseRow]) -> dict[int, str]:
    """case id -> why it is no longer true, for the cases that are not. A check that fails is logged and the case counts as true."""
    gone: dict[int, str] = {}
    oldest = min((_when(c.at, ctx.now) for c in cases), default=ctx.now)
    days = challenger_brain.brain_impact.TRIGGER_DAYS + max(0, (ctx.now - oldest).days + 1)
    for c in cases:
        try:
            if c.kind in PER_RUN:
                why = _run_check(ctx, c)
            elif c.kind in WINDOW:
                why = _window_check(ctx, c)
            elif c.kind in IMPACT:
                why = _impact_check(ctx, c, days, cases)
            elif c.kind == "B1":
                why = _b1_check(ctx, c)
            elif c.kind in MEASURED:
                why = _measured_check(ctx, c)
            else:
                why = None
        except Exception as exc:  # noqa: BLE001 - a check that cannot run is unknown, never a reason to close a card
            log.warning("recheck of case %s (%s) failed: %s", c.id, c.kind, exc)
            why = None
        if why and c.id is not None:
            gone[c.id] = why
    return gone


# ---- the entry points ---------------------------------------------------------------------------------------------


def recheck_card(ctx: Ctx, challenge_id: int) -> challenges.Settled:
    """Compute the cases of one card again. A card that is not `recheckable` is left as it is."""
    row = challenges.get_challenge(ctx.engine, challenge_id)
    if not challenges.recheckable(ctx.engine, row):
        return challenges.Settled("same")
    cases = challenges.cases_of(ctx.engine, challenge_id)
    res = challenges.settle_cases(ctx.engine, challenge_id, judge(ctx, cases), ctx.now, ctx.fresh)
    if res.status != "closed":
        try:
            challenger_tickets.refresh(ctx.engine, challenge_id)
        except Exception as exc:  # noqa: BLE001 - the text is the old one; the claim still holds
            log.warning("ticket text of card %s could not be refreshed: %s", challenge_id, exc)
    return res


def before_accept(ctx: Ctx, challenge_id: int) -> None:
    """Accept (page, CLI, daily) checks first. `ClaimGone` (409) when the claim no longer holds: the card closed itself as
    `not_proven` and nothing is created. A card that is not `recheckable` passes. A technical failure of the check is logged and
    the owner is not stopped by it."""
    if not challenges.enabled(ctx.home):
        return
    row = challenges.get_challenge(ctx.engine, challenge_id)  # 404 for an unknown card
    if not challenges.recheckable(ctx.engine, row):
        return
    try:
        res = recheck_card(ctx, challenge_id)
    except challenges.ChallengeError:
        raise
    except Exception as exc:  # noqa: BLE001 - unknown counts as true
        log.warning("recheck of card %s failed: %s", challenge_id, exc)
        return
    if res.status == "closed":
        raise gone_error(challenge_id, res.why)


def gone_error(challenge_id: int, why: str) -> challenges.ClaimGone:
    return challenges.ClaimGone(
        409, f"error: challenge {challenge_id} no longer holds: {why.rstrip('.')}. "
        f"next: nothing was created; see mifal challenger show {challenge_id}")


def _drop_loose(engine: Engine, gone: dict[int, str]) -> int:
    """A loose case that is no longer true is deleted, or a wrong old note would still help to make a card."""
    n = 0
    with challenges._LOCK, Session(engine) as s:  # noqa: SLF001
        for cid, why in gone.items():
            c = s.get(ChallengeCaseRow, cid)
            if c is not None and c.challenge_id is None:
                log.info("recheck: loose case %s (%s %s) dropped: %s", cid, c.kind, c.run_ref, why)
                s.delete(c)
                n += 1
        s.commit()
    return n


def recheck_run(engine: Engine, paths: RuntimePaths, ticket: str, seq: int, now: datetime, home: Any = None) -> int:
    """The scorecard of a run changed: its per-run cases, on cards and loose, are computed again. A card that loses a case has
    all its cases judged, so its claim is corrected. Returns the cases that were no longer true."""
    if not challenges.enabled(home):
        return 0
    with Session(engine) as s:
        cases = list(s.exec(select(ChallengeCaseRow).where(
            ChallengeCaseRow.run_ref == f"{ticket}/{seq}", col(ChallengeCaseRow.kind).in_(PER_RUN))).all())
    if not cases:
        return 0
    ctx = Ctx(engine, paths, home, now)
    total = 0
    by_card: dict[int | None, list[ChallengeCaseRow]] = {}
    for c in cases:
        by_card.setdefault(c.challenge_id, []).append(c)
    for card_id, mine in by_card.items():
        if card_id is None:
            total += _drop_loose(engine, judge(ctx, mine))
            continue
        if not challenges.recheckable(engine, challenges.get_challenge(engine, card_id)):
            continue
        if judge(ctx, mine):
            # judge every case of the card, as Accept does: the fresh drafts of the cases that stay correct the claim
            gone = judge(ctx, challenges.cases_of(engine, card_id))
            challenges.settle_cases(engine, card_id, gone, now, ctx.fresh)
            total += len(gone)
            try:
                challenger_tickets.refresh(engine, card_id)
            except Exception as exc:  # noqa: BLE001
                log.warning("ticket text of card %s could not be refreshed: %s", card_id, exc)
    return total


def clean_up(ctx: Ctx) -> tuple[int, int]:
    """Every open card of a rule is checked, `new` first, then `testing`, then `your_call`; then the loose cases of the last 30
    days. It opens no card. Returns (cards that closed, cards whose check failed): the caller marks the job done only on 0."""
    if not challenges.enabled(ctx.home):
        return 0, 0
    with Session(ctx.engine) as s:
        rows = list(s.exec(select(ChallengeRow).where(col(ChallengeRow.state).in_(ORDER)).order_by(col(ChallengeRow.id))).all())
    rows.sort(key=lambda r: (ORDER.index(r.state), r.id or 0))
    closed = failed = 0
    for r in rows:
        try:
            if challenges.recheckable(ctx.engine, r) and recheck_card(ctx, r.id or 0).status == "closed":
                closed += 1
        except Exception as exc:  # noqa: BLE001 - one card must not stop the rest
            failed += 1
            log.warning("clean-up: card %s could not be checked: %s", r.id, exc)
    since = (ctx.now - timedelta(days=LOOSE_DAYS)).isoformat()
    with Session(ctx.engine) as s:
        loose = [c for c in s.exec(select(ChallengeCaseRow).where(
            ChallengeCaseRow.challenge_id == None,  # noqa: E711 - SQL IS NULL
            ChallengeCaseRow.target != "owner")).all() if c.at >= since]
    try:
        _drop_loose(ctx.engine, judge(ctx, loose))
    except Exception as exc:  # noqa: BLE001
        failed += 1
        log.warning("clean-up: loose cases could not be checked: %s", exc)
    return closed, failed
