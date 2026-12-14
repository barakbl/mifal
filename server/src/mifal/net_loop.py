"""The gauge loop of an approved safety net (R29, R31, R32, R44, R46, R47, R48; docs/safety-net.md "Gauge loop").

`NetLoop.tick(issue)` is one idempotent step: refresh the child tickets, close a round when none is in flight (measure
surface, reach and mutation, record the change), apply the stop rule, and file new scenario / gap tickets up to the
net's own slot cap. It pauses while normal tickets wait for a slot or the Claude usage limit is active. All outside
effects (GitHub, test tools, queue, cost, clock) go through `LoopEnv`, so tests use fakes and a fake clock."""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel

from . import net_gauges, net_mutate, net_stop
from .config import Project
from .net_service import NetError, NetService
from .net_surface_map import build_surface_map
from .net_surface import adapter_for, scan_surfaces, source_files
from .schemas import (
    ChildTicket, DeadCode, Gauges, Mutant, NetConfig, NetLoopState, NetView, Round, StopStatus, SuspectedBug, SurfaceItem, SurfaceMap,
)

log = logging.getLogger("mifal.net")

SCENARIO_LABEL = "safety-net-scenario"
GAP_LABEL = "safety-net-gap"
BUG_LABEL = "suspected-bug"
FINDINGS_FILE = "findings.json"
MAX_TARGETS_PER_TICKET = 10
MUTANT_SAMPLE = 50
TERMINAL = ("targets_met", "plateau", "budget")

_lock = threading.RLock()


class ChildInfo(BaseModel):
    """What the outside world says about a child ticket right now."""

    status: Literal["open", "in_progress", "merged", "closed"] = "open"
    pr: int | None = None
    passes_on_base: int = 0
    approvals: int = 0


class LoopEnv(Protocol):
    def now(self) -> str: ...
    def pressure(self) -> Literal["queued", "usage_limit"] | None: ...
    def child_info(self, issue: int) -> ChildInfo: ...
    def cost_of(self, issue: int) -> float: ...
    def run_reach(self, language: str) -> dict | None:
        """Run the scenarios under the language's coverage tool; the tool's JSON report, or None when it cannot run."""
    def run_mutants(self, mutants: list[Mutant]) -> list[Mutant]:
        """Judge each mutant in a temporary copy (killed or survived, `reached_by` = surface ids of the scenarios that
        reach the line); the working tree is never written."""


class NetLoop:
    def __init__(self, project: Project, github: Any, env: LoopEnv) -> None:
        self.project, self.github, self.env = project, github, env
        self.service = NetService(project, github)

    # -- store -----------------------------------------------------------------------------
    def _path(self, issue: int) -> Path:
        return self.project.mifal_dir / "net" / f"{issue}.loop.json"

    def _save(self, state: NetLoopState) -> NetLoopState:
        path = self._path(state.issue)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(state.model_dump_json(indent=1), encoding="utf-8")
        tmp.replace(path)
        return state

    def get(self, issue: int) -> NetLoopState:
        view = self.service.get(issue)
        path = self._path(issue)
        if not path.is_file():
            return NetLoopState(issue=issue, stop=StopStatus(state="building_harness" if view.harness_issue else "running"))
        try:
            return NetLoopState.model_validate(json.loads(path.read_text(encoding="utf-8")))
        except ValueError as exc:
            raise NetError(500, f"the loop record of #{issue} is unreadable: {exc}", "bad_record") from exc

    def _cfg(self) -> NetConfig:
        return self.service._config()

    # -- the step --------------------------------------------------------------------------
    def tick(self, issue: int) -> NetLoopState:
        with _lock:
            return self._tick(issue)

    def _tick(self, issue: int) -> NetLoopState:
        view = self.service.get(issue)
        if view.state != "approved":
            raise NetError(409, "the net is not approved", "not_approved")
        cfg = self._cfg()
        state = self.get(issue)
        if state.stop.state in TERMINAL:
            return state
        state = self._refresh(state, view)
        harness = next((c for c in state.children if c.kind == "harness"), None)
        if harness is not None and harness.status != "merged":
            state.stop = StopStatus(state="building_harness", reason=f"Waiting for the harness ticket #{harness.issue}.")
            return self._save(state)
        pressure = self.env.pressure()
        if pressure is not None:  # normal tickets come first: no round closes and nothing is filed
            state.paused_reason = pressure
            state.stop = StopStatus(state="paused", reason={"queued": "Other tickets are waiting for a run slot.",
                                                            "usage_limit": "The Claude usage limit is in effect."}[pressure])
            return self._save(state)
        state.paused_reason = None
        state.stop = StopStatus(state="running")
        in_flight = [c for c in state.children if c.kind != "harness" and c.status in ("open", "in_progress")]
        items: list[SurfaceItem] | None = None
        if not in_flight and (state.round_open or not state.rounds):
            items = self._close_round(state, view, cfg)
            verdict = net_stop.evaluate(state.rounds, state.gauges, self._targets(view, cfg), state.spent_usd,
                                        self._budget(view, cfg), self._plateau(view, cfg), cfg.plateau_gain)
            if verdict.state != "running":
                state.stop = verdict
                state.uncovered = [f"{i.id} ({i.status})" for i in items if i.status != "covered"]
                state.round_open = False
                return self._save(state)
            in_flight = []
        if items is None:
            items = self._items(view, cfg, state)
        self._file_children(state, view, cfg, items, in_flight)
        if not state.round_open and not in_flight:  # nothing filed and nothing in flight: no later tick can change anything
            state.stop = StopStatus(state="plateau", reason="Nothing is left to file: no surface is missing or weak and nothing is in flight.")
            state.uncovered = [f"{i.id} ({i.status})" for i in items if i.status != "covered"]
        return self._save(state)

    # -- config the approval may have overridden --------------------------------------------
    @staticmethod
    def _targets(view: NetView, cfg: NetConfig) -> Any:
        return view.survey.targets if view.survey else cfg.targets

    @staticmethod
    def _budget(view: NetView, cfg: NetConfig) -> float:
        return view.survey.budget_usd if view.survey else cfg.budget_usd

    @staticmethod
    def _plateau(view: NetView, cfg: NetConfig) -> int:
        return view.survey.plateau_rounds if view.survey else cfg.plateau_rounds

    # -- children ---------------------------------------------------------------------------
    def _refresh(self, state: NetLoopState, view: NetView) -> NetLoopState:
        if view.harness_issue is not None and not any(c.kind == "harness" for c in state.children):
            state.children.append(ChildTicket(issue=view.harness_issue, kind="harness"))
        for c in state.children:
            if c.status in ("merged", "closed"):
                continue
            info = self.env.child_info(c.issue)
            c.status, c.pr, c.passes_on_base, c.approvals = info.status, info.pr or c.pr, info.passes_on_base, info.approvals
            c.cost_usd = round(self.env.cost_of(c.issue), 4)
        state.spent_usd = round(sum(c.cost_usd for c in state.children), 4)
        return state

    def _ensure_labels(self) -> None:
        self.github.ensure_labels([(SCENARIO_LABEL, "0e8a16", "Safety net scenario ticket"), (GAP_LABEL, "fbca04", "Safety net gap ticket"),
                                   (BUG_LABEL, "d73a4a", "Suspected bug found by the safety net")])

    def _file(self, state: NetLoopState, view: NetView, kind: str, title: str, body: str, targets: list[str], label: str) -> None:
        self._ensure_labels()
        issue = self.github.create_issue(title, body, [label])
        state.children.append(ChildTicket(issue=issue.number, kind=kind, targets=targets, round=len(state.rounds)))  # type: ignore[arg-type]
        state.round_open = True  # before the save: a later failure still leaves a round for these children to close
        self._save(state)  # saved before linking: a retry never opens a second ticket for the same gap
        self.service._link(view.issue, issue.number)

    def _items(self, view: NetView, cfg: NetConfig, state: NetLoopState) -> list[SurfaceItem]:
        only = view.paths if view.scope == "paths" else ([view.area] if view.scope == "area" else [])
        root = self.project.root
        items = scan_surfaces(root, source_files(root), cfg.folder, only)
        weak = set(state.weak)
        return [i.model_copy(update={"status": "weak"}) if i.status == "covered" and i.id in weak else i for i in items]

    def _file_children(self, state: NetLoopState, view: NetView, cfg: NetConfig, items: list[SurfaceItem], in_flight: list[ChildTicket]) -> None:
        room = cfg.cap - len(in_flight)
        busy = {t for c in in_flight for t in c.targets}
        by_area: dict[str, list[SurfaceItem]] = {}
        for i in items:
            if i.status == "missing" and i.id not in busy:
                by_area.setdefault(i.area, []).append(i)
        groups = sorted(by_area.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        for area, members in groups:
            for chunk in _chunks(members, MAX_TARGETS_PER_TICKET):
                if room <= 0:
                    return
                ids = [m.id for m in chunk]
                lines = "\n".join(f"- `{m.id}`" for m in chunk)
                self._file(state, view, "scenario", f"Safety net scenarios: {area} (umbrella #{view.issue})",
                           f"Write black-box scenarios under `{cfg.folder}/` for these surfaces of `{area}`, each tagged "
                           f"`@surface:<id>`:\n\n{lines}\n\nRecord suspected bugs and dead code in `{cfg.folder}/{FINDINGS_FILE}`.",
                           ids, SCENARIO_LABEL)
                room -= 1
                state.round_open = True
        weak = [i for i in items if i.status == "weak" and i.id not in busy]
        for chunk in _chunks(weak, MAX_TARGETS_PER_TICKET):
            if room <= 0:
                return
            lines = "\n".join(f"- `{m.id}`" for m in chunk)
            self._file(state, view, "gap", f"Safety net gap: weak scenarios (umbrella #{view.issue})",
                       f"These scenarios let a mutant live; strengthen their assertions:\n\n{lines}", [m.id for m in chunk], GAP_LABEL)
            room -= 1
            state.round_open = True

    # -- measuring --------------------------------------------------------------------------
    def _excluded(self, state: NetLoopState) -> dict[str, set[int]]:
        out: dict[str, set[int]] = {}
        for d in state.dead_code:
            if d.status != "rejected":
                out.setdefault(d.file, set()).update(d.lines)
        return out

    def _close_round(self, state: NetLoopState, view: NetView, cfg: NetConfig) -> list[SurfaceItem]:
        self._ingest(state, cfg)
        items = self._items(view, cfg, state)
        language = next((lang.language for lang in (view.survey.languages if view.survey else [])
                         if adapter_for(lang.language).reach_available), None)
        reach: float | None = None
        mutation: float | None = None
        state.unavailable = {}
        if language is None:
            state.unavailable = {"reach": "no reach adapter for the repo's languages", "mutation": "no reach adapter for the repo's languages"}
        else:
            report = self.env.run_reach(language)
            if report is None:
                why = getattr(self.env, "last_reach_error", None) or "the reach tool could not run"
                state.unavailable = {"reach": f"the reach tool could not run: {why}" if "reach tool" not in why else why,
                                     "mutation": "mutation needs the reach report, which is not available"}
            else:
                reach = net_gauges.reach_pct(language, report, self._excluded(state))
                if adapter_for(language).mutation_available:
                    mutation = self._mutation(state, language, report, len(state.rounds) + 1)
                    if mutation is None:
                        state.unavailable["mutation"] = "no mutant could be judged (the harness failed on the unmutated tree, or no reached line to mutate)"
                else:
                    state.unavailable["mutation"] = f"no mutation adapter for {language}"
        items = self._items(view, cfg, state)  # the weak set may have changed
        gauges = Gauges(surface=net_gauges.surface_pct(items), reach=reach, mutation=mutation)
        prev = state.rounds[-1].gauges if state.rounds else None
        added = sum(1 for c in state.children if c.kind != "harness" and c.status == "merged" and c.round == len(state.rounds))
        cost_before = sum(r.cost_usd for r in state.rounds)
        state.rounds.append(Round(n=len(state.rounds) + 1, scenarios_added=added, gauges=gauges, delta=net_gauges.delta(prev, gauges),
                                  cost_usd=round(state.spent_usd - cost_before, 4), at=self.env.now()))
        state.gauges = gauges
        state.round_open = False
        return items

    def _mutation(self, state: NetLoopState, language: str, report: dict, seed: int) -> float | None:
        cands: list[Mutant] = []
        for file, lines in sorted(net_gauges.reached_lines(language, report).items()):
            path = self.project.root / file
            try:
                source = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            cands.extend(net_mutate.candidates(source, lines, file))
        judged = self.env.run_mutants(net_mutate.sample(cands, MUTANT_SAMPLE, seed))
        state.survivors = [m for m in judged if m.killed is False]
        state.weak = sorted({s for m in state.survivors for s in m.reached_by})
        return net_mutate.score(judged)

    # -- findings (R46, R47) ----------------------------------------------------------------
    def _ingest(self, state: NetLoopState, cfg: NetConfig) -> None:
        path = self.project.root / cfg.folder / FINDINGS_FILE
        if not path.is_file():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            bugs = [SuspectedBug.model_validate(b) for b in raw.get("suspected_bugs", [])]
            dead = [DeadCode.model_validate({**d, "status": "waiting"}) for d in raw.get("dead_code", [])]
        except (OSError, ValueError, AttributeError, TypeError):
            log.warning("unreadable %s", path, exc_info=True)
            return
        known_b, known_d = {b.id for b in state.bugs}, {d.id for d in state.dead_code}
        state.bugs += [b.model_copy(update={"ticket": None}) for b in bugs if b.id not in known_b]
        state.dead_code += [d for d in dead if d.id not in known_d]

    def _find(self, state: NetLoopState, kind: str, ident: str) -> Any:
        found = next((x for x in (state.bugs if kind == "bug" else state.dead_code) if x.id == ident), None)
        if found is None:
            raise NetError(404, f"no such {kind.replace('_', ' ')}: {ident}", f"no_{kind}")
        return found

    def confirm_dead_code(self, issue: int, ident: str) -> NetLoopState:
        with _lock:
            state = self.get(issue)
            self._find(state, "dead", ident).status = "confirmed"
            return self._save(state)

    def reject_dead_code(self, issue: int, ident: str) -> NetLoopState:
        """The code is live after all: it counts toward reach again and a gap ticket asks for a scenario that reaches it."""
        with _lock:
            state = self.get(issue)
            dead = self._find(state, "dead", ident)
            if dead.status == "rejected":
                return state
            if state.stop.state in TERMINAL:  # no later tick measures a ticket filed now
                raise NetError(409, "the net has finished", "net_finished")
            dead.status = "rejected"
            view = self.service.get(issue)
            self._file(state, view, "gap", f"Safety net gap: reach {dead.file} (umbrella #{issue})",
                       f"`{dead.file}` lines {', '.join(map(str, dead.lines))} were suspected dead code but are live. "
                       f"Write a scenario that reaches them.", [f"file:{dead.file}"], GAP_LABEL)
            state.round_open = True
            return self._save(state)

    def file_bug_ticket(self, issue: int, ident: str) -> NetLoopState:
        with _lock:
            state = self.get(issue)
            bug = self._find(state, "bug", ident)
            if bug.ticket is not None:
                return state
            self._ensure_labels()
            created = self.github.create_issue(f"Suspected bug: {bug.observed[:60] or bug.id}",
                                               f"Found by scenario `{bug.scenario}`.\n\nObserved: {bug.observed}\n\nWhy it looks wrong: {bug.why}",
                                               [BUG_LABEL])
            bug.ticket = created.number
            self._save(state)
            self.service._link(issue, created.number)
            return state

    # -- the surface map and the final report's action (R14 to R16) --------------------------
    def surface_map(self, issue: int) -> SurfaceMap:
        view = self.service.get(issue)
        if view.state not in ("approved", "closed"):
            raise NetError(409, "the net is not approved", "not_approved")
        return build_surface_map(self.project.root, self._cfg().folder, self._items(view, self._cfg(), self.get(issue)), self.get(issue).survivors)

    def add_check_step(self, issue: int) -> NetLoopState:
        """Add the Safety net check (and Net first) steps to the dev workflow; a second call changes nothing."""
        from . import profile
        from .workflows import WorkflowStore

        with _lock:
            view = self.service.get(issue)
            if view.state not in ("approved", "closed"):
                raise NetError(409, "the net is not approved", "not_approved")
            state = self.get(issue)
            if state.check_step is not None:
                return state
            errors: list[str] = []
            notes = profile.add_net_nodes_to_workflows(self.project, WorkflowStore(self.project), errors)
            if errors:  # not saved: the button stays, so the person can retry
                raise NetError(500, "could not add the Safety net check: " + "; ".join(errors), "check_step_failed")
            state.check_step = notes
            return self._save(state)


def _chunks(items: list, n: int) -> list[list]:
    return [items[i:i + n] for i in range(0, len(items), n)]
