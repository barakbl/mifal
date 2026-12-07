"""The default of `merge_tests` ("Tests after a rebase") for a repo that does not set it (docs/merge-stage.md step 2).

`ci` when the repo has GitHub CI the merge waits for: a workflow triggered by `pull_request`, or merge rules with
required checks that the board saved. Otherwise `local`, so a repo without CI still tests after a rebase.

Computed once per repo (setup, the settings view, saving merge rules) and cached in `.mifal/runtime/`; the engine
reads the cache on every merge and never scans files or calls GitHub there.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import Engine

from .config import Project
from .profile import has_pr_ci
from .util import atomic_write

log = logging.getLogger(__name__)

MergeTestsValue = Literal["local", "ci"]

REASON_PR_CI = "this repo has CI"
REASON_REQUIRED_CHECKS = "the merge rules require checks"
REASON_NO_CI = "this repo has no CI"
CACHE_NAME = "merge_tests_default.json"


class MergeTestsDefault(BaseModel):
    value: MergeTestsValue
    reason: str


def _cache_path(project: Project):
    return project.mifal_dir / "runtime" / CACHE_NAME


def _saved_required_checks(project: Project, engine: Engine) -> bool:
    """Some workflow saved merge rules with required checks (the unsaved default `["test"]` does not count)."""
    from .settings import get_setting
    from .workflows import WorkflowStore

    for workflow_id in WorkflowStore(project).ids():
        raw: Any = get_setting(engine, f"merge_rules:{workflow_id}")
        if isinstance(raw, dict) and raw.get("required_checks"):
            return True
    return False


def compute(project: Project, engine: Engine | None = None) -> MergeTestsDefault:
    if has_pr_ci(project.root):
        return MergeTestsDefault(value="ci", reason=REASON_PR_CI)
    if engine is not None:
        try:
            if _saved_required_checks(project, engine):
                return MergeTestsDefault(value="ci", reason=REASON_REQUIRED_CHECKS)
        except Exception:  # a DB that is not set up yet: no saved rules
            log.warning("merge tests default: could not read the merge rules", exc_info=True)
    return MergeTestsDefault(value="local", reason=REASON_NO_CI)


def refresh(project: Project, engine: Engine | None = None) -> MergeTestsDefault:
    """Compute and store. Called at setup, when the settings load and when merge rules are saved."""
    result = compute(project, engine)
    path = _cache_path(project)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, result.model_dump_json() + "\n")
    except OSError:
        log.warning("merge tests default: could not write %s", path, exc_info=True)
    return result


def cached(project: Project) -> MergeTestsDefault:
    """The stored default; a file-only compute when none was stored yet (no DB, no GitHub)."""
    try:
        return MergeTestsDefault.model_validate(json.loads(_cache_path(project).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return compute(project)


def describe(default: MergeTestsDefault) -> str:
    label = "In GitHub CI only" if default.value == "ci" else "On this Mac (targeted tests)"
    return f"{label} (default: {default.reason})"
