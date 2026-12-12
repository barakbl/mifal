"""The real `LoopEnv` of the gauge loop: the repo's runtime (slots, usage limit), GitHub, the run index."""

from __future__ import annotations

import logging
from typing import Any, Literal

from . import net_gate, net_mutant_run
from .config import Project
from .net_loop import ChildInfo
from .net_service import NetService
from .runtime.runindex import RunIndex, now_iso
from .schemas import Mutant

log = logging.getLogger("mifal.net")


class HubLoopEnv:
    def __init__(self, project: Project, github: Any, runtime: Any, engine: Any) -> None:
        self.project, self.github, self.runtime, self.engine = project, github, runtime, engine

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
        # Running the harness under the language's coverage tool needs the repo's launch recipe (the harness ticket);
        # until it is wired the gauge shows as not available.
        log.info("reach tool for %s is not wired to a repo launch recipe yet", language)
        return None

    def run_mutants(self, mutants: list[Mutant]) -> list[Mutant]:
        """Judge each mutant by running the net's `harness_command` on a throwaway copy of the repo."""
        return net_mutant_run.judge(self.project.root, self._harness_command(), mutants)

    def _harness_command(self) -> str:
        return NetService(self.project, self.github)._config().harness_command
