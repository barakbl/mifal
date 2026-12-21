"""The Challenger's own actions (#1217, docs/challenger.md, "Its own actions"): the easy-to-undo things it may do itself.

Retire a note, turn a note's filler off or on, queue a note for a librarian rewrite. Each needs evidence level 2 (a fact
check that flipped, or a card of that level), is one `own_action` challenge event with what Undo needs, an Inbox notice
and a count for the daily line, and is limited to `own_actions_per_week`: past it the action becomes a `your_call` card.
Undo is refused (409) when the note changed since. No FastAPI and no clock of its own: every writer takes `now`.
Everything is behind the toggle `mifal-1204-challenger`."""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from . import brain, brain_recheck, challenge_budget, challenges
from .brain import BrainError, Vault
from .challenges import ChallengeError, ChallengerOff, refusal
from .db import (
    BrainFillerOff, BrainFillerOverride, BrainRecheck, ChallengeEffectRow, ChallengeEventRow, ChallengeRow, FactCheckRow,
    FactCheckRunRow,
)
from .home import load_global_settings
from .runtime import brain_impact
from .runtime.paths import RuntimePaths
from .schemas.brain import BrainApproveRequest

log = logging.getLogger("mifal.challenger_actions")

#: one action at a time: the weekly count, the change and the event are one step (the API runs in threads)
_TAKE_LOCK = threading.Lock()

ACTIONS = ("retire_note", "filler_off", "filler_on", "queue_rewrite")
KIND = "own_action"
UNDONE = "own_action_undone"
OVER_LIMIT = "own_action_over_limit"
REASON = "challenger"  # the re-check reason of a queued rewrite
MIN_LEVEL = 2
INBOX_DAYS = 7

#: how the Inbox and the card say what was done
VERBS = {
    "retire_note": "retired a note",
    "filler_off": "turned a note's filler off",
    "filler_on": "turned a note's filler on",
    "queue_rewrite": "queued a note for a rewrite",
}


def _stamp(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()


def _when(value: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _data(row: ChallengeEventRow) -> dict[str, Any]:
    try:
        data = json.loads(row.data_json or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


# ---- evidence and the limit ----------------------------------------------------------------------


def _flipped(s: Session, check: FactCheckRow) -> bool:
    """A flip is a move from `holds` to `flipped` (docs/challenger.md): of the runs that said `holds` or `flipped`, the newest
    is `flipped` and an earlier one was `holds`. A script that was wrong from its first run is not a flip."""
    runs = s.exec(select(FactCheckRunRow).where(
        FactCheckRunRow.fact_check_id == check.id, col(FactCheckRunRow.result).in_(("holds", "flipped")),
    ).order_by(col(FactCheckRunRow.id))).all()
    if not runs or runs[-1].result != "flipped":
        return False
    return any(r.result == "holds" for r in runs[:-1])


def _names(card: ChallengeRow, note_id: str) -> bool:
    """The card is about this note: its subject or one of its evidence refs."""
    if card.subject == note_id:
        return True
    try:
        evidence = json.loads(card.evidence_json or "[]")
    except ValueError:
        return False
    return any(isinstance(e, dict) and e.get("ref") == note_id for e in evidence if isinstance(evidence, list))


def _finished_experiment(s: Session, card: ChallengeRow) -> bool:
    """The card's applied change was measured (#1219) and the window has ended: its effect is `worked` or `did_not_work`."""
    eff = s.exec(select(ChallengeEffectRow).where(ChallengeEffectRow.challenge_id == card.id)).first()
    return eff is not None and eff.status in ("worked", "did_not_work")


def level(engine: Engine, note_id: str, challenge_id: int | None = None) -> int:
    """The evidence level behind an action on `note_id`: 2 only when a fact check really flipped (see `_flipped`) or a
    finished experiment (a settled effect, #1219) of a card that names the note: a check of the note, or one of a card that names the note (its own, or one linked to it). The card's own `evidence_level` is not
    used: a paid look gives every card level 2 without a fact check. Code decides, not the agent."""
    with Session(engine) as s:
        checks = list(s.exec(select(FactCheckRow).where(
            FactCheckRow.subject_kind == "note", FactCheckRow.subject == note_id)).all())
        card = s.get(ChallengeRow, challenge_id) if challenge_id is not None else None
        if card is not None and _names(card, note_id):
            ids = {str(card.id)}
            try:
                linked = json.loads(card.linked_fact_checks_json or "[]")
            except ValueError:
                linked = []
            checks += s.exec(select(FactCheckRow).where(
                FactCheckRow.subject_kind == "challenge", FactCheckRow.subject.in_(ids))).all()  # type: ignore[attr-defined]
            for ref in linked if isinstance(linked, list) else []:
                if str(ref).isdigit() and (c := s.get(FactCheckRow, int(ref))) is not None:
                    checks.append(c)
        if card is not None and _names(card, note_id) and _finished_experiment(s, card):
            return 2
        return 2 if any(_flipped(s, c) for c in checks) else 1


def _week_events(engine: Engine, now: datetime, kind: str = KIND) -> list[ChallengeEventRow]:
    start, end = challenge_budget.week_start(now), challenge_budget.week_end(now)
    with Session(engine) as s:
        rows = s.exec(select(ChallengeEventRow).where(ChallengeEventRow.kind == kind).order_by(col(ChallengeEventRow.id))).all()
    return [r for r in rows if (at := _when(r.at)) is not None and start <= at < end]


def _by_owner(row: ChallengeEventRow) -> bool:
    return _data(row).get("by_owner") is True


def week_count(engine: Engine, now: datetime) -> int:
    """Actions the Challenger took itself this week (an undo gives nothing back). The owner's "Do it" is not counted."""
    return len([r for r in _week_events(engine, now) if not _by_owner(r)])


def open_actions_of(engine: Engine, challenge_id: int) -> list[int]:
    """The own actions taken for this card that were not undone, newest first."""
    undone = _undone_ids(engine)
    with Session(engine) as s:
        rows = s.exec(select(ChallengeEventRow).where(
            ChallengeEventRow.kind == KIND, ChallengeEventRow.challenge_id == challenge_id).order_by(col(ChallengeEventRow.id).desc())).all()
    return [r.id for r in rows if r.id is not None and r.id not in undone]


def _undone_ids(engine: Engine) -> set[int]:
    with Session(engine) as s:
        rows = s.exec(select(ChallengeEventRow).where(ChallengeEventRow.kind == UNDONE)).all()
    out: set[int] = set()
    for r in rows:
        ref = _data(r).get("event")
        if isinstance(ref, int):
            out.add(ref)
    return out


# ---- the note ------------------------------------------------------------------------------------


def _note_path(vault: Vault, repo: str, note_id: str) -> str:
    rel = note_id.removesuffix(".md") + ".md"
    if ".." in rel or not rel.startswith(f"repos/{repo}/") or brain.is_retired(rel) or not (vault.path / rel).is_file():
        raise refusal(404, f"there is no live note {note_id} in {repo}", "pick a note from the brain map")
    return rel


def _blob(vault: Vault, rel: str) -> str:
    """The sha of the note as merged on main ("" when it is not there)."""
    return vault.git("rev-parse", f"{brain.MAIN}:{rel}", check=False).strip()


def _title(vault: Vault, rel: str) -> str:
    try:
        _meta, text = brain.split_frontmatter((vault.path / rel).read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return rel
    return brain._title_of(text, rel)  # noqa: SLF001


# ---- taking an action ----------------------------------------------------------------------------


def take(
    engine: Engine, paths: RuntimePaths, vault: Vault, repo: str, home: Any, action: str, note_id: str, why: str,
    now: datetime, challenge_id: int | None = None, by_owner: bool = False,
) -> dict[str, Any]:
    """Do one action, or (past the weekly limit) turn it into a card. `{taken, event, card, ...}`. ChallengerOff while the
    toggle is off; ChallengeError 404 / 409 / 422 for a refusal, with nothing written. `by_owner` (#1276): the owner clicked
    "Do it" on the card: the owner's yes replaces evidence level 2, and the action is not counted against the weekly limit."""
    if not challenges.enabled(home):
        raise ChallengerOff(challenges.TOGGLE)
    if action not in ACTIONS:
        raise refusal(422, f"unknown action {action!r}", f"use one of {', '.join(ACTIONS)}")
    if not why.strip():
        raise refusal(422, "an action needs a reason", "say why, e.g. the claim that flipped")
    rel = _note_path(vault, repo, note_id)
    note_id = rel.removesuffix(".md")
    lvl = level(engine, note_id, challenge_id)
    if lvl < MIN_LEVEL and not by_owner:
        raise refusal(422, f"{note_id} has evidence level {lvl}, an own action needs level {MIN_LEVEL}",
                      "ask the owner with a card, or add a fact check that flips")
    _check_useful(engine, vault, repo, action, note_id, now)
    limit = load_global_settings(home).challenger.own_actions_per_week
    title = _title(vault, rel)
    with _TAKE_LOCK:
        if not by_owner and week_count(engine, now) >= limit:
            return _as_card(engine, paths, action, note_id, title, why, lvl, now, challenge_id, limit)
        undo = _perform(engine, vault, action, rel, note_id, why, now)
        undo["blob"] = _blob(vault, undo.get("retired", rel))
        data = {"action": action, "note": note_id, "title": title, "repo": repo, "why": why, "undo": undo,
                **({"by_owner": True} if by_owner else {})}
        with Session(engine) as s:
            ev = ChallengeEventRow(
                challenge_id=challenge_id or 0, at=challenges._iso(now), kind=KIND, who="owner" if by_owner else "challenger",  # noqa: SLF001
                why=why[:300], data_json=json.dumps(data, ensure_ascii=False),
            )
            s.add(ev)
            s.commit()
            s.refresh(ev)
    return {"taken": True, "event": ev.id, "card": challenge_id, "action": action, "note": note_id,
            "message": f"The Challenger {VERBS[action]}: {title}"}


def _check_useful(engine: Engine, vault: Vault, repo: str, action: str, note_id: str, now: datetime) -> None:
    """409 when the action would change nothing (not counted)."""
    if action in ("filler_off", "filler_on"):
        is_off = note_id in brain_impact.filler_off(engine, vault, repo, now)
        if action == "filler_off" and is_off:
            raise refusal(409, f"the filler of {note_id} is already off", "nothing to do")
        if action == "filler_on" and not is_off:
            raise refusal(409, f"the filler of {note_id} is not off", "nothing to do")
    elif action == "queue_rewrite" and note_id in brain_recheck.open_note_ids(engine):
        raise refusal(409, f"{note_id} already waits for a re-check", "nothing to do")


def _perform(engine: Engine, vault: Vault, action: str, rel: str, note_id: str, why: str, now: datetime) -> dict[str, Any]:
    if action == "retire_note":
        return _retire(vault, rel, why, now)
    if action == "queue_rewrite":
        with Session(engine) as s:
            row = BrainRecheck(
                note_id=note_id, reason=REASON, queued_at=now, evidence=json.dumps({"why": why}, ensure_ascii=False),
            )
            s.add(row)
            s.commit()
            s.refresh(row)
            return {"row": row.id, "queued_at": _stamp(row.queued_at)}
    prev_on, prev_off = _filler_rows(engine, note_id)
    if action == "filler_off":
        brain_impact.turn_filler_off(engine, note_id, now)
    else:
        brain_impact.turn_filler_on(engine, note_id, now)
    return {"prev_on": prev_on, "prev_off": prev_off, "now_on": _filler_rows(engine, note_id)[0],
            "now_off": _filler_rows(engine, note_id)[1]}


def _filler_rows(engine: Engine, note_id: str) -> tuple[str | None, str | None]:
    with Session(engine) as s:
        on, off = s.get(BrainFillerOverride, note_id), s.get(BrainFillerOff, note_id)
        return _stamp(on.on_at) if on else None, _stamp(off.off_at) if off else None


def _retire(vault: Vault, rel: str, why: str, now: datetime) -> dict[str, Any]:
    """The vault's normal path: the move waits in the pending worktree, then `approve` with `keep_rest` merges only this
    note (the retire is a deleted and an added note, approved together)."""
    fd = vault.try_run_lock()
    if fd is None:
        raise refusal(409, "the librarian is running in this vault", "try again when it is done")
    try:
        with vault.lock:
            main_before = vault.git("rev-parse", brain.MAIN).strip()
            wt = vault.ensure_pending()
            dst = brain_recheck.retire_note(vault, wt, rel, f"Challenger: {why}", now.date().isoformat(), by="challenger")
            vault.commit_pending(f"Challenger retires {rel}")
            vault.approve(
                BrainApproveRequest(accepted=[rel.removesuffix(".md"), dst.removesuffix(".md")]),
                brain._repo_of_path(rel), keep_rest=True,  # noqa: SLF001
            )
    except (BrainError, brain.NothingPending) as exc:
        raise refusal(409, f"the note could not be retired: {exc}", "look at the pending notes of the brain") from exc
    finally:
        vault.release_run_lock(fd)
    return {"path": rel, "retired": dst, "main_before": main_before}


def _as_card(
    engine: Engine, paths: RuntimePaths, action: str, note_id: str, title: str, why: str, lvl: int, now: datetime,
    challenge_id: int | None, limit: int,
) -> dict[str, Any]:
    """Past the limit the owner decides: the card carries the action as its proposal and waits in `your_call`."""
    text = f"{VERBS[action].capitalize()}: {title} ({note_id}). {why}"
    card: int | None = None
    if challenge_id is not None:
        with Session(engine) as s:
            row = s.get(ChallengeRow, challenge_id)
            if row is None:
                raise refusal(404, f"there is no challenge {challenge_id}", "mifal challenger list")
            # a card that already carries another proposal (or is closed) is never overwritten: a separate card is opened
            if row.state != "closed" and row.proposal_kind in ("none", KIND):
                row.proposal_kind, row.proposal_text, row.updated_at = KIND, text, challenges._iso(now)  # noqa: SLF001
                row.action, row.action_note = action, note_id
                s.add(row)
                s.commit()
                card = challenge_id
    if card is None:
        draft = challenges.ChallengeDraft(
            target="brain", kind=KIND, subject=f"{action}:{note_id}", title=f"The Challenger would like to: {VERBS[action]}",
            claim=why, evidence=[{"type": "note", "ref": note_id, "fact": why[:200]}], evidence_level=lvl,
            proposal_kind=KIND, proposal_text=text, action=action, action_note=note_id,
        )
        res = challenges.open_challenge(
            engine, paths, draft, now, who="challenger", home=paths.project.home, note_exists=lambda _n: True, force_card=True,
        )
        if res.challenge_id is None:
            raise refusal(409, f"the card could not be made: {res.reason}", "tell the owner")
        card = res.challenge_id
    with Session(engine) as s:
        state = s.get(ChallengeRow, card).state  # type: ignore[union-attr]
    moved = state == "your_call"
    if not moved:
        try:
            challenges.transition(engine, card, "your_call", now, who="challenger", why="past the weekly limit of own actions")
            moved = True
        except ChallengeError as exc:
            log.warning("card %s could not move to your_call: %s", card, exc.message)
    with Session(engine) as s:
        s.add(ChallengeEventRow(
            challenge_id=card, at=challenges._iso(now), kind=OVER_LIMIT, who="challenger",  # noqa: SLF001
            why=f"{limit} own actions this week already", data_json=json.dumps({"action": action, "note": note_id, "limit": limit}),
        ))
        s.commit()
    return {"taken": False, "event": None, "card": card, "action": action, "note": note_id,
            "moved": moved,
            "message": f"Past the limit of {limit} a week: the owner decides on card {card}"}


# ---- undo ----------------------------------------------------------------------------------------


def undo(engine: Engine, vault: Vault, event_id: int, now: datetime, who: str, home: Any = None) -> dict[str, Any]:
    """Take an action back. 404 unknown; 409 when it was undone already or the note changed since, with the reason."""
    if not challenges.enabled(home):
        raise ChallengerOff(challenges.TOGGLE)
    with Session(engine) as s:
        ev = s.get(ChallengeEventRow, event_id)
    if ev is None or ev.kind != KIND:
        raise refusal(404, f"there is no own action {event_id}", "GET /challenges/actions lists them")
    if event_id in _undone_ids(engine):
        raise refusal(409, f"action {event_id} was already undone", "nothing to do")
    data = _data(ev)
    action, note_id, rec = str(data.get("action")), str(data.get("note")), data.get("undo") or {}
    if action == "retire_note":
        _undo_retire(vault, rec)
    else:
        _undo_note_action(engine, vault, action, note_id, rec)
    with Session(engine) as s:
        s.add(ChallengeEventRow(
            challenge_id=ev.challenge_id, at=challenges._iso(now), kind=UNDONE, who=who,  # noqa: SLF001
            why=f"undid: {VERBS.get(action, action)}", data_json=json.dumps({"event": event_id, "action": action, "note": note_id}),
        ))
        s.commit()
    return {"undone": True, "event": event_id, "action": action, "note": note_id}


def _changed(what: str) -> ChallengeError:
    return refusal(409, f"undo refused: {what} since the action", "leave it as it is, or change it by hand")


def _undo_retire(vault: Vault, rec: dict[str, Any]) -> None:
    retired = str(rec.get("retired") or "")
    if not retired or _blob(vault, retired) != rec.get("blob"):
        raise _changed("the retired note was edited or moved")
    try:
        brain_recheck.restore(vault, retired.removesuffix(".md"))
    except (BrainError, brain.BrainNotFound) as exc:
        raise refusal(409, f"undo refused: {exc}", "move the note at its old path first") from exc


def _undo_note_action(engine: Engine, vault: Vault, action: str, note_id: str, rec: dict[str, Any]) -> None:
    rel = note_id + ".md"
    if _blob(vault, rel) != rec.get("blob"):
        raise _changed("the note was edited")
    if action == "queue_rewrite":
        with Session(engine) as s:
            row = s.get(BrainRecheck, int(rec.get("row") or 0))
            if row is None or row.done_at is not None:
                raise _changed("the librarian took the rewrite")
            if _stamp(row.queued_at) != rec.get("queued_at"):
                raise _changed("the queued rewrite was changed")
            s.delete(row)
            s.commit()
        return
    if action not in ("filler_off", "filler_on"):
        raise refusal(422, f"unknown action {action!r}", f"use one of {', '.join(ACTIONS)}")
    if _filler_rows(engine, note_id) != (rec.get("now_on"), rec.get("now_off")):
        raise _changed("the filler switch was changed")
    with Session(engine) as s:
        for table, key, old in ((BrainFillerOverride, "on_at", rec.get("prev_on")), (BrainFillerOff, "off_at", rec.get("prev_off"))):
            row = s.get(table, note_id)
            if old is None:
                if row is not None:
                    s.delete(row)
            else:
                row = row or table(note_id=note_id)
                setattr(row, key, datetime.fromisoformat(old))
                s.add(row)
        s.commit()


# ---- reads ---------------------------------------------------------------------------------------


def _view(ev: ChallengeEventRow, undone: set[int]) -> dict[str, Any]:
    d = _data(ev)
    return {
        "id": ev.id or 0, "at": ev.at, "action": str(d.get("action") or ""), "note": str(d.get("note") or ""),
        "title": str(d.get("title") or ""), "why": ev.why, "challenge_id": ev.challenge_id or None,
        "undone": (ev.id or 0) in undone, "undoable": (ev.id or 0) not in undone,
        "undo_until": (at + timedelta(days=INBOX_DAYS)).isoformat() if (at := _when(ev.at)) is not None else None,
    }


def list_actions(engine: Engine, home: Any, now: datetime, days: int | None = None) -> dict[str, Any]:
    """This week's actions, newest first, with the count (this week's) and the limit. `days` lists the actions of the last
    `days` days instead (the Knowledge page's "retired by the Challenger")."""
    undone = _undone_ids(engine)
    rows = [r for r in _week_events(engine, now) if not _by_owner(r)]
    shown = _week_events(engine, now)
    if days is not None:
        since = now - timedelta(days=days)
        with Session(engine) as s:
            shown = [r for r in s.exec(select(ChallengeEventRow).where(ChallengeEventRow.kind == KIND).order_by(col(ChallengeEventRow.id))).all()
                     if (at := _when(r.at)) is not None and at >= since]
    return {
        "count": len(rows), "limit": load_global_settings(home).challenger.own_actions_per_week,
        "actions": [_view(r, undone) for r in reversed(shown)],
    }


def inbox_actions(engine: Engine, now: datetime) -> list[dict[str, Any]]:
    """The actions of the last 7 days that were not undone (the Inbox notices), oldest first."""
    since = now - timedelta(days=INBOX_DAYS)
    undone = _undone_ids(engine)
    with Session(engine) as s:
        rows = s.exec(select(ChallengeEventRow).where(ChallengeEventRow.kind == KIND).order_by(col(ChallengeEventRow.id))).all()
    return [_view(r, undone) for r in rows if (at := _when(r.at)) is not None and at >= since and (r.id or 0) not in undone]


def verb(action: str) -> str:
    return VERBS.get(action, "did something")


__all__ = ["ACTIONS", "KIND", "UNDONE", "level", "take", "undo", "list_actions", "inbox_actions", "week_count", "verb"]
