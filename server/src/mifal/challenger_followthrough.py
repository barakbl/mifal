"""Follow-through (#1218, docs/challenger.md, "Follow-through"): a 'fix the cause' ticket is linked to its note and its fact
check; when the ticket's PR merges the check runs, and the note is retired (the own action of #1217) or the card goes back
to the owner.

No FastAPI and no clock of its own: every writer takes `now`. Everything is behind the toggle `mifal-1204-challenger`:
off, nothing is linked, queued or settled, and nothing is read."""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session, col, select

from . import brain, challenger_actions, challenges, env_problems
from .brain import Vault
from .db import ChallengeEffectRow, ChallengeFollowupRow, ChallengeRow, EnvOccurrence, EnvProblemTicket, FactCheckRow, RunRow
from .home import load_global_settings
from .runtime.paths import RuntimePaths
from .runtime.states import ACTIVE

log = logging.getLogger("mifal.challenger_followthrough")

SOURCES = ("card", "env", "relearn")
MAX_TRIES = 3  # runs of the check that end in an error or a timeout before the follow-through gives up
NOT_FIXED = "the fix did not change the fact"
EVIDENCE_TAIL = 600

#: one settle at a time: the retire, the card and `settled_at` are one step
_LOCK = threading.Lock()


def _iso(at: datetime) -> str:
    return at.isoformat()


def _when(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ---- the links -----------------------------------------------------------------------------------


def link(
    engine: Engine, now: datetime, *, ticket: int, note_id: str, source: str, challenge_id: int | None = None,
    fact_check_id: int | None = None, home: Any = None,
) -> ChallengeFollowupRow | None:
    """Link a ticket to its note (and its card and fact check). Idempotent: a second call fills what is missing and never
    changes what is set. None while the toggle is off. ChallengeError 422 for a bad ticket or source."""
    if not challenges.enabled(home):
        return None
    if ticket < 1:
        raise challenges.refusal(422, "bad ticket number", "use a ticket number")
    if source not in SOURCES:
        raise challenges.refusal(422, f"unknown source {source!r}", f"use one of {', '.join(SOURCES)}")
    with Session(engine) as s:
        if fact_check_id is not None and s.get(FactCheckRow, fact_check_id) is None:
            raise challenges.refusal(404, f"the fact check {fact_check_id} does not exist", "use the id of a fact check")
        row = s.get(ChallengeFollowupRow, ticket)
        if row is None:
            row = ChallengeFollowupRow(ticket=ticket, source=source, linked_at=_iso(now))
        if not row.note_id and note_id:
            row.note_id = note_id
        if row.challenge_id is None and challenge_id is not None:
            row.challenge_id = challenge_id
        if row.fact_check_id is None and fact_check_id is not None:
            row.fact_check_id = fact_check_id
        s.add(row)
        if row.challenge_id is not None:
            card = s.get(ChallengeRow, row.challenge_id)
            if card is not None:
                card.linked_ticket = ticket
                checks = json.loads(card.linked_fact_checks_json or "[]")
                check = _check_in(s, row)
                if check is not None and str(check.id) not in checks:
                    checks.append(str(check.id))
                    card.linked_fact_checks_json = json.dumps(checks)
                s.add(card)
        s.commit()
        s.refresh(row)
        return row


def _check_in(s: Session, row: ChallengeFollowupRow) -> FactCheckRow | None:
    """The check that settles a link: the explicit one, else the newest check of the note, else the card's own."""
    if row.fact_check_id is not None:
        return s.get(FactCheckRow, row.fact_check_id)
    if row.note_id:
        found = s.exec(select(FactCheckRow).where(
            FactCheckRow.subject_kind == "note", FactCheckRow.subject == row.note_id,
        ).order_by(col(FactCheckRow.id).desc())).first()
        if found is not None:
            return found
    if row.challenge_id is not None:
        return s.exec(select(FactCheckRow).where(
            FactCheckRow.subject_kind == "challenge", FactCheckRow.subject == str(row.challenge_id),
        ).order_by(col(FactCheckRow.id).desc())).first()
    return None


def for_ticket(engine: Engine, ticket: int, home: Any = None) -> ChallengeFollowupRow | None:
    if not challenges.enabled(home):
        return None
    with Session(engine) as s:
        return s.get(ChallengeFollowupRow, ticket)


def for_challenge(engine: Engine, challenge_id: int, home: Any = None) -> ChallengeFollowupRow | None:
    """The newest link of a card."""
    if not challenges.enabled(home):
        return None
    with Session(engine) as s:
        return s.exec(select(ChallengeFollowupRow).where(ChallengeFollowupRow.challenge_id == challenge_id)
                      .order_by(col(ChallengeFollowupRow.linked_at).desc())).first()


def link_env(
    engine: Engine, now: datetime, notes: list[Any], bodies: dict[str, str], *, home: Any = None,
) -> list[int]:
    """Link every open "Fix the cause:" environment ticket to the `environment` / `test-howto` note whose text holds the line
    of its occurrences. A signature that matches no note stays unlinked. Returns the tickets linked in this call."""
    if not challenges.enabled(home):
        return []
    kinds = sorted((n for n in notes if n.kind in ("environment", "test-howto") and n.id in bodies), key=lambda n: n.id)
    if not kinds:
        return []
    lines = {n.id: {env_problems.normalize(ln) for ln in bodies[n.id].splitlines() if ln.strip()} for n in kinds}
    linked: list[int] = []
    with Session(engine) as s:
        tickets = [t for t in s.exec(select(EnvProblemTicket)).all() if t.number and t.number > 0]
        occs = list(s.exec(select(EnvOccurrence)).all())
        known = {r.ticket for r in s.exec(select(ChallengeFollowupRow)).all()}
    for tk in tickets:
        if tk.number in known:
            continue
        mine = [o for o in occs if o.signature == tk.signature and o.line]
        best, best_n = None, 0
        for n in kinds:
            hits = sum(1 for o in mine if any(o.line in ln for ln in lines[n.id]))
            if hits > best_n:
                best, best_n = n, hits
        if best is None:
            continue
        if link(engine, now, ticket=tk.number, note_id=best.id, source="env", home=home) is not None:
            linked.append(tk.number)
    return linked


# ---- the merge -----------------------------------------------------------------------------------


def _mark_merged(s: Session, row: ChallengeFollowupRow, now: datetime) -> None:
    """Record the merge and ask for the check to run again (the caller commits)."""
    row.merged_at = _iso(now)
    s.add(row)
    check = _check_in(s, row)
    if check is not None:
        check.due_at = _iso(now)
        s.add(check)


def store_real_costs(engine: Engine) -> list[int]:
    """#1289: for every linked card without a real cost, whose ticket is closed (a run's PR merged or was closed) and has no
    run still going, store the sum of all the ticket's runs next to the estimate. The first value stays. Returns the tickets."""
    stored: list[int] = []
    with Session(engine) as s:
        for row in s.exec(select(ChallengeFollowupRow).where(col(ChallengeFollowupRow.challenge_id).is_not(None))).all():
            card = s.get(ChallengeRow, row.challenge_id)
            if card is None or card.real_cost_usd is not None:
                continue
            runs = s.exec(select(RunRow.status, RunRow.pr_state, RunRow.cost_usd).where(RunRow.ticket == str(row.ticket))).all()
            if not runs or any(st in ACTIVE for st, _, _ in runs) or not any(pr in ("merged", "closed") for _, pr, _ in runs):
                continue
            card.real_cost_usd = sum(float(c or 0.0) for _, _, c in runs)
            s.add(card)
            stored.append(row.ticket)
        s.commit()
    return stored


def catch_up(engine: Engine, now: datetime, home: Any = None) -> list[int]:
    """A ticket that merged before it was linked, or was merged by hand on GitHub, never went through `on_merged`: look at
    the run index (the sync keeps `pr_state`) for every link that is not settled and has no `merged_at`. Returns them."""
    if not challenges.enabled(home):
        return []
    found: list[int] = []
    with Session(engine) as s:
        for row in s.exec(select(ChallengeFollowupRow).where(
                col(ChallengeFollowupRow.merged_at).is_(None), col(ChallengeFollowupRow.settled_at).is_(None))).all():
            merged = s.exec(select(RunRow).where(RunRow.ticket == str(row.ticket), RunRow.pr_state == "merged")).first()
            if merged is not None:
                _mark_merged(s, row, now)  # the check runs again from now on, so it sees the fix
                found.append(row.ticket)
        s.commit()
    return found


def on_merged(engine: Engine, ticket: int, now: datetime, home: Any = None) -> bool:
    """Best effort, never raises: the PR of `ticket` merged. Records it and asks for its check to run in the next upkeep pass.
    True when the ticket is linked."""
    try:
        if not challenges.enabled(home):
            return False
        with Session(engine) as s:
            row = s.get(ChallengeFollowupRow, ticket)
            if row is None:
                return False
            if row.settled_at is None and row.merged_at is None:
                _mark_merged(s, row, now)
                s.commit()
            return True
    except Exception as exc:  # noqa: BLE001 - a merge never fails for this
        log.warning("follow-through: could not record the merge of #%s: %s", ticket, exc)
        return False


# ---- settling ------------------------------------------------------------------------------------


def _evidence(check: FactCheckRow) -> dict[str, Any]:
    return {"fact_check_id": check.id, "result": check.last_result, "at": check.last_at,
            "output": (check.last_output or "")[-EVIDENCE_TAIL:]}


def _close_worked(engine: Engine, challenge_id: int, now: datetime, why: str, evidence: dict[str, Any]) -> None:
    """Move the card to `closed` as `worked` along the allowed moves, with the check's result as evidence."""
    card = challenges.get_challenge(engine, challenge_id)
    if card.state == "closed":
        return
    steps = {"new": ("your_call", "applied"), "testing": ("your_call", "applied"), "your_call": ("applied",), "applied": ()}
    for to in steps[card.state]:
        challenges.transition(engine, challenge_id, to, now, who="challenger", why=why)
    challenges.add_event(engine, challenge_id, now, "followthrough_fixed", "challenger", why, data=evidence)
    challenges.transition(engine, challenge_id, "closed", now, who="challenger", why=why, outcome="worked")
    with Session(engine) as s:  # the fix settled it: the #1219 effect must not be measured later and contradict the card
        for eff in s.exec(select(ChallengeEffectRow).where(
                ChallengeEffectRow.challenge_id == challenge_id, ChallengeEffectRow.status == "pending")).all():
            eff.status = "worked"
            eff.checked_at = now.isoformat()
            s.add(eff)
        s.commit()


def _back_to_owner(engine: Engine, challenge_id: int, now: datetime, evidence: dict[str, Any]) -> None:
    card = challenges.get_challenge(engine, challenge_id)
    if card.state == "closed":
        return
    if card.state == "applied":
        challenges.send_back(engine, challenge_id, now, who="challenger", why=NOT_FIXED)
    elif card.state != "your_call":
        challenges.transition(engine, challenge_id, "your_call", now, who="challenger", why=NOT_FIXED)
    challenges.add_event(engine, challenge_id, now, "followthrough_not_fixed", "challenger", NOT_FIXED, data=evidence)


def _note_state(vault: Vault, repo: str, note_id: str) -> str:
    """`live`, `retired`, or `missing` (not there, or not a note of this repo). Same path rule as challenger_actions."""
    rel = note_id.removesuffix(".md") + ".md"
    if ".." in rel or not rel.startswith(f"repos/{repo}/"):
        return "missing"
    if (vault.path / rel).is_file():
        return "live"
    if brain.is_retired(rel):
        return "retired"
    folder = vault.path / "repos" / repo / brain.RETIRED_DIR  # a note retired earlier keeps `retired_from` in its header
    if folder.is_dir():
        for f in folder.glob("*.md"):
            try:
                meta, _ = brain.split_frontmatter(f.read_text(encoding="utf-8", errors="replace"))
            except OSError:
                continue
            if meta.get("retired_from") == rel:
                return "retired"
    return "missing"


def _no_note(engine: Engine, challenge_id: int | None, now: datetime, why: str) -> None:
    """The check flipped but there is no live note to retire: tell the owner on the card, never close it as worked."""
    if challenge_id is None:
        return
    card = challenges.get_challenge(engine, challenge_id)
    if card.state == "closed":
        return
    if card.state == "applied":
        challenges.send_back(engine, challenge_id, now, who="challenger", why=why)
    elif card.state != "your_call":
        challenges.transition(engine, challenge_id, "your_call", now, who="challenger", why=why)
    challenges.add_event(engine, challenge_id, now, "followthrough_error", "challenger", why, data={})


def _finish(engine: Engine, ticket: int, now: datetime, result: str, *, settle: bool = True) -> None:
    with Session(engine) as s:
        row = s.get(ChallengeFollowupRow, ticket)
        if row is None:
            return
        row.result = result
        if settle:
            row.settled_at = _iso(now)
        s.add(row)
        s.commit()


def _count_error(engine: Engine, ticket: int, check: FactCheckRow, now: datetime) -> str | None:
    """The check ended in an error or a timeout. A run counts once: ask for a new one and count the next run's result."""
    with Session(engine) as s:
        row = s.get(ChallengeFollowupRow, ticket)
        fresh = s.get(FactCheckRow, check.id)
        if row is None or fresh is None:
            return None
        if row.tried_at != check.last_at:  # a run we have not counted yet
            row.tries += 1
            row.tried_at = check.last_at
            row.result = "error"
            if row.tries >= MAX_TRIES:
                row.settled_at = _iso(now)
        if row.settled_at is None:
            fresh.due_at = _iso(now)  # the next upkeep pass runs it again
            s.add(fresh)
        s.add(row)
        s.commit()
        return "error" if row.settled_at else None


def _limit_reached(engine: Engine, home: Any, now: datetime) -> bool:
    return challenger_actions.week_count(engine, now) >= load_global_settings(home).challenger.own_actions_per_week


def settle(
    engine: Engine, paths: RuntimePaths, vault: Vault, repo: str, home: Any, now: datetime,
) -> list[dict[str, Any]]:
    """For every merged ticket not settled yet whose check ran after the merge: retire the note and close the card as
    `worked` (the check flipped), or send the card back to `your_call` (it still holds). A settled ticket is never
    touched again, so a note is never retired twice. Blocking: call it in a thread. `[{ticket, result}]` of what changed."""
    if not challenges.enabled(home):
        return []
    done: list[dict[str, Any]] = []
    with _LOCK:
        try:
            catch_up(engine, now, home)
        except Exception as exc:  # noqa: BLE001 - the next pass tries again
            log.warning("follow-through: could not look up merged tickets: %s", exc)
        try:
            store_real_costs(engine)
        except Exception as exc:  # noqa: BLE001 - the next pass tries again
            log.warning("follow-through: could not store the real cost of closed tickets: %s", exc)
        with Session(engine) as s:
            tickets = [r.ticket for r in s.exec(select(ChallengeFollowupRow).where(
                ChallengeFollowupRow.merged_at != None, ChallengeFollowupRow.settled_at == None,  # noqa: E711 - SQL IS NULL
            ).order_by(col(ChallengeFollowupRow.ticket))).all()]
        for ticket in tickets:
            try:
                result = _settle_one(engine, paths, vault, repo, home, now, ticket)
            except Exception as exc:  # noqa: BLE001 - one ticket must not stop the others; the next pass tries again
                log.warning("follow-through of #%s failed: %s", ticket, exc)
                _finish(engine, ticket, now, "error", settle=False)  # not a check run: no try is counted
                result = None
            if result:
                done.append({"ticket": ticket, "result": result})
    return done


def _settle_one(
    engine: Engine, paths: RuntimePaths, vault: Vault, repo: str, home: Any, now: datetime, ticket: int,
) -> str | None:
    with Session(engine) as s:
        row = s.get(ChallengeFollowupRow, ticket)
        if row is None or row.settled_at is not None:
            return None
        check = _check_in(s, row)
        if check is not None:
            s.expunge(check)
        s.expunge(row)
    cid0 = row.challenge_id
    if cid0 is not None:
        card0 = challenges.get_challenge(engine, cid0)
        if card0.state == "closed":  # the owner decided (dismissed it, ...): no action, whatever the check says
            result = card0.outcome or "closed"
            _finish(engine, ticket, now, result)
            return result
    if not row.note_id and row.merged_at is not None:  # a link without a note: nothing to retire, nothing failed
        _finish(engine, ticket, now, "no_note")
        return "no_note"
    merged = _when(row.merged_at)
    ran = _when(check.last_at) if check is not None else None
    if check is None or merged is None or ran is None or ran < merged:
        return None  # the check has not run since the merge
    ev = _evidence(check)
    cid = row.challenge_id
    if check.last_result == "holds":
        if cid is not None:
            _back_to_owner(engine, cid, now, ev)
        _finish(engine, ticket, now, "not_fixed")
        return "not_fixed"
    if check.last_result != "flipped":  # error | timeout: the check says nothing yet
        return _count_error(engine, ticket, check, now)
    if not row.note_id:
        _no_note(engine, cid, now, "the fact flipped, but this card has no note to retire")
        _finish(engine, ticket, now, "error")
        return "error"
    state = _note_state(vault, repo, row.note_id)
    if state == "missing":
        _no_note(engine, cid, now, f"the fact flipped, but there is no note {row.note_id} to retire")
        _finish(engine, ticket, now, "error")
        return "error"
    if row.result == "over_limit" and _limit_reached(engine, home, now):
        return None  # the owner decides on the card; try again when the week turns
    why = f"fix ticket #{ticket} merged; fact check {check.id} flipped"
    if state == "retired":  # retired by hand or by an earlier pass: no second action
        result, out = "already_retired", {"taken": True}
    else:
        result = "retired"
        try:
            out = challenger_actions.take(
                engine, paths, vault, repo, home, "retire_note", row.note_id, why, now, challenge_id=cid,
            )
        except challenges.ChallengeError as exc:
            if exc.status == 409:  # the librarian is busy: not a failed try, the next pass asks again
                log.info("follow-through of #%s waits: %s", ticket, exc)
                return None
            _no_note(engine, cid, now, f"the note could not be retired: {exc}")  # 404 / 422: the owner decides
            _finish(engine, ticket, now, "error")
            return "error"
    if not out.get("taken"):
        if cid is not None and challenges.get_challenge(engine, cid).state == "applied":  # the owner decides now
            challenges.send_back(engine, cid, now, who="challenger", why="past the weekly limit of own actions")
        _finish(engine, ticket, now, "over_limit", settle=False)
        return None
    if cid is not None:
        _close_worked(engine, cid, now, why, ev)
    _finish(engine, ticket, now, result)
    return result


__all__ = ["link", "link_env", "on_merged", "settle", "for_ticket", "for_challenge", "NOT_FIXED"]
