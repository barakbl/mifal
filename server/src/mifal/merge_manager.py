"""Board merge manager: checks a board's PRs for conflicts and merges them on GitHub.

Per board (workflow) rules map the planner's risk level to `auto` (merge without a person) or `review` (merge only
after a person marked the task reviewed). Conflicts are flagged, never resolved here. Rules, review marks and the last
outcome per task live in the repo's `settings` table (no migration)."""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from sqlalchemy import Engine

from . import board as board_mod
from .config import Project
from .runtime.ports import GitHub, GitHubError
from .schemas import MergeOutcome, MergeRules, MergeRunResult
from .settings import get_setting, set_setting

log = logging.getLogger("mifal.merge")

REVIEWED_KEY = "merge_reviewed"
STATE_KEY = "merge_state"
_RETRIES = 3  # GitHub answers `mergeable: null` while it computes it
_RETRY_DELAY_S = 1.0
_OK_STATES = {"clean", "has_hooks"}
_lock = threading.Lock()


class MergeBusy(RuntimeError):
    """Another merge run is in progress."""


class MergeUnavailable(RuntimeError):
    """The repo has no GitHub connection."""


def rules_key(workflow_id: str) -> str:
    return f"merge_rules:{workflow_id}"


def get_rules(engine: Engine, workflow_id: str) -> MergeRules:
    raw = get_setting(engine, rules_key(workflow_id))
    if isinstance(raw, dict):
        try:
            parsed = MergeRules.model_validate(raw)
            return parsed.model_copy(update={"levels": {**MergeRules().levels, **parsed.levels}})
        except ValueError:
            log.warning("merge: invalid stored rules for %s, using defaults", workflow_id)
    return MergeRules()


def set_rules(engine: Engine, workflow_id: str, rules: MergeRules) -> MergeRules:
    complete = rules.model_copy(update={"levels": {**MergeRules().levels, **rules.levels}})
    set_setting(engine, rules_key(workflow_id), complete.model_dump(mode="json"))
    return complete


def reviewed_set(engine: Engine) -> set[int]:
    raw = get_setting(engine, REVIEWED_KEY, [])
    return {n for n in raw if isinstance(n, int)} if isinstance(raw, list) else set()


def mark_reviewed(engine: Engine, number: int, on: bool = True) -> None:
    current = reviewed_set(engine)
    if on:
        current.add(number)
    else:
        current.discard(number)
    set_setting(engine, REVIEWED_KEY, sorted(current))


def merge_states(engine: Engine) -> dict[int, str]:
    raw = get_setting(engine, STATE_KEY, {})
    if not isinstance(raw, dict):
        return {}
    return {int(k): v for k, v in raw.items() if str(k).isdigit() and isinstance(v, str)}


def _remember(engine: Engine, outcomes: list[MergeOutcome]) -> None:
    if not outcomes:
        return
    states: dict[str, Any] = {str(k): v for k, v in merge_states(engine).items()}
    for o in outcomes:
        states[str(o.number)] = o.outcome
    set_setting(engine, STATE_KEY, states)


def _check_pr(gh: GitHub, number: int) -> Any:
    pr = gh.get_pr(number)
    for _ in range(_RETRIES - 1):
        if pr.state != "open" or pr.mergeable is not None:
            break
        time.sleep(_RETRY_DELAY_S)
        pr = gh.get_pr(number)
    return pr


def _decide(
    gh: GitHub, rules: MergeRules, number: int, pr_number: int, level: str, reviewed: bool
) -> MergeOutcome | None:
    """None = the PR is closed without merging (nothing to do)."""
    pr = _check_pr(gh, pr_number)
    if pr.state == "merged":
        return MergeOutcome(number=number, pr=pr_number, outcome="merged", detail="The PR is already merged.")
    if pr.state != "open":
        return None
    if pr.mergeable is False or pr.mergeable_state == "dirty":
        return MergeOutcome(number=number, pr=pr_number, outcome="conflict",
                            detail="The PR has merge conflicts; a person needs to resolve them.")
    if pr.mergeable is None:
        return MergeOutcome(number=number, pr=pr_number, outcome="unknown",
                            detail="GitHub has not worked out if the PR can merge yet; try again shortly.")
    if rules.levels.get(level, "review") == "review" and not reviewed:  # type: ignore[call-overload]
        return MergeOutcome(number=number, pr=pr_number, outcome="needs_review",
                            detail=f"Risk {level}: waiting for a person to mark the task reviewed.")
    if pr.mergeable_state not in _OK_STATES:
        return MergeOutcome(number=number, pr=pr_number, outcome="checks",
                            detail=f"Not merged: the PR is {pr.mergeable_state or 'not ready'} (checks or branch rules).")
    try:
        gh.merge_pr(pr_number, rules.method)
    except GitHubError as exc:
        return MergeOutcome(number=number, pr=pr_number, outcome="error", detail=str(exc)[:300])
    return MergeOutcome(number=number, pr=pr_number, outcome="merged", detail=f"Merged with {rules.method}.")


def run(
    project: Project, engine: Engine, runtime: Any, workflow_id: str, only: int | None = None
) -> MergeRunResult:
    """Blocking (GitHub calls): callers use `asyncio.to_thread`. Raises MergeBusy, MergeUnavailable and the board's
    WorkflowNotFound / WorkflowInactive."""
    gh = runtime.ports.github
    if gh is None:
        raise MergeUnavailable("this repo is not connected to GitHub")
    if not _lock.acquire(blocking=False):
        raise MergeBusy("a merge run is already in progress")
    try:
        board = board_mod.build_board(project, engine, runtime, workflow_id)
        rules = get_rules(engine, workflow_id)
        reviewed = reviewed_set(engine)
        outcomes: list[MergeOutcome] = []
        for card in sorted(board.cards, key=lambda c: c.number):
            card_run = card.run
            if card_run is None or card_run.pr is None or card_run.status != "succeeded":
                continue
            if only is not None and card.number != only:
                continue
            level = card_run.risk.level if card_run.risk else "high"  # no risk level: the safest rule
            try:
                outcome = _decide(gh, rules, card.number, card_run.pr.number, level, card.number in reviewed)
            except GitHubError as exc:
                outcome = MergeOutcome(number=card.number, pr=card_run.pr.number, outcome="error",
                                       detail=str(exc)[:300])
            if outcome is None:
                continue
            outcomes.append(outcome)
            if outcome.outcome == "merged" and outcome.detail.startswith("Merged"):
                _announce(gh, outcome)
        _remember(engine, outcomes)
        return MergeRunResult(workflow=workflow_id, outcomes=outcomes)
    finally:
        _lock.release()


def _announce(gh: GitHub, outcome: MergeOutcome) -> None:
    try:
        gh.create_comment(outcome.number, f"mifal merged PR #{outcome.pr}. {outcome.detail}")
    except GitHubError as exc:  # the merge happened; a missing comment is not worth failing the run
        log.warning("merge: comment on #%s failed: %s", outcome.number, exc)
