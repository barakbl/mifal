"""The default of `merge_tests` ("Tests after a rebase") for a repo that does not set it (docs/merge-stage.md step 2).

`ci` when the repo has GitHub CI the merge waits for: a workflow triggered by `pull_request`, or merge rules with
required checks that the board saved. Otherwise `local`, so a repo without CI still tests after a rebase.

Computed once per repo (setup, the settings view, saving merge rules) and cached in the repo DB; the engine
reads the cache on every merge and never scans files or calls GitHub there.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import Engine

from .config import Project
from .profile import has_pr_ci, has_test_ci

log = logging.getLogger(__name__)

MergeTestsValue = Literal["local", "ci"]

REASON_PR_CI = "this repo has CI"
REASON_REQUIRED_CHECKS = "the merge rules require checks"
REASON_NO_CI = "this repo has no CI"
SETTING_KEY = "merge_tests_default"


REASON_TESTS_IN_CI = "this repo runs tests in CI"
REASON_TESTS_IN_LOCAL = "no workflow runs the tests"


class MergeTestsDefault(BaseModel):
    value: MergeTestsValue
    reason: str
    #: where the tests run by default: `ci` only when a pull_request workflow runs a test command (an old cached row
    #: without the field reads as `local`, the safe side)
    tests_in: MergeTestsValue = "local"
    tests_in_reason: str = REASON_TESTS_IN_LOCAL


def refuse_tests_in_ci(project: Project) -> str | None:
    """A message when `tests_in: ci` would leave the tests nowhere (no workflow runs them), else None."""
    if has_test_ci(project.root):
        return None
    return "tests_in=ci needs a GitHub workflow on pull_request that runs the tests; this repo has none"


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
    test_ci = has_test_ci(project.root)
    where: dict[str, Any] = {
        "tests_in": "ci" if test_ci else "local",
        "tests_in_reason": REASON_TESTS_IN_CI if test_ci else REASON_TESTS_IN_LOCAL,
    }
    if has_pr_ci(project.root):
        return MergeTestsDefault(value="ci", reason=REASON_PR_CI, **where)
    if engine is not None:
        try:
            if _saved_required_checks(project, engine):
                return MergeTestsDefault(value="ci", reason=REASON_REQUIRED_CHECKS, **where)
        except Exception:  # a DB that is not set up yet: no saved rules
            log.warning("merge tests default: could not read the merge rules", exc_info=True)
    return MergeTestsDefault(value="local", reason=REASON_NO_CI, **where)


def refresh(project: Project, engine: Engine | None = None) -> MergeTestsDefault:
    """Compute and store (in the repo DB). Called at setup, when the settings load and when merge rules are saved."""
    from .db import make_engine
    from .settings import set_setting

    result = compute(project, engine)
    _MEMO[str(project.db_path)] = (_clock(), result)  # the next settings read sees it
    own = engine is None
    db = make_engine(project.db_path) if own else engine
    try:
        set_setting(db, SETTING_KEY, result.model_dump())
    except Exception:  # a DB that is not set up yet: the next load recomputes
        log.warning("merge tests default: could not store the default", exc_info=True)
    finally:
        if own:
            db.dispose()
    return result


#: db path -> (when read, default); `load_settings` calls `cached` for every settings read (#780)
_MEMO: dict[str, tuple[float, MergeTestsDefault]] = {}
_MEMO_TTL_S = 30.0
_clock = time.monotonic


def cached(project: Project) -> MergeTestsDefault:
    """The stored default, remembered for `_MEMO_TTL_S` seconds (a settings read no longer opens a DB engine each
    time, and a stale value is at most that old); a file-only compute when none was stored yet (no GitHub call, no
    rule scan)."""
    key = str(project.db_path)
    hit = _MEMO.get(key)
    if hit is not None and _clock() - hit[0] < _MEMO_TTL_S:
        return hit[1]
    value = _read_cached(project)
    _MEMO[key] = (_clock(), value)
    return value


def _read_cached(project: Project) -> MergeTestsDefault:
    from .db import make_engine
    from .settings import get_setting

    if project.db_path.is_file():
        engine = make_engine(project.db_path)
        try:
            return MergeTestsDefault.model_validate(get_setting(engine, SETTING_KEY))
        except Exception:  # not stored yet, or the DB is not set up
            pass
        finally:
            engine.dispose()
    return compute(project)


def describe(default: MergeTestsDefault) -> str:
    label = "In GitHub CI only" if default.value == "ci" else "On this Mac (targeted tests)"
    return f"{label} (default: {default.reason})"
