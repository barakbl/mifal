"""The `net_first` check node, "Net first" (issue #693, docs/safety-net.md).

Between the Planner and the Coder. On a refactor ticket it makes sure an area net that pins the plan's files has reached its
targets, so the Coder never refactors unprotected, and marks the run `net_frozen`: the net may not change for this ticket.
When the net is not ready it starts one (when none runs) and goes to the person (`fail` leads to the Planner questions
review) with the reason; they answer once the net is ready and the Planner plans again. Any other ticket passes with a note."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from .. import net_check
from ..net_config import NetConfigError, load_net_config
from ..net_service import HARNESS_LABEL, NetError, NetService
from ..schemas import CheckRunResult, NetLoopState, StartNetRequest, StepRecord
from .contract_node import _skip, _write

if TYPE_CHECKING:
    from .executor import RunExecutor

log = logging.getLogger("mifal.net_first")


def _targets_met(svc: NetService, issue: int) -> bool:
    path = svc.project.mifal_dir / "net" / f"{issue}.loop.json"
    try:
        return NetLoopState.model_validate_json(path.read_text(encoding="utf-8")).stop.state == "targets_met"
    except (OSError, ValueError):
        return False


def find_ready(svc: NetService, files: list[str]) -> int | None:
    """The issue of an approved net that has met its targets and covers `files`."""
    for n in svc.list():
        if n.state == "approved" and net_check.covers(n.scope, n.paths, n.area, files) and _targets_met(svc, n.issue):
            return n.issue
    return None


def _stop(ex: "RunExecutor", step: StepRecord, why: str, details: dict[str, object], state: str = "blocked") -> str:
    """The net is not ready: `fail` goes to the person (the Planner questions review), who answers when it is."""
    step.summary = why
    _write(ex, step, CheckRunResult(status="fail", summary=why, details={"state": state, **details}))
    ex._event("error", why, step=step.id)
    return "fail"


async def run(ex: "RunExecutor", step: StepRecord) -> str:
    step.check_kind = "net_first"
    r = ex.record
    labels: list[str] = []
    github = ex.env.ports.github
    if github is not None and r.issue is not None:
        labels = list((await asyncio.to_thread(github.get_issue, r.issue.number)).labels)
    plan = ex._latest_plan()
    if not net_check.is_refactor(labels, r.issue.title if r.issue else "", "", plan.risk.note if plan else ""):
        return _skip(ex, step, "this is not a refactor ticket")
    if HARNESS_LABEL in labels:
        return _skip(ex, step, "this ticket builds the net itself")
    try:
        load_net_config(ex.env.project.config)
    except NetConfigError as exc:
        return _skip(ex, step, f"the net config cannot be used ({exc})")
    svc = NetService(ex.env.project, github)
    if not await asyncio.to_thread(svc.list):
        return _skip(ex, step, "this repo has no safety net")
    files = list(plan.files or []) if plan else []
    if not files:
        return _stop(ex, step, "A refactor needs its area net first, and the plan names no files: name the files to pin", {})
    ready = await asyncio.to_thread(find_ready, svc, files)
    if ready is None:
        running = await asyncio.to_thread(svc.running)
        if running is None:
            area = net_check.area_of(files)
            req = StartNetRequest(scope="area", area=area) if area else StartNetRequest(scope="paths", paths=files)
            try:
                running = await asyncio.to_thread(svc.start, req)
            except NetError as exc:
                return _stop(ex, step, f"Net first: the area net could not be started ({exc.detail})", {})
        return _stop(
            ex, step, f"Building the area net (#{running.issue}): the Coder starts when it has reached its targets: answer when it is ready",
            {"net": running.issue, "files": files}, "building",
        )
    r.net_frozen = True
    step.summary = f"Net ready (#{ready}): the Coder starts, the net is frozen"
    _write(ex, step, CheckRunResult(status="pass", summary=step.summary, details={"state": "ready", "net": ready, "files": files}))
    ex._save()
    return "pass"
