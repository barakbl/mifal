"""Surprise me (#1147): `estimate`, `suggest` (one round: the proposer, then the critic), and what the person does with a card:
`take` (Idea, or Idea + run) and `reject` (Not this: a Closed idea). Runs only when asked; the card ids are `r<round>-<n>`."""

from __future__ import annotations

import asyncio
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi import Path as PathParam
from sqlmodel import Session

from .. import brain_index, idea_triage, ideas, surprise
from ..hub import RepoContext
from ..runtime.ports import GitHubError
from ..schemas import (
    CreateIssueRequest, IdeaTriageTicket, SurpriseBoard, SurpriseCard, SurpriseEstimate, SurpriseReject, SurpriseRejected,
    SurpriseRound, SurpriseSuggest, SurpriseTake, SurpriseTaken, SurpriseTicket,
)
from . import brain_routes, idea_routes, workflow_routes
from .deps import ApiError, CreatedNotPlaced, ctx_of, resolve_ctx

log = logging.getLogger("mifal.api")
router = APIRouter(prefix="/api/repos/{repo}/surprise", dependencies=[Depends(resolve_ctx)])

CardParam = Annotated[str, PathParam(pattern=r"^r[0-9]{1,6}-[0-9]{1,2}$")]
_round_locks: dict[str, asyncio.Lock] = {}
_card_locks: dict[tuple[str, str], asyncio.Lock] = {}


def _runtime(ctx: RepoContext):
    if ctx.runtime is None:
        raise ApiError(409, "error: the runtime is off, so nothing can be proposed. next: start `mifal serve` with the runtime on", "runtime_off")
    return ctx.runtime


def _refused(e: surprise.SurpriseError) -> ApiError:
    return ApiError(e.status, e.detail, e.reason, **e.extra)


def _brain_notes(ctx: RepoContext) -> list[tuple[str, str]]:
    """`(id, title)` of the repo's brain notes; none when there is no vault yet."""
    try:
        vault = brain_routes.vault_of(ctx)
        if not (vault.path / ".git").exists():
            return []
        return [(n.id, n.title) for n in brain_index.list_notes(vault, brain_routes.repo_name(ctx))]
    except (OSError, ValueError) as exc:
        log.warning("surprise: brain notes unreadable: %s", exc)
        return []


@router.get("/estimate", response_model=SurpriseEstimate)
def estimate(request: Request) -> SurpriseEstimate:
    """What a round is expected to cost and the median run cost of each board. Calls nothing."""
    ctx = ctx_of(request)
    rt = ctx.runtime
    boards = [SurpriseBoard(id=m.id, name=m.name, median_cost_usd=surprise.board_cost(rt.engine, m.id)) for m in rt.active_workflows()] if rt else []
    return SurpriseEstimate(cost_usd=surprise.estimate_round(ctx.project), boards=boards)


@router.post("/suggest", response_model=SurpriseRound)
async def suggest(body: SurpriseSuggest, request: Request) -> SurpriseRound:
    """One round: one proposing call, then one critic call. A failure is 502 and stores nothing."""
    ctx = ctx_of(request)
    rt = _runtime(ctx)
    lock = _round_locks.setdefault(str(ctx.project.root), asyncio.Lock())
    if lock.locked():
        raise ApiError(409, "error: a round is already running. next: wait for it to finish", "round_running")
    async with lock:
        notes = await asyncio.to_thread(_brain_notes, ctx)
        try:
            number, cards, cost = await surprise.suggest(rt, ctx.project, notes, body.focus, body.more)
        except surprise.SurpriseError as e:
            raise _refused(e) from None
    if not cards:
        return SurpriseRound(round=0, cards=[], cost_usd=round(cost, 4), empty=True, note="Nothing new to suggest: everything the model found is already open, an idea or turned down.")
    return SurpriseRound(round=number, cards=cards, cost_usd=round(cost, 4))


def _card(ctx: RepoContext, card_id: str) -> tuple[dict, SurpriseCard]:
    found = surprise.find_card(ctx.project, card_id)
    if found is None:
        raise ApiError(404, f"error: no card {card_id}. next: click Surprise me for a new round", "not_found")
    return found


def _make_idea(ctx: RepoContext, rnd: dict, card: SurpriseCard, closed_reason: str | None = None, close: bool = False) -> int:
    """The card kept as an idea: Spark, its brief is the card, the source is Surprise me. Its share of the round's cost is on it.
    The card is marked taken as soon as the idea row exists, so a failure after it cannot lead to a second idea."""
    with Session(ctx.engine) as s:
        row = ideas.create_idea(s, surprise.card_note(card), [card.size], "surprise", card.title)
        assert row.id is not None
        surprise.mark_taken(ctx.project, card.id, row.id)  # at once: a later step that fails leaves the card taken, never a second idea
        ideas.save_brief(s, row, surprise.render_brief(card), "surprise me")
        share = float(rnd.get("cost_usd") or 0) / max(1, len(rnd.get("cards", [])))
        row.cost_usd += share
        s.add(row)
        s.commit()
        if close:
            ideas.close_idea(s, row, closed_reason or "")
        assert row.id is not None
        return row.id


@router.post("/cards/{card_id}/take", response_model=SurpriseTaken)
async def take(card_id: CardParam, body: SurpriseTake, request: Request) -> SurpriseTaken:
    """Idea (`run=false`): a Spark idea. Idea + run: the idea, then its ticket on the card's board, started at once (it skips
    Triage: the card names the board and rates the risk). A second take is 409; a GitHub failure keeps the Spark idea (502 with
    its `idea_id`) and `take` with that `idea_id` tries again."""
    ctx = ctx_of(request)
    lock = _card_locks.setdefault((str(ctx.project.root), card_id), asyncio.Lock())
    async with lock:
        return await _take_locked(ctx, card_id, body)


async def _take_locked(ctx: RepoContext, card_id: str, body: SurpriseTake) -> SurpriseTaken:
    rnd, card = _card(ctx, card_id)
    taken = (rnd.get("taken") or {}).get(card_id)
    if body.idea_id is None:
        if taken is not None:
            raise ApiError(409, f"error: card {card_id} was already used (idea #{taken}). next: mifal idea show {taken}", "already_taken")
        idea_id = await asyncio.to_thread(_make_idea, ctx, rnd, card)
        surprise.mark_taken(ctx.project, card_id, idea_id)
    else:
        if taken != body.idea_id:
            raise ApiError(409, f"error: idea #{body.idea_id} is not the one saved from card {card_id}. next: click Surprise me again", "not_this_card")
        idea_id = body.idea_id
    if not body.run:
        with Session(ctx.engine) as s:
            return SurpriseTaken(idea=idea_routes._detail(s, idea_routes._get(s, idea_id)), state="saved")
    return await _run_it(ctx, idea_id, card)


async def _run_it(ctx: RepoContext, idea_id: int, card: SurpriseCard) -> SurpriseTaken:
    rt = _runtime(ctx)
    with Session(ctx.engine) as s:
        row = idea_routes._get(s, idea_id)
        if row.maturity != "spark":
            raise ApiError(409, f"error: idea #{idea_id} is {row.maturity.replace('_', ' ')}. next: mifal idea show {idea_id}", "not_movable")
        files = ideas.files_of(s, idea_id)
        preview = idea_triage.draft(row, files)
    ticket = IdeaTriageTicket(title=card.title, body=f"{preview.one.body}\n\n{surprise.acceptance_criteria(card)}", tags=preview.one.tags)
    try:  # the brief's open questions travel into the issue as in Move to Triage (the text never settles one)
        text = idea_triage.render_body(ticket, preview.questions, [], idea_id, "")
    except idea_triage.TriageError as e:
        raise ApiError(e.status, e.detail, e.reason) from None
    warning = ""
    try:
        made = await workflow_routes.create_ticket(ctx, CreateIssueRequest(title=card.title[:200], body=text, workflow=card.board, start=True), machine=True)
        number, url = made.number, made.url
    except CreatedNotPlaced as exc:  # the issue exists: the idea is In work, the run did not start
        number, url, warning = exc.number, str(exc.body.get("url") or ""), str(exc.detail)
    except (HTTPException, GitHubError) as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
        raise ApiError(502, f"error: GitHub failed ({detail}). The idea #{idea_id} was saved as a Spark; the run did not start. next: take the card again with that idea id (the web card's Try again, or mifal idea take {card.id} --run --idea {idea_id})", "github_failed", idea_id=idea_id) from exc
    with Session(ctx.engine) as s:
        idea_triage.mark_in_work(s, idea_routes._get(s, idea_id), [number])
        view = idea_routes._detail(s, idea_routes._get(s, idea_id))
    state = "held" if warning else surprise.run_state(rt, number)
    return SurpriseTaken(idea=view, ticket=SurpriseTicket(number=number, url=url, board=card.board), state=state, warning=warning)


@router.post("/cards/{card_id}/reject", response_model=SurpriseRejected)
async def reject(card_id: CardParam, body: SurpriseReject, request: Request) -> SurpriseRejected:
    """Not this: the card is saved as a Closed idea with its reason, so it stays searchable and is never proposed again."""
    ctx = ctx_of(request)
    lock = _card_locks.setdefault((str(ctx.project.root), card_id), asyncio.Lock())
    async with lock:
        rnd, card = _card(ctx, card_id)
        taken = (rnd.get("taken") or {}).get(card_id)
        if taken is not None:
            raise ApiError(409, f"error: card {card_id} was already used (idea #{taken}). next: mifal idea close {taken}", "already_taken")
        idea_id = await asyncio.to_thread(_make_idea, ctx, rnd, card, body.reason, True)
        surprise.mark_taken(ctx.project, card_id, idea_id)
        with Session(ctx.engine) as s:
            return SurpriseRejected(idea=idea_routes._detail(s, idea_routes._get(s, idea_id)))
