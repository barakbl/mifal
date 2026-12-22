"""Made-up runs with a Planner tip, for the tip post-mortem tests (issue #1309)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from api_helpers import step, write_run

from mifal.runtime.paths import RuntimePaths
from mifal.runtime.runindex import RunIndex, save_record
from mifal.schemas import CoderTip, FeedbackRef, RunError
from mifal.schemas.model_override import ModelChange, TipEffortRecord

_BETWEEN = {
    "check": dict(node_type="check", status="failed", check_kind="test", name="Run tests"),
    "flaky": dict(node_type="check", status="failed", check_kind="test", name="Run tests", flaky_known=["test_x"]),
    "env": dict(node_type="check", status="failed", check_kind="test", name="Run tests", failure_category="environment"),
    "limit": dict(node_type="agent", status="failed", name="Reviewer", error=RunError(reason="limit:agent_turns", message="x")),
    "review": dict(node_type="agent", status="succeeded", name="Reviewer", role="reviewer", verdict="request_changes",
                   summary="The retry loop never ends"),
}


def make_run(
    ctx, ticket: int, seq: int = 1, *, tip: tuple[str, str] = ("sonnet", "medium"), ran: str | None = None, causes=(),
    status: str = "succeeded", feedback: str | None = None, changed: bool = False, rule_ids=(), started: datetime | None = None,
    error: str | None = None, why: str = "because", group: str | None = None,
):
    """A finished run: one Coder round, and one more after each entry of `causes` (check, flaky, env, limit, review)."""
    steps, i = [step(1, "c", "Coder", role="coder", effort=ran)], 1  # type: ignore[arg-type]
    for cause in causes:
        spec = dict(_BETWEEN[cause])
        name, ntype = spec.pop("name"), spec.pop("node_type")
        i += 1
        steps.append(step(i, f"x{i}", name, ntype, **spec))
        i += 1
        steps.append(step(i, "c", "Coder", role="coder", effort=ran))  # type: ignore[arg-type]
    started = started or datetime.now(timezone.utc) - timedelta(hours=2)
    rec = write_run(
        ctx.project, ctx.engine, str(ticket), seq, status=status, steps=steps, workflow_id="default", workflow_version=1,
        started_at=started.isoformat(), error=RunError(reason=error, message="x") if error else None,
    )
    rec.coder_tip = CoderTip(model=tip[0], effort=tip[1], why=why)  # type: ignore[arg-type]
    rec.finished_at = started.isoformat()
    rec.tip_rule_ids = list(rule_ids)
    if group:
        rec.tip_effort = TipEffortRecord(mode="compare", hard=group != "easy", group=group, reason="r")  # type: ignore[arg-type]
    if feedback:
        rec.feedback = FeedbackRef(kind=feedback, pr_number=1, review_id=1, reviewer="r", submitted_at="t")  # type: ignore[arg-type]
    if changed:
        rec.model_changes = [ModelChange(at="t", to={"model": "opus", "effort": "max"})]  # type: ignore[arg-type]
    save_record(RuntimePaths(ctx.project), rec)
    RunIndex(ctx.project, ctx.engine).upsert(rec)
    return rec
