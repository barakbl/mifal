"""The AI tools of an idea (#1145): Grill me, Review, Chat, and Ask across ideas. Each route is one click of the owner and
answers with its cost; a failure is a 502 with `error: ... next: ...` and nothing but the money spent is stored."""

from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi import Path as PathParam
from sqlmodel import Session, select

from .. import idea_ai, ideas
from .. import settings as settings_mod
from ..db import IdeaChatMessageRow, IdeaReviewRow, IdeaRow
from ..grill import GrillError, run_questions
from ..schemas import (
    AiEstimates, IdeaAskChip, IdeaAskReq, IdeaAskRes, IdeaChatProposal, IdeaChatSend, IdeaChatMessage, IdeaChatState, IdeaGrillFinishReq,
    IdeaGrillFinishRes, IdeaGrillQuestionsReq, IdeaGrillQuestionsRes, IdeaReviewApply, IdeaReview,
)
from .deps import ApiError, ctx_of, resolve_ctx
from .idea_routes import IdeaParam, _get, _iso
from .runtime_routes import _runtime

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])


def _fail(exc: GrillError) -> ApiError:
    return ApiError(502, f"error: {str(exc).rstrip('.')}. next: try again; nothing was changed", "ai_failed")


@router.get("/ideas/ai/estimates", response_model=AiEstimates)
def estimates() -> AiEstimates:
    """What each click is expected to cost, so the page shows it before anything runs."""
    return idea_ai.ESTIMATES


# -- Ask ------------------------------------------------------------------------------------------


@router.post("/ideas/ask", response_model=IdeaAskRes)
async def ask(body: IdeaAskReq, request: Request) -> IdeaAskRes:
    ctx = ctx_of(request)
    settings = settings_mod.load_settings(ctx.project)
    cost: list[float] = []
    with Session(ctx.engine) as s:
        try:
            answer, ids = await idea_ai.run_ask(ctx.project, settings, _runtime(request).ports.agents, s, body.question, cost)
        except GrillError as exc:
            idea_ai.record(s, None, "ask", cost, settings.default_model)
            raise _fail(exc) from exc
        usd = idea_ai.record(s, None, "ask", cost, settings.default_model)
        chips = [IdeaAskChip(id=i, title=r.title, tags=ideas.tags_of(r)) for i in ids if (r := s.get(IdeaRow, i)) is not None]
        return IdeaAskRes(answer=answer, ideas=chips, cost_usd=usd)


# -- Grill me -------------------------------------------------------------------------------------


@router.post("/ideas/{idea_id}/grill/questions", response_model=IdeaGrillQuestionsRes)
async def grill_questions(idea_id: IdeaParam, body: IdeaGrillQuestionsReq, request: Request) -> IdeaGrillQuestionsRes:
    """One round of the feature grill about this idea. Nothing is saved but the cost."""
    ctx = ctx_of(request)
    settings = settings_mod.load_settings(ctx.project)
    cost: list[float] = []
    with Session(ctx.engine) as s:
        row = _get(s, idea_id)
        req = idea_ai.grill_request(s, row, body.depth, body.rounds)
        try:
            res = await run_questions(ctx.project, settings, _runtime(request).ports.agents, req, ctx.engine, cost=cost)
        except GrillError as exc:
            idea_ai.record(s, row, "grill", cost, settings.default_model)
            raise _fail(exc) from exc
        usd = idea_ai.record(s, row, "grill", cost, settings.default_model)
        return IdeaGrillQuestionsRes(**res.model_dump(), cost_usd=usd)


@router.post("/ideas/{idea_id}/grill/finish", response_model=IdeaGrillFinishRes)
async def grill_finish(idea_id: IdeaParam, body: IdeaGrillFinishReq, request: Request) -> IdeaGrillFinishRes:
    """Write the answers into the brief as a new version (by `grill`). A brief that changed since the questions began is a 409."""
    ctx = ctx_of(request)
    settings = settings_mod.load_settings(ctx.project)
    cost: list[float] = []
    with Session(ctx.engine) as s:
        row = _get(s, idea_id)
        if ideas.brief_versions_of(s, idea_id) != body.base_version:
            raise ApiError(409, "error: the brief changed while you were answering. next: start the grill again", "brief_changed")
        try:
            brief, changes, summary = await idea_ai.run_grill_finish(
                ctx.project, settings, _runtime(request).ports.agents, idea_ai.idea_text(s, row), body.answers, body.open_questions, cost,
            )
        except GrillError as exc:
            idea_ai.record(s, row, "grill", cost, settings.default_model)
            raise _fail(exc) from exc
        usd = idea_ai.record(s, row, "grill", cost, settings.default_model)
        s.refresh(row)
        if ideas.brief_versions_of(s, idea_id) != body.base_version:  # changed during the call
            raise ApiError(409, "error: the brief changed while the grill was writing. next: start the grill again", "brief_changed")
        before = ideas.brief_versions_of(s, idea_id)
        version = ideas.save_brief(s, row, brief, "grill")
        return IdeaGrillFinishRes(
            brief_version=version.version if version else None, previous_version=before or None, changes=changes,
            summary=summary, cost_usd=usd,
        )


# -- Review ---------------------------------------------------------------------------------------


def _last_review(s: Session, idea_id: int) -> IdeaReviewRow | None:
    return s.exec(select(IdeaReviewRow).where(IdeaReviewRow.idea_id == idea_id).order_by(IdeaReviewRow.id.desc())).first()  # type: ignore[attr-defined]


def _review_view(r: IdeaReviewRow) -> IdeaReview:
    res = IdeaReview.model_validate_json(r.result_json)
    res.cost_usd, res.applied_version = r.cost_usd, r.applied_version
    res.applied_ids = json.loads(r.applied_ids_json or "[]")
    return res


@router.post("/ideas/{idea_id}/review", response_model=IdeaReview)
async def review(idea_id: IdeaParam, request: Request) -> IdeaReview:
    ctx = ctx_of(request)
    settings = settings_mod.load_settings(ctx.project)
    cost: list[float] = []
    with Session(ctx.engine) as s:
        row = _get(s, idea_id)
        try:
            result = await idea_ai.run_review(ctx.project, settings, _runtime(request).ports.agents, s, row, cost)
        except GrillError as exc:
            idea_ai.record(s, row, "review", cost, settings.default_model)
            raise _fail(exc) from exc
        usd = idea_ai.record(s, row, "review", cost, settings.default_model)
        rec = IdeaReviewRow(idea_id=idea_id, result_json=result.model_dump_json(), cost_usd=usd)
        s.add(rec)
        s.commit()
        s.refresh(rec)
        return _review_view(rec)


@router.get("/ideas/{idea_id}/review", response_model=IdeaReview | None)
def last_review(idea_id: IdeaParam, request: Request) -> IdeaReview | None:
    with Session(ctx_of(request).engine) as s:
        _get(s, idea_id)
        rec = _last_review(s, idea_id)
        return _review_view(rec) if rec else None


@router.post("/ideas/{idea_id}/review/apply", response_model=IdeaReview)
def apply_review(idea_id: IdeaParam, body: IdeaReviewApply, request: Request) -> IdeaReview:
    """Add the checked findings to the brief (Risks, Open questions) as a new version by `review`."""
    with Session(ctx_of(request).engine) as s:
        row = _get(s, idea_id)
        rec = _last_review(s, idea_id)
        if rec is None:
            raise ApiError(404, f"error: idea #{idea_id} has no review. next: run the review first", "no_review")
        result = _review_view(rec)
        known = {f.id for f in result.findings}
        if not set(body.finding_ids) <= known:
            raise ApiError(422, "error: a finding is not in the last review. next: run the review again", "unknown_finding")
        applied = json.loads(rec.applied_ids_json or "[]")
        fresh = [i for i in body.finding_ids if i not in applied]  # a finding applied before is not added to the brief again
        if not fresh:
            return _review_view(rec)
        brief, ids = idea_ai.apply_findings(row, result, fresh)
        version = ideas.save_brief(s, row, brief, "review")
        rec.applied_version = version.version if version else ideas.brief_versions_of(s, idea_id)
        rec.applied_ids_json = json.dumps(applied + [i for i in ids if i not in applied])
        s.add(rec)
        s.commit()
        return _review_view(rec)


# -- Chat -----------------------------------------------------------------------------------------


def _chat_state(s: Session, idea_id: int) -> IdeaChatState:
    msgs = idea_ai.chat_messages(s, idea_id)
    out: list[IdeaChatMessage] = []
    for m in msgs:
        p = idea_ai.proposal_of(m)
        proposal = IdeaChatProposal(
            id=m.id or 0, section=p["section"], before=p["before"], after=p["after"], state=m.proposal_state or "pending",  # type: ignore[arg-type]
            version=p.get("version"),
        ) if p else None
        out.append(IdeaChatMessage(id=m.id or 0, role=m.role, text=m.text, cost_usd=round(m.cost_usd, 4), proposal=proposal, created_at=_iso(m.created_at)))  # type: ignore[arg-type]
    return IdeaChatState(messages=out, total_cost_usd=round(sum(m.cost_usd for m in msgs), 4), examples=idea_ai.CHAT_EXAMPLES)


@router.get("/ideas/{idea_id}/chat", response_model=IdeaChatState)
def get_chat(idea_id: IdeaParam, request: Request) -> IdeaChatState:
    with Session(ctx_of(request).engine) as s:
        _get(s, idea_id)
        return _chat_state(s, idea_id)


@router.post("/ideas/{idea_id}/chat", response_model=IdeaChatState)
async def send_chat(idea_id: IdeaParam, body: IdeaChatSend, request: Request) -> IdeaChatState:
    """One turn. The owner's message is stored with the answer, so a failed turn leaves no half pair and Retry sends it again."""
    ctx = ctx_of(request)
    settings = settings_mod.load_settings(ctx.project)
    cost: list[float] = []
    with Session(ctx.engine) as s:
        row = _get(s, idea_id)
        history = idea_ai.chat_messages(s, idea_id)
        try:
            reply, proposal = await idea_ai.run_chat(ctx.project, settings, _runtime(request).ports.agents, s, row, body.text, history, cost)
        except GrillError as exc:
            idea_ai.record(s, row, "chat", cost, settings.default_model)
            raise _fail(exc) from exc
        usd = idea_ai.record(s, row, "chat", cost, settings.default_model)
        s.add(IdeaChatMessageRow(idea_id=idea_id, role="user", text=body.text))
        s.commit()  # separate commits: the answer gets the later id
        msg = IdeaChatMessageRow(idea_id=idea_id, role="assistant", text=reply, cost_usd=usd)
        if proposal:
            msg.proposal_json = json.dumps({"section": proposal[0], "before": proposal[1], "after": proposal[2]})
            msg.proposal_state = "pending"
        s.add(msg)
        s.commit()
        return _chat_state(s, idea_id)


@router.delete("/ideas/{idea_id}/chat", status_code=204)
def clear_chat(idea_id: IdeaParam, request: Request) -> Response:
    with Session(ctx_of(request).engine) as s:
        _get(s, idea_id)
        for m in idea_ai.chat_messages(s, idea_id):
            s.delete(m)
        s.commit()
    return Response(status_code=204)


def _pending(s: Session, idea_id: int, mid: int) -> IdeaChatMessageRow:
    m = s.get(IdeaChatMessageRow, mid)
    if m is None or m.idea_id != idea_id or not m.proposal_json:
        raise ApiError(404, f"error: idea #{idea_id} has no proposal {mid}. next: reload the chat", "not_found")
    if m.proposal_state != "pending":
        raise ApiError(409, f"error: that edit was already {m.proposal_state}. next: reload the chat", "already_decided")
    return m


@router.post("/ideas/{idea_id}/chat/proposals/{message_id}/accept", response_model=IdeaChatState)
def accept_proposal(idea_id: IdeaParam, message_id: Annotated[int, PathParam(ge=1)], request: Request) -> IdeaChatState:
    """The only way a chat edit reaches the brief. Refused (409) when that section changed since it was proposed."""
    with Session(ctx_of(request).engine) as s:
        row = _get(s, idea_id)
        m = _pending(s, idea_id, message_id)
        p = idea_ai.proposal_of(m) or {}
        if idea_ai.section_of(row.brief, p["section"]) != p["before"]:
            raise ApiError(409, f"error: the {p['section']} section changed since this edit was proposed. next: reject it and ask again", "brief_changed")
        version = ideas.save_brief(s, row, idea_ai.with_section(row.brief, p["section"], p["after"]), "chat")
        p["version"] = version.version if version else ideas.brief_versions_of(s, idea_id)
        m.proposal_json, m.proposal_state = json.dumps(p), "accepted"
        s.add(m)
        s.commit()
        return _chat_state(s, idea_id)


@router.post("/ideas/{idea_id}/chat/proposals/{message_id}/reject", response_model=IdeaChatState)
def reject_proposal(idea_id: IdeaParam, message_id: Annotated[int, PathParam(ge=1)], request: Request) -> IdeaChatState:
    with Session(ctx_of(request).engine) as s:
        _get(s, idea_id)
        m = _pending(s, idea_id, message_id)
        m.proposal_state = "rejected"
        s.add(m)
        s.commit()
        return _chat_state(s, idea_id)

