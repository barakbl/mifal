"""The facts behind the "replaces the work on PR #N" dialog (409 `replaces_pr`, #468): what is on the PR, how far the
latest run got, and which of "Continue on the PR" / "Start over" fits. A fact that cannot be found is left out."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ..schemas import RunRecord
from .states import is_failed_or_interrupted

#: roles whose failure means the code on the PR was never built properly: starting over is the better bet
_EARLY_ROLES = ("planner", "coder")


def _failed_step(rec: RunRecord):
    """The step the run failed in: the one `error.step` names, else the last failed or cancelled step."""
    if rec.error is not None and rec.error.step:
        for st in rec.steps:
            if st.id == rec.error.step:
                return st
    for st in reversed(rec.steps):
        if is_failed_or_interrupted(st.status):
            return st
    return None


def _check_passed(rec: RunRecord, kind: str) -> bool | None:
    """Did the run's `kind` check pass on the head? None when it never ran to an answer."""
    steps = sorted((st for st in rec.steps if st.node_type == "check" and st.check_kind == kind), key=lambda s: s.index)
    for st in reversed(steps):  # a loop reruns the check: the last answer counts
        if st.status == "failed":
            return False
        if st.status == "succeeded":
            return True
    return None


def ci_state(checks: Sequence[Any]) -> str | None:
    states = {c.state for c in checks}
    if not states:
        return None
    return "failure" if "failure" in states else "pending" if "pending" in states else "success"


def recommend(rec: RunRecord, step, tests: bool | None) -> tuple[str, str] | None:
    """(`continue` | `start_over`, why), or None when the facts do not say."""
    if tests is False:
        return "start_over", "The tests on the PR are red."
    if step is not None:
        if step.role in _EARLY_ROLES:
            return "start_over", f"The last run failed in the {step.role}, before the code was checked."
        if step.node_type == "check" and step.check_kind in ("test", "lint", "typecheck", "build") and step.status == "failed":
            return "start_over", f"The last run failed its {step.check_kind} check."
        return "continue", "The last run got past the Coder; only the later steps are left."
    if rec.status == "succeeded":
        return "continue", "The last run finished its checks."
    return None


def build(rec: RunRecord | None, pr: Any, checks: Sequence[Any] | None, estimate: dict[str, Any] | None) -> dict[str, Any]:
    """The extras of the 409: `pr`, plus every fact that is known."""
    out: dict[str, Any] = {"pr": pr.number}
    if getattr(pr, "url", ""):
        out["pr_url"] = pr.url
    head = getattr(pr, "head_sha", "")
    if head:
        out["head_sha"] = head
    ci = ci_state(checks or [])
    if ci is not None:
        out["ci"] = ci
    if estimate:
        out["estimate"] = estimate
    if rec is None:
        return out
    step = _failed_step(rec)
    run: dict[str, Any] = {"seq": rec.seq, "status": rec.status}
    if step is not None:
        run["failed_step"] = step.node_name
    if rec.error is not None and rec.error.reason:
        run["reason"] = rec.error.reason
    out["run"] = run
    tests: bool | None = None
    if head and rec.verified_sha == head:  # a result only counts for the head it ran on
        for kind, key in (("typecheck", "typecheck"), ("test", "tests")):
            ok = _check_passed(rec, kind)
            if ok is not None:
                out[key] = ok
        tests = out.get("tests")
    rec_choice = recommend(rec, step, tests)
    if rec_choice is not None:
        out["recommend"], out["recommend_why"] = rec_choice
    return out
