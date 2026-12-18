"""The built-in Premortem skill's server side (docs/skills.md, "Premortem"): the per-sign rates of the repo's last
finished runs that go into the prompt (and, in `premortem_score`, their scoring), saving the applied risks with the issue, and the "Risks (premortem)" text.

A risk names a *sign*: what it would look like in a run, from a fixed list mifal can observe. The scoring ticket
(#1051, `premortem_score.py`) reads `premortem_risks` and checks each forecast against what happened."""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field

from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

from .config import Project
from .db import PremortemRiskRow, RunRow
from .runtime.runindex import RunIndex
from .runtime.states import SUCCEEDED_OR_FAILED
from .schemas import PREMORTEM_SIGNS, PremortemRisk, PremortemSave, RunRecord, StepRecord

log = logging.getLogger("mifal.premortem")

PREMORTEM_ID = "premortem"
#: how many finished runs the rates are counted over, and the fewest that make a rate worth showing
RATE_RUNS = 90
MIN_RUNS_FOR_RATES = 10
SECTION_HEADING = "Risks (premortem)"

#: what each sign means, for the prompt
SIGN_MEANING: dict[str, str] = {
    "planner_question": "the Planner stops to ask",
    "check_failed:tests": "the tests check fails",
    "check_failed:lint": "the lint check fails",
    "check_failed:typecheck": "the typecheck check fails",
    "check_failed:e2e": "an end-to-end check fails",
    "check_failed:other": "another check (build, contract, CI...) fails",
    "review_blocking": "a reviewer blocks",
    "send_back": "a person sends it back",
    "merge_conflict": "the merge conflicts",
    "environment": "the run fails on its environment",
    "timeout": "a step hits its time or turn limit",
    "flaky_test": "a flaky test fails it",
    "after_merge": "a revert, red main or a Prod verify failure follows the merge",
}


@dataclass
class SignRates:
    """Share of the last finished runs that showed each sign (0..1)."""

    runs: int
    by_sign: dict[str, float] = field(default_factory=dict)


def _check_sign(step: StepRecord) -> str:
    if "e2e" in (step.node_name or "").lower() or "e2e" in (step.check_path or "").lower():
        return "check_failed:e2e"
    return {"test": "check_failed:tests", "lint": "check_failed:lint", "typecheck": "check_failed:typecheck"}.get(
        step.check_kind or "", "check_failed:other",
    )


def run_signs(record: RunRecord) -> set[str]:
    """The signs one run shows (a set: a sign counts once per run)."""
    signs: set[str] = set()
    fb = record.feedback
    if fb is not None:
        if fb.kind in ("review", "sendback"):
            signs.add("send_back" if fb.kind == "sendback" else "review_blocking")
        elif fb.kind == "conflict":
            signs.add("merge_conflict")
        elif fb.kind == "verify":
            signs.add("after_merge")
    if record.error is not None and record.error.reason.startswith("limit:"):
        signs.add("timeout")
    for step in record.steps:
        if step.review is not None and step.review.kind == "questions":
            signs.add("planner_question")
        if step.node_type == "check" and step.status == "failed":
            signs.add(_check_sign(step))
        if step.role == "reviewer" and step.verdict == "request_changes":
            signs.add("review_blocking")
        if step.failure_category == "environment":
            signs.add("environment")
        if step.error is not None and step.error.reason.startswith("limit:"):
            signs.add("timeout")
        if step.flaky_known:
            signs.add("flaky_test")
    return signs


def sign_counts(project: Project, engine: Engine) -> tuple[int, dict[str, int]] | None:
    """(runs, runs that showed each sign) over the repo's last 90 finished runs; `None` when fewer than 10 finished."""
    q = (
        select(RunRow).where(col(RunRow.status).in_(SUCCEEDED_OR_FAILED), col(RunRow.kind).in_(("issue", "feedback")))
        .order_by(col(RunRow.created_at).desc(), col(RunRow.seq).desc()).limit(RATE_RUNS)
    )
    with Session(engine) as s:
        rows = list(s.exec(q).all())
    if len(rows) < MIN_RUNS_FOR_RATES:
        return None
    records = RunIndex(project, engine)._load_rows(rows)  # noqa: SLF001 - skips unreadable run.json files
    if len(records) < MIN_RUNS_FOR_RATES:
        return None
    counts = dict.fromkeys(PREMORTEM_SIGNS, 0)
    for rec in records:
        for sign in run_signs(rec):
            counts[sign] += 1
    return len(records), counts


def sign_rates(project: Project, engine: Engine) -> SignRates | None:
    """How often each sign happened in the repo's last 90 finished runs; `None` when fewer than 10 runs finished."""
    counted = sign_counts(project, engine)
    if counted is None:
        return None
    runs, counts = counted
    return SignRates(runs=runs, by_sign={k: v / runs for k, v in counts.items()})


def prompt_section(rates: SignRates | None) -> str:
    """The part of the skill prompt that gives the repo's rates (or says there are none)."""
    lines = ["# Signs in this repo", "", "The signs and what each means:"]
    lines += [f"- `{sign}`: {meaning}" for sign, meaning in SIGN_MEANING.items()]
    lines.append("")
    if rates is None:
        lines.append(
            f"This repo has fewer than {MIN_RUNS_FOR_RATES} finished runs, so there are no rates. Do not guess any: "
            "judge from the ticket, the code and the brain notes alone.")
    else:
        lines.append(
            f"How often each sign happened in this repo's last {rates.runs} finished runs (share of runs). A risk is "
            "specific to this ticket when it differs from this base rate; do not just repeat the common ones:")
        lines += [f"- `{sign}`: {round(rates.by_sign.get(sign, 0.0) * 100)}%" for sign in PREMORTEM_SIGNS]
    return "\n".join(lines)


def skill_sha(skill_md: str) -> str:
    """A short hash of the skill text that produced the risks."""
    return hashlib.sha256(skill_md.encode("utf-8")).hexdigest()[:12]


def save_risks(engine: Engine, issue: int, save: PremortemSave | None) -> None:
    """Store the applied risks with the issue, replacing the rows an earlier save of the same prompt wrote.
    A failure is logged and does not fail the ticket."""
    if save is None or not save.risks:
        return
    try:
        with Session(engine) as s:
            for old in s.exec(select(PremortemRiskRow).where(
                PremortemRiskRow.issue == issue, PremortemRiskRow.prompt_sha == save.prompt_sha,
            )).all():
                s.delete(old)
            for r in save.risks:
                s.add(PremortemRiskRow(
                    issue=issue, model=save.model, prompt_sha=save.prompt_sha, risk=r.risk, why_here=r.why_here,
                    likelihood=r.likelihood, sign=r.sign, prevention=r.prevention,
                ))
            s.commit()
    except Exception as exc:  # noqa: BLE001 - the ticket exists already; losing the forecast must not fail it
        log.warning("cannot save the premortem risks of #%s: %s", issue, exc)


def section_md(risks: list[PremortemRisk]) -> str:
    """The section Apply writes at the end of the draft's context (the web builds the same text)."""
    lines = [f"## {SECTION_HEADING}", ""]
    lines += [f"- [{r.likelihood}] {r.risk} Prevention: {r.prevention}" for r in risks]
    return "\n".join(lines)
