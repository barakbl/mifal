"""Test time, read-only (docs/ci.md): the Test time panel of the repo's Logs page."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Request

from .. import test_time
from ..hub import RepoContext
from ..runtime.runindex import RunIndex
from ..schemas import TestTimeCheck, TestTimeView
from ..settings import load_settings
from .deps import ctx_of, resolve_ctx

log = logging.getLogger("mifal.api")
router = APIRouter(prefix="/api/repos/{repo}", dependencies=[Depends(resolve_ctx)])


def run_tests_check(ctx: RepoContext) -> TestTimeCheck | None:
    """The last real duration of a passing "Run tests" check in the repo's recent runs, with the check timeout."""
    try:
        index = RunIndex(ctx.project, ctx.engine)
        for summary in index.list(limit=20):
            try:
                rec = index.load(summary.ticket, summary.seq)
            except (OSError, ValueError):
                continue
            for st in reversed(rec.steps):
                if (st.node_type == "check" and st.check_kind == "test" and st.status == "succeeded"
                        and st.duration_ms):
                    timeout = load_settings(ctx.project, apply_env=False).limits.check_timeout_s
                    return TestTimeCheck(name=st.node_name, duration_s=round(st.duration_ms / 1000, 1), timeout_s=timeout)
    except Exception:  # noqa: BLE001 - the hint is optional
        log.exception("could not read the Run tests duration")
    return None


@router.get("/test-time")
def get_test_time(request: Request) -> TestTimeView:
    ctx = ctx_of(request)
    data = test_time.series(ctx.engine)
    return TestTimeView.model_validate({**data, "check": run_tests_check(ctx)})
