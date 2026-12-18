"""The model and effort a "send back to the Coder" is preset with (issue #1066, docs/workflows.md "Not done gate").

Decided by code, not by a model. A stronger model fixes a Coder that lacked the skill; for missing input or an ask that
cannot be done in one run it costs more for the same dead end. Rules, in order:

1. the cause is `missing_input` or `not_doable_in_run` -> keep the current model;
2. the cause is `skill` -> Opus, high;
3. the same blocking finding survived two Coder rounds (raised by the same reviewer in three reviews) -> Opus, high;
4. the Planner's `coder_tip` said Opus -> Opus, high;
5. otherwise the current model."""

from __future__ import annotations

import re
from typing import Any

from ..schemas import Finding, ModelEffort, RunRecord, VerdictOutput
from . import finding_merge
from .paths import VERDICT_JSON, RuntimePaths

OPUS_HIGH = ModelEffort(model="opus", effort="high")
#: reviews of one reviewer node that raised the problem: the first one plus two Coder rounds that did not fix it
SURVIVED_REVIEWS = 3
_REQ_ID = re.compile(r"\b(?:R|REQ|AC)-?\d+\b", re.IGNORECASE)
#: the cost order of the families; an unknown id ranks as the current one
_RANK = {"sonnet": 1, "opus": 2}


def stronger(preset: ModelEffort, current: ModelEffort) -> bool:
    """The preset is a stronger model than the current one (a higher effort on the same model is not "stronger")."""
    return _RANK.get(preset.model or "", 0) > _RANK.get(current.model or "", 0)


def _same_finding(a: Finding, b: Finding) -> bool:
    ra, rb = set(map(str.upper, _REQ_ID.findall(a.summary))), set(map(str.upper, _REQ_ID.findall(b.summary)))
    if ra & rb:
        return True
    if a.file is not None and a.line is not None and (a.file, a.line) == (b.file, b.line):
        return True
    return finding_merge.same_problem(a, b)


def reviewer_rounds(paths: RuntimePaths, record: RunRecord) -> list[list[list[Finding]]]:
    """Per reviewer node, the findings of each of its finished verdicts, oldest first (unreadable verdicts are skipped)."""
    per_node: dict[str, list[tuple[int, list[Finding]]]] = {}
    for s in record.steps:
        if s.role != "reviewer" or s.node_type != "agent" or s.status != "succeeded":
            continue
        try:
            raw = (paths.step_dir(record.ticket, record.seq, s.id) / VERDICT_JSON).read_text(encoding="utf-8")
            verdict = VerdictOutput.model_validate_json(raw)
        except (OSError, ValueError):
            continue
        per_node.setdefault(s.node_id, []).append((s.index, list(verdict.findings)))
    return [[f for _, f in sorted(rounds, key=lambda r: r[0])] for rounds in per_node.values()]


def survived_finding(rounds: list[list[list[Finding]]]) -> Finding | None:
    """A blocking finding of the latest verdict of a reviewer node that its last `SURVIVED_REVIEWS` verdicts all raised."""
    for verdicts in rounds:
        if len(verdicts) < SURVIVED_REVIEWS:
            continue
        recent = verdicts[-SURVIVED_REVIEWS:]
        for f in recent[-1]:
            if f.severity == "blocking" and all(any(_same_finding(f, g) for g in v) for v in recent[:-1]):
                return f
    return None


def decide(
    record: RunRecord | None, cause: str | None, current: ModelEffort, rounds: list[list[list[Finding]]],
) -> tuple[ModelEffort, str]:
    """(the preset, why): `why` names the rule that decided."""
    if cause == "missing_input":
        return current, "missing input: a stronger model would not help"
    if cause == "not_doable_in_run":
        return current, "not doable in one run: a stronger model would not help"
    if cause == "skill":
        return OPUS_HIGH, "the manager found the Coder lacked the skill: Opus, high"
    hit = survived_finding(rounds)
    if hit is not None:
        where = f" ({hit.file}:{hit.line})" if hit.file and hit.line else ""
        return OPUS_HIGH, f"the same blocking finding survived two Coder rounds{where}: Opus, high"
    tip: Any = record.coder_tip if record is not None else None
    if tip is not None and tip.model == "opus":
        return OPUS_HIGH, "the Planner advised opus, high"
    return current, "no reason to change the model"


def latest_cause(engine: Any, number: int) -> str | None:
    """The `cause` of the newest manager decision about the ticket's problems (None: no decision, or none named a cause)."""
    from .manager import store

    best: tuple[int, str | None] | None = None
    for row in store.list_problems(engine):
        if row.ticket != number or row.last_decision_id is None:
            continue
        event = store.get_event(engine, row.last_decision_id)
        if event is not None and (best is None or row.last_decision_id > best[0]):
            cause = store.data_of(event).get("cause")
            best = (row.last_decision_id, str(cause) if cause else None)
    return best[1] if best else None


def for_issue(ctx: Any, number: int) -> tuple[ModelEffort, str, ModelEffort] | None:
    """(preset, why, current) for the ticket's waiting "not done" review; None when no such review waits. Blocking."""
    from .. import model_override

    runtime = ctx.runtime
    latest = runtime.index.latest_for_issue(number) if runtime is not None else None
    if latest is None or latest.status != "waiting" or not any(
        s.status == "waiting" and s.review is not None and s.review.kind == "not_done" for s in latest.steps
    ):
        return None
    current = model_override.current_pair(ctx.engine, ctx.project, ctx.workflows, number)
    if current is None:
        return None
    record = runtime.index.load(latest.ticket, latest.seq)
    preset, why = decide(record, latest_cause(ctx.engine, number), current, reviewer_rounds(RuntimePaths(ctx.project), record))
    return preset, why, current
