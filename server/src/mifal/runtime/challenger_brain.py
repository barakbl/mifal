"""The Challenger's rules about the brain (docs/challenger.md, "Rules"): code only, no model.

Each rule reads what mifal already measures (brain impact, the `brain.json` of the step folders, the notes, the
environment problems, the re-learning items) and hands a `ChallengeDraft` to `challenges.open_challenge`, which checks
that the evidence exists and applies the card rule. Nothing here edits a note or a vault file. With the toggle
`mifal-1204-challenger` off, `run` does nothing.

Rule ids (from the catalogue): B1 fix the cause (also B11, a note merged without approval), B3 no effect, B4 misleading,
B5 everywhere, B7 says it twice, B8 never arrives, B10 weight.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import Engine
from sqlmodel import Session, select

from .. import brain, brain_index, challenges, env_problems
from ..brain import Vault
from ..db import EnvOccurrence
from ..challenges import ChallengeDraft, OpenResult
from . import brain_impact, brain_recurring
from .manager import store
from .paths import BRAIN_JSON, RuntimePaths

log = logging.getLogger("mifal.challenger_brain")

B1_RESTATED = 3  # restatements of one note ...
B1_DAYS = 30  # ... within this many days
B1_ENV_MIN = 2  # occurrences of an environment problem the note covers, after the note was written ...
B1_ENV_DAYS = 14  # ... within this many days
B3_MIN = 2  # fix rounds that had the note, before "no effect" can be said
B5_SHARE = 0.4  # delivered in this share of the steps ...
B5_DAYS = 7  # ... of this many days
B5_MIN_STEPS = 5  # a smaller sample says nothing
B7_JACCARD = 0.8  # two notes whose words overlap this much say the same
B7_MIN_WORDS = 8
B10_MAX_BYTES = 6000  # a prompt carries more brain than this, on average ...
B10_MIN_REASON_SHARE = 0.5  # ... and fewer than this share of the notes in it have a reason (`failure` or `paths`)
B11_DAYS = 1  # a note of an auto-merged kind written this recently
REASONS = ("failure", "paths")
_WORD = re.compile(r"\w{4,}", re.UNICODE)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _note(ref: str, fact: str) -> dict[str, str]:
    return {"type": "note", "ref": ref, "fact": fact}


def _run(ticket: str | int, seq: str | int, fact: str) -> dict[str, str]:
    return {"type": "run", "ref": f"{ticket}/{seq}", "fact": fact}


def _draft(kind: str, subject: str, title: str, claim: str, evidence: list[dict[str, str]], proposal: str = "") -> ChallengeDraft:
    return ChallengeDraft(
        target="brain", kind=kind, subject=subject, title=title, claim=claim, evidence=evidence,
        run_ref=next((e["ref"] for e in evidence if e["type"] == "run"), ""), proposal_kind="none", proposal_text=proposal,
    )


# ---- B3, B4, B8: from the brain impact measure ----------------------------------------------------------------


def _impact_drafts(engine: Engine, runtime_root: Path, vault: Vault, repo: str, known: set[str], now: datetime) -> list[ChallengeDraft]:
    events = brain_impact.scan(runtime_root, vault, repo)
    since = now - timedelta(days=brain_impact.TRIGGER_DAYS)
    recent = [e for e in events if brain_impact._in_window(e, since, now)]  # noqa: SLF001
    out: list[ChallengeDraft] = []
    for nid in sorted({n for e in recent for n in e.warned} & known):
        w = [e for e in recent if nid in e.with_note]
        m = [e for e in recent if nid in e.missed]
        if len(w) >= brain_impact.TRIGGER_MIN:
            out.append(_draft(
                "B4", nid, f"Does {nid.rsplit('/', 1)[-1]} mislead?",
                f"The failure the note warns about happened {len(w)} times in {brain_impact.TRIGGER_DAYS} days while the note was in the prompt.",
                [_note(nid, "warns about a failure that still happened with it in the prompt"), *(_run(e.ticket, e.run, f"{e.check_step} failed with the note in the prompt") for e in w[-3:])],
                "Rewrite the note so the warning is true, or retire it.",
            ))
        if len(m) >= brain_impact.TRIGGER_MIN:
            out.append(_draft(
                "B8", nid, f"Why does {nid.rsplit('/', 1)[-1]} not arrive?",
                f"The note warns about a failure that happened {len(m)} times in {brain_impact.TRIGGER_DAYS} days without the note in the prompt.",
                [_note(nid, "matches the failure but was not in the Coder's prompt"), *(_run(e.ticket, e.run, f"{e.check_step} failed, note not delivered") for e in m[-3:])],
                "Give the note the paths or the failure text that make the pack pick it.",
            ))
    counters = {r.note_id: r for r in brain_impact._counters(engine)}  # noqa: SLF001
    rows, baseline = brain_impact.impact(events, counters, now, window_days=brain_impact.TRIGGER_DAYS)
    base = baseline["fixed"] / baseline["total"] if baseline["total"] else 0.0
    for row in rows:
        nid, after = row["id"], row["fixed_after"]
        if nid not in known or after["m"] < B3_MIN or after["n"] / after["m"] > base:
            continue
        runs = [e for e in recent if nid in e.fix_had and e.fixed is not None]
        out.append(_draft(
            "B3", nid, f"Does {nid.rsplit('/', 1)[-1]} change anything?",
            f"The failure was fixed in {after['n']} of {after['m']} fix rounds that had the note; the rate without a warning is {base:.0%}.",
            [_note(nid, "in the prompt of the fix round, and the fix rate is not above the baseline"), *(_run(e.ticket, e.run, f"{e.check_step}: {'fixed' if e.fixed else 'not fixed'} after the note") for e in runs[-3:])],
            "Rewrite the note or retire it.",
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


def _everywhere_drafts(steps: list[tuple[str, list[str], dict[str, Any]]], known: set[str]) -> list[ChallengeDraft]:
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
        out.append(_draft(
            "B5", nid, f"Should {nid.rsplit('/', 1)[-1]} go everywhere?",
            f"The note was delivered in {share:.0%} of {len(steps)} steps in {B5_DAYS} days.",
            [_note(nid, f"delivered in {len(refs)} of {len(steps)} steps"), *({"type": "step", "ref": r, "fact": "the note was in the prompt"} for r in refs[-3:])],
            "Narrow its paths or failure text, or fold it into the repo's CLAUDE.md.",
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
    return [_draft(
        "B10", "brain", "Is the brain too heavy for what it earns?",
        f"A prompt carries {avg} bytes of brain on average ({len(steps)} steps in {B5_DAYS} days); only {share:.0%} of the notes in it have a reason (failure or paths).",
        [{"type": "step", "ref": ref, "fact": "brain.json of a step in the sample"} for ref, _i, _d in steps[-3:]],
        "Lower the brain budget, or drop the notes that come in as filler.",
    )]


# ---- B7: two notes that say the same --------------------------------------------------------------------------


def _words(text: str) -> frozenset[str]:
    return frozenset(w.lower() for w in _WORD.findall(text))


def _twice_drafts(notes: list[dict[str, Any]]) -> list[ChallengeDraft]:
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
            out.append(_draft(
                "B7", f"pair:{first}|{second}", "Do two notes say the same thing?",
                f"The text of the two notes overlaps {sim:.0%}.",
                [_note(first, f"{sim:.0%} of its words are in {second}"), _note(second, f"{sim:.0%} of its words are in {first}")],
                "Merge the two notes into one.",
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
        runs = [s.run for s in r.sightings if s.run]
        evidence = [_note(r.ref, f"restated or confirmed {len(r.sightings)} times in {brain_recurring.WINDOW_DAYS} days")]
        for run in runs[-3:]:
            ticket, _, seq = run.partition("/")
            evidence.append(_run(ticket, seq, "agents learned the note again in this run"))
        out.append(_draft(
            "B1", r.ref, f"Why do agents keep re-learning {r.title}?",
            f"The note was restated {len(r.sightings)} times in {brain_recurring.WINDOW_DAYS} days: the cause is still there.",
            evidence, "Fix the cause in the repo, so the note is not needed.",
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
            ev = [_note(note.id, "covers an environment problem that was logged again")]
            for o in group[-3:]:
                ev.append(_run(o.ticket, o.run_seq, f"the problem `{o.line[:80]}` happened again"))
            if number:
                ev[0]["fact"] += f" (fix ticket #{number})"
            out.append(_draft(
                "B1", note.id, f"Why does the problem in {note.title or note.id} keep coming back?",
                f"The note covers a problem logged {len(group)} times in {B1_ENV_DAYS} days after it was written.",
                ev, "Fix the cause" + (f" (ticket #{number})" if number else "") + ", so the note is not needed.",
            ))
    return out


def _unapproved_drafts(vault: Vault, notes: list[brain_index.BrainNote], itemed: set[str], now: datetime) -> list[ChallengeDraft]:
    """B11: a note of a kind that merges without approval, written in the last day, opens a B1 check."""
    floor = (now - timedelta(days=B11_DAYS)).date()
    out = []
    for note in notes:
        if note.kind not in brain.AUTO_KINDS or note.id in itemed:
            continue
        born = brain_impact._note_date(vault, note)  # noqa: SLF001
        if born is None or born.date() < floor:
            continue
        out.append(_draft(
            "B1", note.id, f"Is {note.title or note.id} still true?",
            f"The note ({note.kind}) was merged without approval: check that it is true, and whether the cause can be fixed.",
            [_note(note.id, f"merged without approval, kind {note.kind}")], "Check the note, then fix the cause if there is one.",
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
        lambda: _everywhere_drafts(steps, known),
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
    results: list[OpenResult] = []
    for d in drafts:
        if challenges.active_ruling(engine, f"{d.kind}:{d.subject}") is not None:
            continue  # the owner ruled on this pattern
        results.append(challenges.open_challenge(engine, paths, d, now, who="rule", home=home, note_exists=known.__contains__))
    return results
