"""The real `LoopEnv` of the gauge loop: the repo's runtime (slots, usage limit), GitHub, the run index."""

from __future__ import annotations

import logging
from typing import Any, Literal

from . import net_gate, net_mutant_run, net_reach
from .config import Project
from .net_loop import ChildInfo
from .net_service import NetError, NetService
from .runtime.runindex import RunIndex, now_iso
from .schemas import Mutant

log = logging.getLogger("mifal.net")


class HubLoopEnv:
    def __init__(self, project: Project, github: Any, runtime: Any, engine: Any) -> None:
        self.project, self.github, self.runtime, self.engine = project, github, runtime, engine
        self.last_reach_error: str | None = None

    def now(self) -> str:
        return now_iso()

    def pressure(self) -> Literal["queued", "usage_limit"] | None:
        """The loop yields to normal tickets (R48): the Claude usage limit, or this repo waiting for a run slot."""
        limit, slots = getattr(self.runtime, "usage_limit", None), getattr(self.runtime, "slots", None)
        if limit is not None and limit.active():
            return "usage_limit"
        if slots is not None and getattr(self.runtime, "repo_key", None) in slots.waiting():
            return "queued"
        return None

    def child_info(self, issue: int) -> ChildInfo:
        detail = self.github.get_issue(issue)
        branch = f"mifal/issue-{issue}"
        pr = next((p for p in self.github.list_prs(head_prefix=branch, state="all") if p.head == branch), None)
        status = "open"
        if pr is not None and pr.state == "merged":
            status = "merged"
        elif detail.state == "closed":
            status = "closed"
        elif pr is not None:
            status = "in_progress"
        head = pr.head_sha if pr is not None else ""
        approvals = net_gate.live_approvals(self.github, pr.number, head) if pr is not None and pr.state == "open" else 0
        return ChildInfo(status=status, pr=pr.number if pr else None, passes_on_base=net_gate.read_passes(self.project, issue, head),  # type: ignore[arg-type]
                         approvals=approvals)

    def cost_of(self, issue: int) -> float:
        return sum(r.cost_usd for r in RunIndex(self.project, self.engine).list(str(issue)))

    def run_reach(self, language: str) -> dict | None:
        """The harness under the language's coverage tool (the `reach` recipe of the harness manifest); None with
        `last_reach_error` set when it cannot run."""
        from .net_service import NetError, NetService
        self.last_reach_error = None
        try:
            cfg = NetService(self.project, self.github)._config()
        except NetError as exc:
            self.last_reach_error = str(exc)
            log.info("reach for %s: %s", language, exc)
            return None
        report, reason = net_reach.run_reach(self.project, cfg, language)
        if report is None:
            self.last_reach_error = reason
            log.info("reach for %s not available: %s", language, reason)
        return report

    def run_mutants(self, mutants: list[Mutant]) -> list[Mutant]:
        """Judge each mutant by running the net's `harness_command` on a throwaway copy of the repo."""
        try:
            command = self._harness_command()
        except NetError as exc:  # a bad net config: the gauge stays "not available", the tick goes on
            log.info("mutants not available: %s", exc)
            return []
        return net_mutant_run.judge(self.project.root, command, mutants)

    def _harness_command(self) -> str:
        return NetService(self.project, self.github)._config().harness_command
