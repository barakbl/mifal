"""The Challenger's challenges, accept, dismiss and rulings (#1208, docs/challenger.md). Every route answers 404
`reason: feature_off` while the toggle `mifal-1204-challenger` is off."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request

from .. import challenge_budget, challenge_effects, challenger_actions, challenger_cost, challenger_followthrough, challenger_texts, challenges, regression
from ..runtime import challenger_look, challenger_recheck, challenger_requests
from ..home import load_global_settings
from ..db import ChallengeFollowupRow, ChallengeRow, RulingRow
from ..schemas import (
    ChallengeActionRequest, ChallengeActionResult, ChallengeActions, ChallengeUndoResult, Challenge, ChallengeBudget, ChallengeCase, ChallengeDetail, ChallengeDismissRequest, ChallengeDropped, ChallengeEvent, ChallengeLastLook, ChallengeLookRequest, ChallengeLookResult, ChallengeMarker, ChallengeRequestAnswer, ChallengeRequestAnswered, ChallengeTicketRequest, ChallengerScore, Regression, RegressionAnswer, RegressionChangeRequest, Ruling,
)
from .deps import ApiError, ctx_of, resolve_ctx
from ..runtime.paths import RuntimePaths
from . import brain_routes
from .manager_routes import person_of

router = APIRouter(prefix="/api/repos/{repo}/challenges", dependencies=[Depends(resolve_ctx)])


def _gate(request: Request) -> None:
    if not challenges.enabled(ctx_of(request).project.home):
        raise ApiError(404, f"error: the Challenger is off. next: turn on {challenges.TOGGLE} on the Toggles page", "feature_off")


log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _refused(exc: challenges.ChallengeError) -> ApiError:
    return ApiError(exc.status, exc.message, "claim_gone" if isinstance(exc, challenges.ClaimGone) else "challenge_refused")


def _recheck_ctx(ctx, now: datetime) -> challenger_recheck.Ctx:
    """What a check of a card reads (#1447): the repo's runs and, for the brain rules, its vault (loaded only when one is needed)."""
    def brain_of():
        repo = brain_routes.repo_name(ctx)
        return (brain_routes.vault_of(ctx), repo) if repo else None

    return challenger_recheck.Ctx(ctx.engine, RuntimePaths(ctx.project), ctx.project.home, now, brain_of)


def _titles(ctx, rows: list[ChallengeRow]) -> dict[str, str]:
    """The titles of the notes that cards name (#1281), read once for a request and only when a card needs one. A broken or
    missing index gives `{}`: the text then uses the note's id as a plain title, never a path."""
    if not any(challenger_texts.names_a_note(r) for r in rows):
        return {}
    repo = brain_routes.repo_name(ctx)
    try:
        vault = brain_routes.vault_of(ctx)
    except Exception:  # noqa: BLE001 - the texts do not depend on the vault
        return {}
    return challenger_texts.note_titles(vault, repo)


def _challenge(row: ChallengeRow, follow: ChallengeFollowupRow | None = None, titles: dict[str, str] | None = None) -> dict:
    return {
        "plain": challenger_texts.plain_of(row, titles),
        "linked_note": follow.note_id or None if follow is not None else None,
        "followup": {"ticket": follow.ticket, "merged_at": follow.merged_at, "result": follow.result} if follow is not None else None,
        "id": row.id, "target": row.target, "kind": row.kind, "subject": row.subject, "pattern_key": row.pattern_key,
        "title": challenger_texts.shown_title(row, titles), "claim": row.claim, "evidence": json.loads(row.evidence_json or "[]"),
        "evidence_level": row.evidence_level, "proposal_kind": row.proposal_kind, "proposal_text": row.proposal_text,
        "action": row.action, "action_note": row.action_note, "trade": row.trade, "ugly": row.ugly, "cost_amount": row.cost_amount, "cost_unit": row.cost_unit,
        "state": row.state, "outcome": row.outcome, "linked_ticket": row.linked_ticket,
        "linked_fact_checks": json.loads(row.linked_fact_checks_json or "[]"),
        "created_at": row.created_at, "updated_at": row.updated_at,
    }


def _full(engine, row: ChallengeRow, home=None, titles: dict[str, str] | None = None, est: challenger_cost.Estimates | None = None,
          facts: dict[int, dict] | None = None) -> dict:
    """The card, with its follow-through link (#1218), its expected effect when it was applied (#1219) and its cost estimate
    (#1289; `est` is shared by the cards of one request so the estimate is computed once)."""
    follow = challenger_followthrough.for_challenge(engine, row.id or 0, home)
    est = est or challenger_cost.Estimates(engine, _now())
    facts = facts if facts is not None else challenges.card_facts(engine, [row])  # a list passes the facts of all its cards
    return {**_challenge(row, follow, titles), **facts.get(row.id or 0, {}), "effect": challenge_effects.effect_dict(challenge_effects.get(engine, row.id or 0)),
            "cost_estimate": challenger_cost.view(row, est)}


def _ruling(row: RulingRow) -> Ruling:
    return Ruling.model_validate(row, from_attributes=True)


@router.get("", response_model=list[Challenge])
def list_(request: Request, target: str | None = None, state: str | None = None) -> list[Challenge]:
    """Newest first; `?target=` and `?state=` narrow the list."""
    _gate(request)
    try:
        rows = challenges.list_challenges(ctx_of(request).engine, target, state)
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc
    ctx = ctx_of(request)
    titles = _titles(ctx, rows)
    est = challenger_cost.Estimates(ctx.engine, _now())
    facts = challenges.card_facts(ctx.engine, rows)
    return [Challenge.model_validate(_full(ctx.engine, r, ctx.project.home, titles, est, facts)) for r in rows]


# the fixed paths come before `/{challenge_id}`


@router.get("/rulings", response_model=list[Ruling])
def rulings(request: Request, all: Annotated[bool, Query()] = False) -> list[Ruling]:  # noqa: A002
    """The rulings in force; `?all=true` adds the revoked ones."""
    _gate(request)
    engine = ctx_of(request).engine
    rows = challenges.list_rulings(engine, all)
    now = challenges.cases_now(engine, rows)
    return [_ruling(r).model_copy(update={"cases_now": now.get(r.id or 0)}) for r in rows]


@router.post("/rulings/{ruling_id}/revoke", response_model=Ruling)
def revoke(ruling_id: int, request: Request) -> Ruling:
    """Take a ruling back: the pattern may be raised again. 404 unknown; 409 already revoked."""
    _gate(request)
    try:
        return _ruling(challenges.revoke_ruling(ctx_of(request).engine, ruling_id, _now(), person_of(request)))
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc


@router.get("/budget", response_model=ChallengeBudget)
def budget(request: Request) -> ChallengeBudget:
    """The meter: the weekly cap, spent this week (booked + held), by kind, by challenge, the past 8 weeks, and why
    paid work is blocked at the cap."""
    _gate(request)
    ctx = ctx_of(request)
    cfg = load_global_settings(ctx.project.home).challenger
    return ChallengeBudget.model_validate(challenge_budget.status(ctx.engine, cfg.weekly_cap_usd, _now(), cfg.model))


@router.get("/markers", response_model=list[ChallengeMarker])
def markers(request: Request, days: Annotated[int, Query(ge=1, le=3650)] = 90) -> list[ChallengeMarker]:
    """Applied challenges with their date and title, oldest first: the lines on the dashboard graphs (#1219)."""
    _gate(request)
    since = _now() - timedelta(days=days)
    return [ChallengeMarker.model_validate(m) for m in challenge_effects.markers(ctx_of(request).engine, since)]


@router.get("/score", response_model=ChallengerScore)
def score(request: Request, days: Annotated[int, Query(ge=1, le=365)] = 30) -> ChallengerScore:
    """The Challenger's own record: opened, proven, not proven, accepted, dismissed, own actions, undone and the hit rate."""
    _gate(request)
    return ChallengerScore.model_validate(challenge_effects.score(ctx_of(request).engine, days, _now()))


@router.get("/dropped", response_model=ChallengeDropped)
def dropped(request: Request) -> ChallengeDropped:
    """This week's challenges dropped because a reference of their evidence does not exist (#1312 D25), with title and reason."""
    _gate(request)
    rows = challenges.dropped_since(ctx_of(request).engine, challenge_budget.week_start(_now()))
    return ChallengeDropped(dropped=len(rows), items=[{"at": r.at, "title": r.title, "reason": r.reason} for r in rows[:20]])


@router.get("/last-look", response_model=ChallengeLastLook | None)
def last_look(request: Request) -> ChallengeLastLook | None:
    """The newest saved look at a run (run, time, outcome, reason, cost), or null when no look was ever saved."""
    _gate(request)
    ctx = ctx_of(request)
    if ctx.runtime is None:
        return None
    found = challenger_look.last_look(ctx.runtime)
    return ChallengeLastLook.model_validate(found) if found else None


@router.get("/regressions/{number}", response_model=Regression)
def regression_of(number: int, request: Request) -> Regression:
    """#1215: the merged ticket that caused bug `number`: the answer so far, the candidates (free), the guess, why the
    guess is missing (the weekly cap) and the events. 404 for an unknown ticket."""
    _gate(request)
    ctx = ctx_of(request)
    ports = ctx.runtime.ports if ctx.runtime is not None else None
    try:
        return Regression.model_validate(regression.view(ctx.engine, ports, number, _now()))
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc


@router.post("/regressions/{number}/confirm", response_model=RegressionAnswer)
def regression_confirm(number: int, request: Request) -> RegressionAnswer:
    """The owner takes the guess as the cause. 409 when there is no guess."""
    _gate(request)
    ctx = ctx_of(request)
    try:
        return RegressionAnswer.model_validate(regression.confirm(ctx.engine, number, _now(), person_of(request), ctx.bus))
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc


@router.post("/regressions/{number}/change", response_model=RegressionAnswer)
def regression_change(number: int, body: RegressionChangeRequest, request: Request) -> RegressionAnswer:
    """The owner names another ticket as the cause. 422 unless it is a candidate or a closed ticket of the repo."""
    _gate(request)
    ctx = ctx_of(request)
    try:
        return RegressionAnswer.model_validate(regression.change(ctx.engine, number, body.ticket, _now(), person_of(request), ctx.bus))
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc


@router.post("/regressions/{number}/not-regression", response_model=RegressionAnswer)
def regression_none(number: int, request: Request) -> RegressionAnswer:
    """The owner says no merged ticket caused it (`caused_by` 0)."""
    _gate(request)
    ctx = ctx_of(request)
    try:
        return RegressionAnswer.model_validate(regression.not_regression(ctx.engine, number, _now(), person_of(request), ctx.bus))
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc


@router.get("/actions", response_model=ChallengeActions)
def actions(request: Request, days: Annotated[int | None, Query(ge=1, le=90)] = None) -> ChallengeActions:
    """#1217: the Challenger's own actions this week, the count and the limit (`own_actions_per_week`). `days` lists the
    actions of the last `days` days instead (#1203); `count` stays this week's."""
    _gate(request)
    ctx = ctx_of(request)
    return ChallengeActions.model_validate(challenger_actions.list_actions(ctx.engine, ctx.project.home, _now(), days))


@router.post("/actions", response_model=ChallengeActionResult)
async def take_action(body: ChallengeActionRequest, request: Request) -> ChallengeActionResult:
    """Retire a note, turn its filler off or on, or queue it for a rewrite. 422 below evidence level 2; 404 unknown note;
    409 when it would change nothing. Past the weekly limit nothing changes and a `your_call` card carries it (`taken: false`)."""
    _gate(request)
    ctx = ctx_of(request)
    repo = brain_routes.repo_name(ctx)
    if repo is None:
        raise ApiError(409, "error: this repo has no brain name yet. next: open the Knowledge page once", "challenge_refused")
    try:
        out = await asyncio.to_thread(
            challenger_actions.take, ctx.engine, RuntimePaths(ctx.project), brain_routes.vault_of(ctx), repo,
            ctx.project.home, body.action, body.note, body.why, _now(), body.challenge_id,
        )
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc
    return ChallengeActionResult.model_validate(out)


@router.post("/actions/{event_id}/undo", response_model=ChallengeUndoResult)
async def undo_action(event_id: int, request: Request) -> ChallengeUndoResult:
    """Take an action back. 404 unknown; 409 when it was undone already or the note changed since (the reason is in the error)."""
    _gate(request)
    ctx = ctx_of(request)
    try:
        out = await asyncio.to_thread(
            challenger_actions.undo, ctx.engine, brain_routes.vault_of(ctx), event_id, _now(), person_of(request), ctx.project.home,
        )
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc
    return ChallengeUndoResult.model_validate(out)


@router.post("/look", response_model=ChallengeLookResult)
async def look(body: ChallengeLookRequest, request: Request) -> ChallengeLookResult:
    """A paid look at a finished run, or at the run of a card ("Look closer"). 404 unknown run or card; 409 the run has not
    finished; 422 a card with no run evidence; 429 the weekly cap is used up (`budget_cap`, and the card says so)."""
    _gate(request)
    ctx = ctx_of(request)
    if ctx.runtime is None:
        raise ApiError(503, "error: the runtime is disabled. next: start mifal serve with the runtime on", "runtime_off")
    run = body.run
    if body.challenge_id is not None:
        try:
            row = challenges.get_challenge(ctx.engine, body.challenge_id)
        except challenges.ChallengeError as exc:
            raise _refused(exc) from exc
        run = next((e["ref"] for e in json.loads(row.evidence_json or "[]") if e.get("type") == "run"), None)
        if run is None:
            raise ApiError(422, f"error: challenge {row.id} has no run in its evidence. next: ask for a look at a run: {{\"run\": \"12/1\"}}", "challenge_refused")
    try:
        return await challenger_look.look(ctx.runtime, run or "", ctx.runtime.manager_clock(), body.challenge_id, body.question, body.subject)
    except challenge_budget.BudgetRefused as exc:
        raise ApiError(429, exc.message, challenge_budget.BLOCKED) from exc
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc


def _standing(ctx: Any, row: Any) -> dict[str, Any] | None:
    """#1312 D17: the number now for an applied card whose effect is still pending. One measurement, for the open drawer only.
    A broken read is "no data", never a made-up number."""
    eff = challenge_effects.get(ctx.engine, row.id or 0)
    if eff is None or eff.status != "pending" or eff.undone_at:
        return None
    try:
        value, n = challenge_effects.measure(ctx, eff.metric, row.kind, datetime.fromisoformat(eff.applied_at), _now())
    except Exception:  # noqa: BLE001 - the drawer must open; the follow-through block says "no data yet"
        log.exception("no standing for challenge %s", row.id)
        value, n = None, 0
    return {"value": value, "n": n, "since": eff.applied_at}


@router.get("/{challenge_id}", response_model=ChallengeDetail)
def one(challenge_id: int, request: Request) -> ChallengeDetail:
    """One challenge with its events and cases. 404 unknown."""
    _gate(request)
    engine = ctx_of(request).engine
    try:
        row = challenges.get_challenge(engine, challenge_id)
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc
    events = [
        ChallengeEvent(
            id=e.id or 0, at=e.at, kind=e.kind, from_state=e.from_state, to_state=e.to_state, who=e.who, why=e.why,
            data=json.loads(e.data_json or "{}"),
        )
        for e in challenges.events_of(engine, challenge_id)
    ]
    cases = [ChallengeCase(id=c.id or 0, run_ref=c.run_ref, cost_usd=c.cost_usd, at=c.at)
             for c in challenges.cases_of(engine, challenge_id)]
    return ChallengeDetail.model_validate(
        {**_full(engine, row, ctx_of(request).project.home, _titles(ctx_of(request), [row])), "events": events, "cases": cases,
         "standing": _standing(ctx_of(request), row),
         "requests": challenger_requests.requests_of(engine, challenge_id),
         "second_look_pending": challenger_requests.second_pending(engine, challenge_id)})


def _refuse_agent(request: Request) -> None:
    """Only a person answers. The CLI marks a call made inside a mifal agent (`MIFAL_AGENT=1`) with this header; a caller that
    leaves it out cannot be told apart from a person (the same as accept and dismiss, docs/challenger.md)."""
    if request.headers.get("x-mifal-agent") == "1":
        raise ApiError(403, "error: a mifal agent cannot answer a request. next: ask the person to answer it", "agent_refused")


@router.post("/{challenge_id}/requests/{request_id}/answer", response_model=ChallengeRequestAnswered)
async def answer_request(challenge_id: int, request_id: int, body: ChallengeRequestAnswer, request: Request) -> ChallengeRequestAnswered:
    """#1264: the owner allows or denies one request of a look (a web page or more budget). Once: 409 the second time. After
    the last open request is answered, and when at least one was allowed, one second look runs and updates the card; when
    all were denied nothing runs. 404 unknown; 429 the weekly cap is used up (the card says so)."""
    _gate(request)
    _refuse_agent(request)
    ctx = ctx_of(request)
    if ctx.runtime is None:
        raise ApiError(503, "error: the runtime is disabled. next: start mifal serve with the runtime on", "runtime_off")
    try:
        return await challenger_requests.answer(
            ctx.runtime, challenge_id, request_id, body.answer == "allow", person_of(request), ctx.runtime.manager_clock())
    except challenge_budget.BudgetRefused as exc:
        raise ApiError(429, exc.message, challenge_budget.BLOCKED) from exc
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc


@router.post("/{challenge_id}/second-look", response_model=ChallengeLookResult)
async def retry_second_look(challenge_id: int, request: Request) -> ChallengeLookResult:
    """#1264: run the second look again when the first try was refused (the weekly cap) or failed; the requests stay allowed.
    409 when a request is still open, nothing was allowed or the look ran already; 429 the cap is used up."""
    _gate(request)
    _refuse_agent(request)
    ctx = ctx_of(request)
    if ctx.runtime is None:
        raise ApiError(503, "error: the runtime is disabled. next: start mifal serve with the runtime on", "runtime_off")
    try:
        return await challenger_requests.retry_second(ctx.runtime, challenge_id, person_of(request), ctx.runtime.manager_clock())
    except challenge_budget.BudgetRefused as exc:
        raise ApiError(429, exc.message, challenge_budget.BLOCKED) from exc
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc


_ACCEPT_LOCK = threading.Lock()  # "Do it" twice (a double click) runs the action once: the second finds the card applied


@router.post("/{challenge_id}/accept", response_model=Challenge)
def accept(challenge_id: int, request: Request) -> Challenge:
    """Take the proposal: `your_call` -> `applied`. A card that proposes an own action (#1276, "Do it") runs the action first:
    the owner's yes replaces evidence level 2 and is not counted against `own_actions_per_week`; when the action is refused
    nothing changes and the card stays in `your_call` with the reason. 404 unknown; 409 in any other state or a refused action."""
    _gate(request)
    ctx = ctx_of(request)
    now = _now()
    try:
        with _ACCEPT_LOCK:
            challenger_recheck.before_accept(_recheck_ctx(ctx, now), challenge_id)  # a claim that no longer holds creates nothing
            card = challenges.get_challenge(ctx.engine, challenge_id)
            effect = None
            estimate = "{}"
            did_action = False
            if card.state == "your_call" and card.target != "owner":  # "Agree" on an owner card records the answer and nothing else (#1281)
                effect = challenge_effects.new_effect(card, now, challenge_effects.baseline_of(ctx, card, now))
                estimate = challenger_cost.stamp(challenger_cost.Estimates(ctx.engine, now).for_card(card), now)
                if card.proposal_kind == "own_action" and card.action:
                    _do_action(ctx, card, now)
                    did_action = True
            try:
                row = challenges.accept(ctx.engine, challenge_id, now, person_of(request), effect, estimate)
            except Exception:
                if did_action:  # the card did not move: take the action back so the owner can try again
                    for event_id in challenger_actions.open_actions_of(ctx.engine, challenge_id):
                        challenger_actions.undo(ctx.engine, brain_routes.vault_of(ctx), event_id, now, person_of(request), ctx.project.home)
                raise
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc
    return Challenge.model_validate(_full(ctx.engine, row, ctx.project.home, _titles(ctx, [row])))


@router.post("/{challenge_id}/check", response_model=Challenge)
def check(challenge_id: int, request: Request) -> Challenge:
    """#1447: compute the cases of an unanswered card of a rule again and return the fresh card (the page calls it before it
    creates the GitHub issue). A card of a look or about the owner comes back unchanged. 404 unknown; 409 when the card is
    closed (`challenge_refused`) or the claim no longer holds and it closed itself (`claim_gone`)."""
    _gate(request)
    ctx = ctx_of(request)
    try:
        with _ACCEPT_LOCK:
            card = challenges.get_challenge(ctx.engine, challenge_id)
            if card.state == "closed":
                raise challenges.refusal(409, f"challenge {challenge_id} is closed", f"mifal challenger show {challenge_id}")
            challenger_recheck.before_accept(_recheck_ctx(ctx, _now()), challenge_id)
            row = challenges.get_challenge(ctx.engine, challenge_id)
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc
    return Challenge.model_validate(_full(ctx.engine, row, ctx.project.home, _titles(ctx, [row])))


def _do_action(ctx, card: ChallengeRow, now: datetime) -> None:
    """Run the own action of a card for the owner. ChallengeError (409 / 404 / 422) when it is refused; nothing is written then."""
    repo = brain_routes.repo_name(ctx)
    if repo is None:
        raise challenges.refusal(409, "this repo has no brain name yet", "open the Knowledge page once")
    challenger_actions.take(
        ctx.engine, RuntimePaths(ctx.project), brain_routes.vault_of(ctx), repo, ctx.project.home, card.action, card.action_note,
        card.claim or card.title, now, card.id, by_owner=True,
    )


@router.post("/{challenge_id}/undo", response_model=Challenge)
def undo(challenge_id: int, request: Request) -> Challenge:
    """Take an applied change back: records the Undo, takes the Inbox offer away and scores it. When the change was an own
    action (#1217) it is reversed first (`challenger_actions.undo`), and the Undo is refused with the same 409 when the note
    changed since: nothing is recorded then. 404 when nothing was applied; 409 when already undone."""
    _gate(request)
    ctx = ctx_of(request)
    engine = ctx.engine
    try:
        reversed_any = False
        for event_id in challenger_actions.open_actions_of(engine, challenge_id):
            challenger_actions.undo(engine, brain_routes.vault_of(ctx), event_id, _now(), person_of(request), ctx.project.home)
            reversed_any = True
        try:
            challenge_effects.undo(engine, challenge_id, _now(), person_of(request))
        except challenges.ChallengeError as exc:
            if not (reversed_any and exc.status == 404):  # an action without an expected effect has nothing more to record
                raise
        row = challenges.get_challenge(engine, challenge_id)
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc
    return Challenge.model_validate(_full(engine, row, ctx.project.home, _titles(ctx, [row])))


@router.post("/{challenge_id}/ticket", response_model=Challenge)
def ticket(challenge_id: int, body: ChallengeTicketRequest, request: Request) -> Challenge:
    """#1218: the owner created a ticket from this card. Links card, ticket and, when the card names one, its note and fact check (a link without a note retires nothing); a card in `your_call` moves
    to `applied`. When the ticket's PR merges its fact check runs. 404 unknown; 409 closed; 422 a bad ticket number."""
    _gate(request)
    ctx = ctx_of(request)
    try:
        card = challenges.get_challenge(ctx.engine, challenge_id)
        if card.state == "closed":
            raise challenges.refusal(409, f"challenge {challenge_id} is closed", f"mifal challenger show {challenge_id}")
        if card.target == "brain" and card.kind == "B1":
            note = card.subject
        else:
            note = next((e["ref"] for e in json.loads(card.evidence_json or "[]") if e.get("type") == "note"), "")
        linked = challenger_followthrough.link(
            ctx.engine, _now(), ticket=body.ticket, note_id=note, source="card", challenge_id=challenge_id,
            home=ctx.project.home,
        )
        if linked is not None and linked.challenge_id != challenge_id:  # a link never changes hands: nothing would settle this card
            raise challenges.refusal(
                409, f"ticket #{body.ticket} is already linked to challenge {linked.challenge_id}",
                f"mifal challenger show {linked.challenge_id}",
            )
        if card.state == "your_call":  # the same effect as the accept route, so the card has its deadline and its Undo
            now = _now()
            effect = challenge_effects.new_effect(card, now, challenge_effects.baseline_of(ctx, card, now))
            estimate = challenger_cost.stamp(challenger_cost.Estimates(ctx.engine, now).for_card(card), now)
            challenges.accept(ctx.engine, challenge_id, now, person_of(request), effect, estimate)
        row = challenges.get_challenge(ctx.engine, challenge_id)
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc
    return Challenge.model_validate(_full(ctx.engine, row, ctx.project.home, _titles(ctx, [row])))


@router.post("/{challenge_id}/dismiss", response_model=Challenge)
def dismiss(challenge_id: int, body: ChallengeDismissRequest, request: Request) -> Challenge:
    """Close it as dismissed. 422 without a reason; an owner card also makes a ruling; 409 when it cannot be dismissed."""
    _gate(request)
    try:
        row = challenges.dismiss(ctx_of(request).engine, challenge_id, _now(), person_of(request), body.reason)
    except challenges.ChallengeError as exc:
        raise _refused(exc) from exc
    return Challenge.model_validate(_full(ctx_of(request).engine, row, ctx_of(request).project.home, _titles(ctx_of(request), [row])))
