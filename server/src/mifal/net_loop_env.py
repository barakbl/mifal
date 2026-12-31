"""The real `LoopEnv` of the gauge loop: the repo's runtime (slots, usage limit), GitHub, the run index."""

from __future__ import annotations

import contextlib
import json
import logging
import secrets
import shlex
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal

from . import net_check, net_gate, net_harness, net_mutant_run, net_reach, net_tree
from .config import Project
from .net_loop import ChildInfo
from .net_proc import Canceller, run_command, tail
from .runtime import wall_scope
from .net_service import NetError, NetService
from .repo_base import base_branch_of
from .runtime import states
from .runtime.runindex import RunIndex, now_iso
from .schemas import Mutant, ProgramResult

log = logging.getLogger("mifal.net")

HARNESS_TIMEOUT = 1800.0


class HubLoopEnv:
    def __init__(self, project: Project, github: Any, runtime: Any, engine: Any) -> None:
        self.project, self.github, self.runtime, self.engine = project, github, runtime, engine
        self.last_reach_error: str | None = None
        self.last_mutation_error: str | None = None
        #: stops the commands this env started (the driver cancels it when mifal stops or a person pauses)
        self.canceller = Canceller()
        #: the measured checkout while `measure_tree` is open, the programs of its harness and the one reach and mutation use
        self._tree: Path | None = None
        self.targets: dict[str, str] = {}
        self.measured_on: str = ""
        self._target_env: dict[str, str] = {}

    def cancelled(self) -> bool:
        return self.canceller.cancelled

    def _walled(self, what: str):
        """#1472: the harness, reach and mutation commands are code of the repo: they run inside the repo's wall (the caller's
        when it has one). `on` and it cannot start: `WallRefused` from the `with`, never a run without the wall. `net_proc.run_command`
        puts each command into it."""
        fake = self.runtime is None or bool(getattr(getattr(self.runtime, "ports", None), "fake", False))  # no engine: no real run
        return wall_scope.ensure_sync(self.project, f"net-{what}-{secrets.token_hex(4)}", fake=fake,
                                      on_report=lambda line: log.warning("net check %s: %s", what, line))

    @contextlib.contextmanager
    def measure_tree(self) -> Iterator[Path]:
        """The base branch in a checkout of its own: reach, mutation and programs are measured there."""
        cfg = NetService(self.project, self.github)._config()
        base = base_branch_of(self.project, self.github)
        net = NetService(self.project, self.github).running()
        with net_tree.measure_tree(self.project, base, net.issue if net else 0) as tree:
            self._tree = tree
            self.targets = net_harness.read_targets(tree, cfg)
            first = next(iter(self.targets.items()), None)
            self.measured_on = first[0] if first else ""
            self._target_env = {"MIFAL_NET_TARGET": first[0], "MIFAL_NET_SERVER": first[1]} if first else {}
            try:
                yield tree
            finally:
                self._tree = None

    @property
    def _root(self) -> Path:
        return self._tree or self.project.root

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
        approvals = (net_gate.live_approvals(self.github, pr.number, head) or net_gate.mifal_review_approval(self.project, issue, head)
                     if pr is not None and pr.state == "open" else 0)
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
        try:
            with self._walled("reach"):
                report, reason = net_reach.run_reach(
                    self.project, cfg, language, root=self._root, canceller=self.canceller, env=self._target_env)
        except wall_scope.WallRefused as refused:
            self.last_reach_error = str(refused)
            log.warning("reach for %s did not run: %s", language, refused)
            return None
        if report is None:
            self.last_reach_error = reason
            log.info("reach for %s not available: %s", language, reason)
        return report

    def scenario_reach(self, language: str, scenarios: dict[str, set[str]]) -> dict[str, dict[str, list[str]]] | None:
        """The files each scenario reaches (a run of its own each), when the reach recipe takes `{scenarios}`."""
        try:
            cfg = NetService(self.project, self.github)._config()
        except NetError:
            return None
        try:
            with self._walled("reach"):
                return net_reach.per_scenario(self.project, cfg, language, self._root, scenarios, self.canceller, env=self._target_env)
        except wall_scope.WallRefused as refused:
            log.warning("the scenario reach for %s did not run: %s", language, refused)
            return None

    def run_mutants(self, mutants: list[Mutant]) -> list[Mutant]:
        """Judge each mutant by running the net's `harness_command` on a throwaway copy of the measured tree."""
        self.last_mutation_error = None
        try:
            command = self._harness_command()
        except NetError as exc:  # a bad net config: the gauge stays "not available", the tick goes on
            log.info("mutants not available: %s", exc)
            self.last_mutation_error = str(exc)
            return []
        reasons: list[str] = []

        def run(argv: list[str], cwd: Path, timeout: float) -> int:
            return run_command(argv, cwd, timeout, self.canceller, env=self._target_env)[0]

        try:
            with self._walled("mutants"):
                out = net_mutant_run.judge(self._root, command, mutants, run=run, reasons=reasons)
        except wall_scope.WallRefused as refused:
            self.last_mutation_error = str(refused)
            log.warning("the mutants did not run: %s", refused)
            return []
        if reasons:
            self.last_mutation_error = reasons[0]
        return out

    def run_programs(self, scenarios: dict[str, set[str]]) -> list[ProgramResult]:
        """The same tests against every program of the harness (`targets`): one run each, and what passed and failed."""
        if not self.targets:
            return []
        try:
            with self._walled("programs"):
                return self._run_programs(scenarios)
        except wall_scope.WallRefused as refused:  # `on` and the wall cannot start: each program says why it did not run
            log.warning("the programs of the harness did not run: %s", refused)
            return [ProgramResult(name=name, reason=str(refused)) for name in self.targets]

    def _run_programs(self, scenarios: dict[str, set[str]]) -> list[ProgramResult]:
        command = self._harness_command()
        names = sorted(scenarios)
        out: list[ProgramResult] = []
        for name, server in self.targets.items():
            env = {"MIFAL_NET_TARGET": name, "MIFAL_NET_SERVER": server}
            try:
                code, output = run_command(command, self._root, HARNESS_TIMEOUT, self.canceller, env=env, shell=True)
            except subprocess.TimeoutExpired:
                out.append(ProgramResult(name=name, reason=f"the tests did not finish within {int(HARNESS_TIMEOUT // 60)} minutes"))
                continue
            except OSError as exc:
                out.append(ProgramResult(name=name, reason=f"the test command could not start: {exc}"))
                continue
            if code == 0:
                out.append(ProgramResult(name=name, passed=len(names)))
                continue
            failed = net_check.failed_from_output(output, names) if names else []
            out.append(ProgramResult(name=name, passed=max(0, len(names) - len(failed)), failed=max(1, len(failed)),
                                     reason=tail(output) or f"the test command failed (exit {code})"))
        return out

    def record_passes(self, issue: int, pr: int) -> tuple[int, str] | None:
        """Run the scenarios a net ticket's PR changes three times at its head and write `<issue>.passes`, bound to that
        head: the merge guard counts it only for the head it was run on. A head that already has a result (also a
        failed one) is not run again: a new push is a new head. A PR that touches anything outside the net folder is
        left alone (the guard refuses it anyway). Returns (passes, head), or None when nothing was recorded (not a
        scenario PR, cancelled, or the command could not start: the next step tries again)."""
        try:
            with self._walled("passes"):
                return self._record_passes(issue, pr)
        except wall_scope.WallRefused as refused:  # `on` and the wall cannot start: nothing runs, nothing is recorded
            log.warning("the scenarios of #%s did not run: %s", issue, refused)
            return None

    def _record_passes(self, issue: int, pr: int) -> tuple[int, str] | None:
        cfg = NetService(self.project, self.github)._config()
        head = self.github.get_pr(pr).head_sha
        if not head:
            return None
        known = net_gate.recorded_passes(self.project, issue, head)
        if known is not None:
            return known, head
        files = self.github.list_pr_files(pr)
        if not files or not all(net_check.in_folder(f, cfg.folder) for f in files):
            return None
        scenarios = [f for f in files if f.endswith(net_check.SCENARIO_SUFFIX)]
        if not scenarios:
            return None
        passes = 0
        with net_tree.pr_tree(self.project, pr, head, issue) as tree:
            for _ in range(net_gate.REQUIRED_PASSES):
                command = f"{cfg.harness_command} {' '.join(shlex.quote(f) for f in scenarios)}"
                try:
                    code, _out = run_command(command, tree, HARNESS_TIMEOUT, self.canceller, env=self._target_env, shell=True)
                except subprocess.TimeoutExpired:
                    break  # a result: the scenarios did not finish
                except OSError:
                    log.warning("could not start the scenarios of #%s", issue, exc_info=True)
                    return None
                if self.canceller.cancelled:
                    return None
                if code != 0:
                    break
                passes += 1
        path = self.project.mifal_dir / "net" / f"{issue}.passes"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps({"passes": passes, "sha": head}), encoding="utf-8")
        tmp.replace(path)
        return passes, head

    def child_problem(self, issue: int) -> str | None:
        """Why a net ticket that is not merged needs a person (its latest run failed, was cancelled or asks a question)."""
        runs = RunIndex(self.project, self.engine).list(str(issue), limit=1)
        status = runs[0].status if runs else None
        if states.is_failed_or_cancelled(status):
            return f"#{issue} {status}: open it and retry, or close it"
        if status == "waiting":
            return f"#{issue} waits for your answer: open it"
        return None

    def _harness_command(self) -> str:
        return NetService(self.project, self.github)._config().harness_command
