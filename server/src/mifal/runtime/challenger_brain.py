"""The Challenger's rules about the brain (docs/challenger.md, "Rules"): code only, no model.

Each rule reads what mifal already measures (brain impact, the `brain.json` of the step folders, the notes, the
environment problems, the re-learning items) and hands a `ChallengeDraft` to `challenges.open_challenge`, which checks
that the evidence exists and applies the card rule. Nothing here edits a note or a vault file. With the toggle
`mifal-1204-challenger` off, `run` does nothing.

Rule ids (from the catalogue): B1 fix the cause, B3 no effect, B4 misleading, B5 everywhere, B7 says it twice, B8 never
arrives, B10 weight, B11 a note merged without approval (one case of B1 per note: alone it never makes a card).

A case is a run that showed the finding, never a day that passed (#1276): B1, B3, B4 and B8 open one draft per run and
`challenges.open_once` counts a (kind, subject, run) once. B5, B7 and B10 measure many steps or two texts: one
measurement is a card, and while it is open a later pass only updates it (`challenges.open_measured`). One note gets at
most one waiting card: the first rule of `PRIORITY` that matches makes it, the others add their evidence to it.
"""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import Engine
from sqlmodel import Session, select

from .. import brain, brain_index, challenges, env_problems
from ..brain import Vault
from ..db import ChallengeRow, EnvOccurrence
from ..challenges import ChallengeDraft, OpenResult
from . import brain_impact, brain_recurring, challenger_proposals as proposals, challenger_tickets as tickets
from .manager import store
from .paths import BRAIN_JSON, RuntimePaths

log = logging.getLogger("mifal.challenger_brain")

B1_RESTATED = 3  # restatements of one note ...
B1_DAYS = 30  # ... within this many days
B1_ENV_MIN = 2  # occurrences of an environment problem the note covers, after the note was written ...
B1_ENV_DAYS = 14  # ... within this many days
B3_MIN = 10  # fix rounds that had the note, before "no effect" can be said (2 is chance: #1447)
B5_SHARE = 0.4  # delivered in this share of the steps ...
B5_DAYS = 7  # ... of this many days
B5_MIN_STEPS = 5  # a smaller sample says nothing
B7_JACCARD = 0.8  # two notes whose words overlap this much say the same
B7_MIN_WORDS = 8
B10_MAX_BYTES = 6000  # a prompt carries more brain than this, on average ...
B10_MIN_REASON_SHARE = 0.5  # ... and fewer than this share of the notes in it have a reason (`failure` or `paths`)
B11_DAYS = 1  # a note of an auto-merged kind written this recently
REASONS = ("failure", "paths")
PRIORITY = ("B4", "B3", "B8", "B1", "B7", "B5")  # the rule that makes the one card of a note, first to last
MEASURED = challenges.MEASURED  # one measurement is a card; an open card is updated, no case is added
_WORD = re.compile(r"\w{4,}", re.UNICODE)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _note(ref: str, fact: str) -> dict[str, str]:
    return {"type": "note", "ref": ref, "fact": fact}


def _run(ticket: str | int, seq: str | int, fact: str) -> dict[str, str]:
    return {"type": "run", "ref": f"{ticket}/{seq}", "fact": fact}


def _hash(*texts: str) -> str:
    return hashlib.sha1("\0".join(texts).encode("utf-8")).hexdigest()[:12]


def _draft(
    kind: str, subject: str, title: str, claim: str, evidence: list[dict[str, str]], proposal: dict[str, Any] | None = None,
    *, run_ref: str | None = None, measure: dict[str, Any] | None = None, linked_ticket: int | None = None,
) -> ChallengeDraft:
    """`proposal` is a dict of `challenger_proposals` (`proposal_kind`, `proposal_text`, `action`, `action_note`)."""
    p = proposal or {}
    return ChallengeDraft(
        target="brain", kind=kind, subject=subject, title=title, claim=claim, evidence=evidence,
        run_ref=run_ref if run_ref is not None else next((e["ref"] for e in evidence if e["type"] == "run"), ""),
        proposal_kind=p.get("proposal_kind", "none"), proposal_text=p.get("proposal_text", ""), action=p.get("action", ""),
        action_note=p.get("action_note", ""), measure=measure or {}, linked_ticket=linked_ticket,
    )


# ---- B3, B4, B8: from the brain impact measure ----------------------------------------------------------------


def _impact_drafts(
    engine: Engine, runtime_root: Path, vault: Vault, repo: str, known: set[str], now: datetime,
    days: int = brain_impact.TRIGGER_DAYS, tries: dict[str, int] | None = None,
) -> list[ChallengeDraft]:
    """B3, B4, B8 over the last `days` days. `tries` (when given) is filled with the fix rounds that had each note."""
    events = brain_impact.scan(runtime_root, vault, repo)
    since = now - timedelta(days=days)
    recent = [e for e in events if brain_impact._in_window(e, since, now)]  # noqa: SLF001
    out: list[ChallengeDraft] = []
    for nid in sorted({n for e in recent for n in e.warned} & known):
        short = nid.rsplit("/", 1)[-1]
        w = [e for e in recent if nid in e.with_note]
        m = [e for e in recent if nid in e.missed]
        if len(w) >= brain_impact.TRIGGER_MIN:
            claim = f"The failure the note warns about happened {len(w)} times in {days} days while the note was in the prompt."
            prop = proposals.rewrite(nid, f"{claim} Rewrite it so the warning is true, or retire it.")
            for e in w:  # one case per run
                out.append(_draft(
                    "B4", nid, f"Does {short} mislead?", claim,
                    [_note(nid, "warns about a failure that still happened with it in the prompt"), _run(e.ticket, e.run, f"{e.check_step} failed with the note in the prompt")],
                    prop, run_ref=f"{e.ticket}/{e.run}",
                ))
        if len(m) >= brain_impact.TRIGGER_MIN:
            claim = f"The note warns about a failure that happened {len(m)} times in {days} days without the note in the prompt."
            prop = proposals.rewrite(nid, f"{claim} It lacks the paths or the failure text that make the pack pick it: add them.")
            for e in m:
                out.append(_draft(
                    "B8", nid, f"Why does {short} not arrive?", claim,
                    [_note(nid, "matches the failure but was not in the Coder's prompt"), _run(e.ticket, e.run, f"{e.check_step} failed, note not delivered")],
                    prop, run_ref=f"{e.ticket}/{e.run}",
                ))
    counters = {r.note_id: r for r in brain_impact._counters(engine)}  # noqa: SLF001
    rows, baseline = brain_impact.impact(events, counters, now, window_days=days)
    base = baseline["fixed"] / baseline["total"] if baseline["total"] else 0.0
    for row in rows:
        nid, after = row["id"], row["fixed_after"]
        if tries is not None:
            tries[nid] = after["m"]
        if nid not in known or after["m"] < B3_MIN or after["n"] / after["m"] > base:
            continue
        claim = f"The failure was fixed in {after['n']} of {after['m']} fix rounds that had the note; the rate without a warning is {base:.0%}."
        prop = proposals.rewrite(nid, f"{claim} It changes nothing: rewrite it, or retire it.")
        for e in (e for e in recent if nid in e.fix_had and nid in e.warned and e.fixed is not None):
            out.append(_draft(
                "B3", nid, f"Does {nid.rsplit('/', 1)[-1]} change anything?", claim,
                [_note(nid, "in the prompt of the fix round, and the fix rate is not above the baseline"), _run(e.ticket, e.run, f"{e.check_step}: {'fixed' if e.fixed else 'not fixed'} after the note")],
                prop, run_ref=f"{e.ticket}/{e.run}",
            ))
    return out


# ---- B5, B10: from the brain.json files -----------------------------------------------------------------------


def _brain_json_steps(runtime_root: Path, since: datetime) -> list[tuple[str, list[str], dict[str, Any]]]:
    """[(step ref `ticket/seq/step`, injected note ids, brain.json)] of the steps since `since`."""
    out: list[tuple[str, list[str], dict[str, Any]]] = []
    if not runtime_root.is_dir():
        return out
    for p in sorted(runtime_root.glob("*/runs/*/steps/*/" + BRAIN_JSON)):
        try:
            if datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc) < since:
                continue
        except OSError:
            continue
        data = brain_impact._read_json(p)  # noqa: SLF001
        if not isinstance(data, dict):
            continue
        ref = f"{p.parents[4].name}/{p.parents[2].name}/{p.parent.name}"
        out.append((ref, [n for n in data.get("injected") or [] if isinstance(n, str)], data))
    return out


def _everywhere_drafts(
    steps: list[tuple[str, list[str], dict[str, Any]]], known: set[str], bodies: dict[str, str],
) -> list[ChallengeDraft]:
    if len(steps) < B5_MIN_STEPS:
        return []
    where: dict[str, list[str]] = {}
    for ref, inj, _data in steps:
        for nid in set(inj):
            where.setdefault(nid, []).append(ref)
    out = []
    for nid, refs in sorted(where.items()):
        share = len(refs) / len(steps)
        if nid not in known or share < B5_SHARE:
            continue
        claim = f"The note was delivered in {share:.0%} of {len(steps)} steps in {B5_DAYS} days."
        out.append(_draft(
            "B5", nid, f"Should {nid.rsplit('/', 1)[-1]} go everywhere?", claim,
            [_note(nid, f"delivered in {len(refs)} of {len(steps)} steps"), *({"type": "step", "ref": r, "fact": "the note was in the prompt"} for r in refs[-3:])],
            proposals.rewrite(nid, f"{claim} Narrow its paths or failure text, so it arrives where it helps."),
            run_ref=f"measure:B5:{nid}", measure={"hash": _hash(bodies.get(nid, "")), "share": round(share, 4)},
        ))
    return out


def _weight_drafts(steps: list[tuple[str, list[str], dict[str, Any]]], sizes: dict[str, int]) -> list[ChallengeDraft]:
    if len(steps) < B5_MIN_STEPS:
        return []
    total = injected = reasoned = 0
    for _ref, inj, data in steps:
        total += int(data["bytes"]) if isinstance(data.get("bytes"), int) else sum(sizes.get(n, 0) for n in inj)
        reasons = data.get("reasons") if isinstance(data.get("reasons"), dict) else {}
        injected += len(inj)
        reasoned += sum(1 for n in inj if reasons.get(n) in REASONS)
    avg = round(total / len(steps))
    share = reasoned / injected if injected else 1.0
    if avg <= B10_MAX_BYTES or share >= B10_MIN_REASON_SHARE:
        return []
    claim = (
        f"A prompt carries {avg} bytes of brain on average ({len(steps)} steps in {B5_DAYS} days); only {share:.0%} of the "
        "notes in it have a reason (failure or paths)."
    )
    recent = [ref for ref, _i, _d in steps[-3:]]
    return [_draft(
        "B10", "brain", "Is the brain too heavy for what it earns?", claim,
        [{"type": "step", "ref": ref, "fact": "brain.json of a step in the sample"} for ref in recent],
        proposals.ticket(
            "Lower the filler the brain puts in prompts", claim, recent,
            f"the average brain in a prompt is under {B10_MAX_BYTES} bytes, or at least {B10_MIN_REASON_SHARE:.0%} of its notes have a reason.",
        ),
        run_ref="measure:B10:brain", measure={"bytes": avg, "share": round(share, 4)},
    )]


# ---- B7: two notes that say the same --------------------------------------------------------------------------


def _words(text: str) -> frozenset[str]:
    return frozenset(w.lower() for w in _WORD.findall(text))


def _twice_drafts(notes: list[dict[str, Any]]) -> list[ChallengeDraft]:
    size = {n["id"]: len(n["body"].encode("utf-8")) for n in notes}
    text = {n["id"]: n["body"] for n in notes}
    sets = [(n["id"], _words(n["body"])) for n in notes]
    sets = [(i, w) for i, w in sets if len(w) >= B7_MIN_WORDS]
    out = []
    for a in range(len(sets)):
        for b in range(a + 1, len(sets)):
            (ia, wa), (ib, wb) = sets[a], sets[b]
            sim = len(wa & wb) / len(wa | wb)
            if sim < B7_JACCARD:
                continue
            first, second = sorted((ia, ib))
            claim = f"The text of the two notes overlaps {sim:.0%}."
            short, other = (first, second) if (size[first], first) <= (size[second], second) else (second, first)
            out.append(_draft(
                "B7", f"pair:{first}|{second}", "Do two notes say the same thing?", claim,
                [_note(first, f"{sim:.0%} of its words are in {second}"), _note(second, f"{sim:.0%} of its words are in {first}")],
                proposals.rewrite(short, f"{claim} Rewrite this, the shorter one, so it only says what {other} does not."),
                run_ref=f"measure:B7:{first}|{second}",
                measure={"hash": _hash(text[first], text[second]), "bytes": size[first] + size[second]},
            ))
    return out


# ---- B1, B11: fix the cause -----------------------------------------------------------------------------------


def _itemed(engine: Engine, vault: Vault, repo: str, now: datetime) -> set[str]:
    """The notes that already have an "Agents keep re-learning" item (#1041): the challenge never raises a second."""
    out = set()
    for r in brain_recurring.recurring(vault, repo, now):
        if r.note and store.get_problem(engine, r.key) is not None:
            out.add(r.ref)
    return out


def _restated_drafts(vault: Vault, repo: str, now: datetime, itemed: set[str], known: set[str]) -> list[ChallengeDraft]:
    out = []
    for r in brain_recurring.recurring(vault, repo, now):
        if not r.note or r.ref in itemed or r.ref not in known or len(r.sightings) < B1_RESTATED:
            continue
        runs = sorted({s.run for s in r.sightings if s.run})
        claim = f"The note was restated {len(r.sightings)} times in {brain_recurring.WINDOW_DAYS} days: the cause is still there."
        prop = proposals.ticket(
            f"Fix the cause behind {r.title}", f"{claim} Note: {r.ref}.", runs,
            "the cause is fixed in the repo, so agents no longer need to learn the note again.",
        )
        for run in runs:  # one case per run that showed it
            ticket, _, seq = run.partition("/")
            out.append(_draft(
                "B1", r.ref, f"Why do agents keep re-learning {r.title}?", claim,
                [_note(r.ref, f"restated or confirmed {len(r.sightings)} times in {brain_recurring.WINDOW_DAYS} days"), _run(ticket, seq, "agents learned the note again in this run")],
                prop, run_ref=run,
            ))
    return out


def _env_drafts(
    engine: Engine, vault: Vault, notes: list[brain_index.BrainNote], bodies: dict[str, str], itemed: set[str], now: datetime,
) -> list[ChallengeDraft]:
    kinds = [n for n in notes if n.kind in ("environment", "test-howto") and n.id in bodies and n.id not in itemed]
    if not kinds:
        return []
    since = now - timedelta(days=B1_ENV_DAYS)
    with Session(engine) as s:
        occs = [o for o in s.exec(select(EnvOccurrence)).all() if _aware(o.at) >= since]
    out = []
    for note in kinds:
        born = brain_impact._note_date(vault, note)  # noqa: SLF001
        lines = {env_problems.normalize(ln) for ln in bodies[note.id].splitlines() if ln.strip()}
        by_sig: dict[str, list[EnvOccurrence]] = {}
        for o in occs:
            if o.line and (born is None or _aware(o.at) >= born) and any(o.line in ln for ln in lines):
                by_sig.setdefault(o.signature, []).append(o)
        for sig, group in sorted(by_sig.items()):
            if len(group) < B1_ENV_MIN:
                continue
            number = env_problems.ticket_number(engine, sig)
            claim = f"The note covers a problem logged {len(group)} times in {B1_ENV_DAYS} days after it was written."
            if number:  # a fix ticket is open already: no second draft, the card links it
                prop = {"proposal_kind": "none", "proposal_text": f"The fix is ticket #{number}; nothing more to draft."}
            else:
                prop = proposals.ticket(
                    f"Fix the cause of the problem in {note.title or note.id}",
                    f"{claim} Failure text: `{group[-1].line[:120]}`. Note: {note.id}.",
                    sorted({f"{o.ticket}/{o.run_seq}" for o in group}),
                    "the problem no longer happens, so the note is not needed.",
                )
            for o in group:  # one case per run
                ev = [_note(note.id, "covers an environment problem that was logged again" + (f" (fix ticket #{number})" if number else "")),
                      _run(o.ticket, o.run_seq, f"the problem `{o.line[:80]}` happened again")]
                out.append(_draft(
                    "B1", note.id, f"Why does the problem in {note.title or note.id} keep coming back?", claim, ev, prop,
                    run_ref=f"{o.ticket}/{o.run_seq}", linked_ticket=number or None,
                ))
    return out


def _unapproved_drafts(vault: Vault, notes: list[brain_index.BrainNote], itemed: set[str], now: datetime) -> list[ChallengeDraft]:
    """B11: a note of a kind that merges without approval, written in the last day: one case, never a card."""
    floor = (now - timedelta(days=B11_DAYS)).date()
    out = []
    for note in notes:
        if note.kind not in brain.AUTO_KINDS or note.id in itemed:
            continue
        born = brain_impact._note_date(vault, note)  # noqa: SLF001
        if born is None or born.date() < floor:
            continue
        out.append(_draft(  # B11: one case per note (its run_ref is the note), so alone it never makes a card
            "B1", note.id, f"Is {note.title or note.id} still true?",
            f"The note ({note.kind}) was merged without approval: check that it is true, and whether the cause can be fixed.",
            [_note(note.id, f"merged without approval, kind {note.kind}")], run_ref=f"note:{note.id}",
        ))
    return out


# ---- the pass -------------------------------------------------------------------------------------------------


def run(
    engine: Engine, paths: RuntimePaths, vault: Vault, repo: str, now: datetime, *, home: Any = None,
) -> list[OpenResult]:
    """One pass of every brain rule. Off (the toggle `mifal-1204-challenger`): nothing runs. A rule that fails is logged
    and the others still run."""
    if not challenges.enabled(home):
        return []
    now = _aware(now)
    try:  # a pass that opens nothing still gives back the place of a card whose note is queued (#1279)
        challenges.step_back_queued(engine, now)
    except Exception as exc:  # noqa: BLE001 - the rules below do not depend on it
        log.warning("challenger brain rules: waiting cards could not step back: %s", exc)
    try:
        cands = brain_index.pack_candidates(vault, repo)
        notes = brain_index.list_notes(vault, repo)
    except Exception as exc:  # noqa: BLE001 - no index: nothing to judge
        log.info("challenger brain rules: no notes: %s", exc)
        return []
    known = {n["id"] for n in cands}
    bodies = {n["id"]: n["body"] for n in cands}
    sizes = {i: len(b.encode("utf-8")) for i, b in bodies.items()}
    root = paths.root
    steps = _brain_json_steps(root, now - timedelta(days=B5_DAYS))
    itemed: set[str] = set()
    try:
        itemed = _itemed(engine, vault, repo, now)
    except Exception as exc:  # noqa: BLE001
        log.warning("challenger brain rules: re-learning items unreadable: %s", exc)
    try:  # the open "Fix the cause:" environment tickets get linked to their notes (#1218)
        from .. import challenger_followthrough

        challenger_followthrough.link_env(engine, now, notes, bodies, home=home)
    except Exception as exc:  # noqa: BLE001 - the rules below do not need the links
        log.warning("challenger brain rules: env tickets could not be linked: %s", exc)
    rules: list[Callable[[], list[ChallengeDraft]]] = [
        lambda: _impact_drafts(engine, root, vault, repo, known, now),
        lambda: _everywhere_drafts(steps, known, bodies),
        lambda: _weight_drafts(steps, sizes),
        lambda: _twice_drafts(cands),
        lambda: _restated_drafts(vault, repo, now, itemed, known),
        lambda: _env_drafts(engine, vault, notes, bodies, itemed, now),
        lambda: _unapproved_drafts(vault, notes, itemed, now),
    ]
    drafts: list[ChallengeDraft] = []
    for rule in rules:
        try:
            drafts.extend(rule())
        except Exception as exc:  # noqa: BLE001 - one rule failing must not stop the rest
            log.warning("challenger brain rule failed: %s", exc)
    drafts.sort(key=lambda d: PRIORITY.index(d.kind) if d.kind in PRIORITY else len(PRIORITY))  # stable: B10, B11 last
    results: list[OpenResult] = []
    for d in drafts:
        if challenges.active_ruling(engine, f"{d.kind}:{d.subject}") is not None:
            continue  # the owner ruled on this pattern
        try:
            if _joined_other(engine, d, now):
                continue  # another rule's card of this note has it as evidence
            if d.kind in MEASURED:
                res = challenges.open_measured(engine, paths, d, now, who="rule", home=home, note_exists=known.__contains__)
            else:
                res = challenges.open_once(engine, paths, d, now, who="rule", home=home, note_exists=known.__contains__)
            if res is not None:
                results.append(res)
                if res.challenge_id is not None and d.kind in tickets.RUN_ONLY:  # a ticket lists all the runs of its card
                    try:
                        tickets.refresh(engine, res.challenge_id)
                    except Exception as exc:  # noqa: BLE001 - the card is made; its text is the draft's
                        log.warning("challenger brain rules: ticket text of card %s could not be refreshed: %s", res.challenge_id, exc)
        except challenges.ChallengerOff:
            break
    return results


def _joined_other(engine: Engine, d: ChallengeDraft, now: datetime) -> bool:
    """One note gets at most one waiting card from the rules: when an open card of the rules of another (kind, subject)
    already names the draft's note, the draft is added to it as evidence and opens nothing. True when it was."""
    from .. import challenger_actions  # lazy: it imports the runtime package

    notes = {e["ref"] for e in d.evidence if e.get("type") == "note"}
    if not notes or d.run_ref.startswith("note:"):  # B11 is a note on the scorecard, never evidence of a card
        return False
    with Session(engine) as s:
        cards = s.exec(select(ChallengeRow).where(
            ChallengeRow.target == "brain", ChallengeRow.state != "closed", ChallengeRow.source == "rule")).all()
        mine = next((c for c in sorted(cards, key=lambda c: c.id or 0)
                     if (c.kind, c.subject) != (d.kind, d.subject) and any(challenger_actions._names(c, n) for n in notes)), None)  # noqa: SLF001
        target = mine.id if mine is not None else None
    if target is None:
        return False
    challenges.add_evidence(engine, target, d.evidence, now, "rule", f"{d.kind}: {d.claim}")
    return True
