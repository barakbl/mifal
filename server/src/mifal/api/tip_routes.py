"""The post-mortem of the Planner's Coder tips (issue #1309): verdicts per run, the owner's corrections, the written
post-mortem and the accepted rules. Every call is a click of the owner; nothing runs by itself."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi import Path as PathParam

from .. import tip_compare, tip_postmortem, tip_rules, tip_verdict
from ..grill import GrillError
from ..schemas import Postmortem, PostmortemReq, PostmortemRuleReq, TipCorrection, TipCorrectionReq, TipReport
from .deps import ApiError, ctx_of, resolve_ctx
from .runtime_routes import _runtime

router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])

TicketParam = Annotated[str, PathParam(pattern=r"^[A-Za-z0-9_.-]{1,40}$")]
RuleParam = Annotated[str, PathParam(pattern=r"^[a-f0-9]{8}$")]
IdParam = Annotated[str, PathParam(pattern=r"^[a-f0-9]{10}$")]


@router.get("/tip-report", response_model_by_alias=True)
def get_report(
    request: Request, from_: Annotated[str | None, Query(alias="from")] = None, to: str | None = None, tz: str | None = None,
) -> TipReport:
    """The verdicts of the repo's runs with a tip in the dates, the accepted rules and the kept post-mortems."""
    from .. import dashboard as dashboard_mod

    try:
        return tip_postmortem.report(ctx_of(request), from_, to, tz)
    except dashboard_mod.DashboardError as exc:
        raise ApiError(422, str(exc), "bad_dates") from exc


@router.put("/tip-verdicts/{ticket}/{seq}")
def put_correction(ticket: TicketParam, seq: int, body: TipCorrectionReq, request: Request) -> TipCorrection:
    """The owner's verdict for one run, with an optional one-line note. It wins over the rule until taken back."""
    return tip_verdict.set_correction(ctx_of(request).engine, f"{ticket}/{seq}", body.verdict, body.note)


@router.delete("/tip-verdicts/{ticket}/{seq}", status_code=204)
def delete_correction(ticket: TicketParam, seq: int, request: Request) -> Response:
    if not tip_verdict.take_back(ctx_of(request).engine, f"{ticket}/{seq}"):
        raise ApiError(404, "error: that verdict has no correction. next: nothing to take back", "no_correction")
    return Response(status_code=204)


@router.post("/tip-postmortems", response_model_by_alias=True)
async def write_postmortem(body: PostmortemReq, request: Request) -> Postmortem:
    """Write a post-mortem for the dates: one Sonnet call. A second press while one is writing is a 409."""
    from .. import dashboard as dashboard_mod

    ctx = ctx_of(request)
    key = str(ctx.project.root)
    if not tip_postmortem.begin(key):
        raise ApiError(409, "error: a post-mortem is already being written. next: wait for it to finish", "running")
    cost: list[float] = []
    try:
        return await tip_postmortem.write(ctx, _runtime(request).ports.agents, body.from_, body.to, body.tz, cost)
    except dashboard_mod.DashboardError as exc:
        raise ApiError(422, str(exc), "bad_dates") from exc
    except GrillError as exc:
        spent = f" ${sum(cost):.2f} was spent." if cost else ""
        raise ApiError(502, f"error: {str(exc).rstrip('.')}.{spent} next: press the button again", "ai_failed") from exc
    finally:
        tip_postmortem.end(key)


@router.post("/tip-postmortems/{pm_id}/rules/{index}", response_model_by_alias=True)
def decide_rule(pm_id: IdParam, index: int, body: PostmortemRuleReq, request: Request) -> Postmortem:
    """The owner accepts (the text may be edited) or rejects one proposed rule. Accepting adds it to the repo's rules."""
    try:
        pm, _ = tip_postmortem.decide_rule(ctx_of(request).engine, pm_id, index, body.action, body.text)
    except LookupError as exc:
        raise ApiError(404, "error: no such post-mortem rule. next: reload the page", "not_found") from exc
    except tip_postmortem.AlreadyDecided as exc:
        raise ApiError(409, f"error: this rule was already {exc}. next: reload the page", "already_decided") from exc
    except tip_rules.RulesFull as exc:
        raise ApiError(409, f"error: the repo has {tip_rules.MAX_RULES} rules already. next: remove one first", "rules_full") from exc
    except ValueError as exc:
        raise ApiError(422, "error: a rule needs text. next: write the rule", "empty") from exc
    return pm


@router.delete("/tip-rules/{rule_id}", status_code=204)
def delete_rule(rule_id: RuleParam, request: Request) -> Response:
    if not tip_rules.remove(ctx_of(request).engine, rule_id):
        raise ApiError(404, "error: no such rule. next: reload the page", "not_found")
    return Response(status_code=204)




@router.post("/tip-compare/dismiss", status_code=204)
def dismiss_compare(request: Request) -> Response:
    """Dismiss the Inbox reminder of the effort comparison; it does not come back."""
    tip_compare.dismiss(ctx_of(request).engine)
    return Response(status_code=204)
