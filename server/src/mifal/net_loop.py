"""The gauge loop of an approved safety net (R29, R31, R32, R44, R46, R47, R48; docs/safety-net.md "Gauge loop").

`NetLoop.tick(issue)` is one idempotent step: refresh the child tickets, close a round when none is in flight (measure
surface, reach and mutation, record the change), apply the stop rule, and file new scenario / gap tickets up to the
net's own slot cap. It pauses while normal tickets wait for a slot or the Claude usage limit is active. All outside
effects (GitHub, test tools, queue, cost, clock) go through `LoopEnv`, so tests use fakes and a fake clock."""

from __future__ import annotations

import contextlib
import json
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

from pydantic import BaseModel

from . import net_check, net_gate, net_gauges, net_mutate, net_stop
from .config import Project
from .net_service import NetError, NetService
from .net_surface_map import build_surface_map
from .net_surface import adapter_for, scan_surfaces, source_files
from .net_tree import TreeError
from .schemas import (
    ChildTicket, DeadCode, Gauges, Mutant, NetConfig, NetLoopState, NetView, ProgramResult, Round, StopStatus, SuspectedBug, SurfaceItem,
    SurfaceMap,
)

log = logging.getLogger("mifal.net")

SCENARIO_LABEL = "safety-net-scenario"
GAP_LABEL = "safety-net-gap"
BUG_LABEL = "suspected-bug"
FINDINGS_FILE = "findings.json"
MAX_TARGETS_PER_TICKET = 10
MUTANT_SAMPLE = 50
TERMINAL = ("targets_met", "plateau", "budget")
#: a state no tick changes: the three results, and "cannot measure" (a person fixes the cause and presses Go on)
HELD = (*TERMINAL, "cannot_measure")

_guard = threading.Lock()
_state_locks: dict[str, threading.RLock] = {}
_step_locks: dict[str, threading.Lock] = {}


def state_lock(root: Path) -> threading.RLock:
    """Short: load, change and save the record of this repo. Never held while a command runs."""
    with _guard:
        return _state_locks.setdefault(str(root), threading.RLock())


def step_lock(root: Path) -> threading.Lock:
    """One step of the net per repo at a time. A second caller does not wait: it reads the state."""
    with _guard:
        return _step_locks.setdefault(str(root), threading.Lock())


def reason_of(reason: str, nxt: str) -> str:
    """A blank gauge's text: what went wrong and what to do next."""
    return f"{reason.rstrip('. ')}. Next: {nxt}"


@dataclass
class Measured:
    """What one round measured, outside the lock; `_apply` puts it into the record."""

    items: list[SurfaceItem]
    reach: float | None = None
    mutation: float | None = None
    unavailable: dict[str, str] = field(default_factory=dict)
    survivors: list[Mutant] = field(default_factory=list)
    weak: list[str] = field(default_factory=list)
    bugs: list[SuspectedBug] = field(default_factory=list)
    dead_code: list[DeadCode] = field(default_factory=list)
    programs: list[ProgramResult] = field(default_factory=list)
    measured_on: str = ""
    reach_map: dict[str, dict[str, list[str]]] | None = None
    scenarios: dict[str, set[str]] = field(default_factory=dict)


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
        self._lock = state_lock(project.root)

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
        """One step. Only one step of a repo runs at a time: a second caller (the API, the engine) does not wait, it
        reads the state the running step is writing."""
        step = step_lock(self.project.root)
        if not step.acquire(blocking=False):
            return self.get(issue)
        try:
            return self._tick(issue)
        finally:
            step.release()

    def _tick(self, issue: int) -> NetLoopState:
        with self._lock:
            view = self.service.get(issue)
            if view.state != "approved":
                raise NetError(409, "the net is not approved", "not_approved")
            state = self.get(issue)
            if state.stop.state in HELD:
                return state
            try:
                cfg = self._cfg()
            except NetError as exc:  # a bad `net:` setting: every gauge says so (an empty gauge without a reason is a bug)
                if state.user_paused:
                    return state
                state.measuring = False
                return self._save(self._cannot_measure(state, f"the net's settings cannot be used: {exc}", "fix `net:` in .mifal/config.yaml, then press Go on"))
            state.measuring = False  # this step holds the repo's step lock: a flag left by a step that died is stale
            state = self._refresh(state, view)
            held = self._hold(state)
            in_flight = [c for c in state.children if c.kind != "harness" and c.status in ("open", "in_progress")]
            pending = [c for c in in_flight if c.pr is not None and c.passes_on_base < net_gate.REQUIRED_PASSES]
            if held and not (pending and state.paused_reason == "queued"):
                return self._save(state)  # a pause, the Claude limit or the harness: nothing runs (the passes need a slot of the user's, not ours)
            if held:
                self._save(state)  # waiting for a slot: the passes use none, so a PR still gets its three passes
            elif in_flight:
                problems = [p for p in (self._problem(c.issue) for c in in_flight) if p]
                state.next_step = (f"{len(in_flight)} ticket{'s are' if len(in_flight) != 1 else ' is'} being worked on. "
                                   + (f"Needs you: {'; '.join(problems[:3])}. " if problems else "")
                                   + "The next round starts when they are merged or closed.")
                self._save(state)
            else:
                state.measuring, state.next_step = True, "Measuring the gauges now."
                self._save(state)
            snapshot = state.model_copy(deep=True)
        notes = self._passes(pending)
        if held or in_flight:
            if notes and not held:
                self._add_note(issue, notes)
            return self.get(issue)
        measured: Measured | None = None
        failure = ""
        try:
            measured = self._measure(snapshot, view, cfg)
        except TreeError as exc:
            failure = f"the measuring copy could not be made: {exc}"
        except Exception as exc:  # noqa: BLE001 - whatever stops a round must reach the page as a reason, not as an empty gauge
            log.warning("net #%s: the measuring failed", issue, exc_info=True)
            failure = f"the measuring stopped with an error ({type(exc).__name__}): {exc}"
        except BaseException:
            self._clear_measuring(issue)
            raise
        with self._lock:
            state = self.get(issue)  # fresh: a pause, a dead-code decision or a bug ticket made meanwhile survives
            state.measuring = False
            if state.user_paused or self._cancelled() or self.service.get(issue).state != "approved":  # the person stopped it
                return self._save(state)
            if measured is None:
                return self._save(self._cannot_measure(state, failure))
            items = self._apply(state, measured, view, cfg)
            if all(getattr(state.gauges, k) is None for k in net_gauges.KEYS):
                return self._save(self._cannot_measure(state, ""))
            verdict = net_stop.evaluate(state.rounds, state.gauges, self._targets(view, cfg), state.spent_usd,
                                        self._budget(view, cfg), self._plateau(view, cfg), cfg.plateau_gain)
            if verdict.state != "running":
                state.stop = verdict
                state.uncovered = [f"{i.id} ({i.status})" for i in items if i.status != "covered"]
                state.round_open = False
                state.next_step = "Nothing more is needed." if verdict.state == "targets_met" else "Open the net to see what is missing."
                return self._save(state)
            self._file_children(state, view, cfg, items, [])
            filed = [c for c in state.children if c.kind != "harness" and c.status in ("open", "in_progress")]
            if not state.round_open and not filed:  # nothing filed and nothing in flight: no later tick can change anything
                state.stop = StopStatus(state="plateau", reason="Nothing is left to file: no surface is missing or weak and nothing is in flight.")
                state.uncovered = [f"{i.id} ({i.status})" for i in items if i.status != "covered"]
                state.next_step = "Open the net to see what is missing."
            else:
                state.next_step = (f"{len(filed)} new ticket{'s are' if len(filed) != 1 else ' is'} being written. "
                                   "The next round starts when they are merged or closed.")
            return self._save(state)

    def _hold(self, state: NetLoopState) -> bool:
        """Set why the net waits (and what comes next); True when this step must not measure or file."""
        harness = next((c for c in state.children if c.kind == "harness"), None)
        if state.user_paused:
            state.paused_reason = "user"
            state.stop = StopStatus(state="paused", reason="You paused the net. Running tickets finish; nothing new is measured or filed.")
            state.next_step = "Press Go on to continue."
            return True
        if harness is not None and harness.status != "merged":
            state.paused_reason = None
            if harness.status == "closed":
                state.stop = StopStatus(state="building_harness", reason=f"The harness ticket #{harness.issue} was closed without merging.")
                state.next_step = f"Open #{harness.issue} again, or close this net."
            else:
                state.stop = StopStatus(state="building_harness", reason=f"Waiting for the harness ticket #{harness.issue}.")
                state.next_step = "The first round starts when the harness is merged."
            return True
        pressure = self.env.pressure()
        if pressure is not None:  # normal tickets come first: no round closes and nothing is filed
            state.paused_reason = pressure
            state.stop = StopStatus(state="paused", reason={"queued": "Other tickets are waiting for a run slot.",
                                                            "usage_limit": "The Claude usage limit is in effect."}[pressure])
            state.next_step = {"queued": "The net goes on by itself when the other tickets have a slot.",
                               "usage_limit": "The net goes on by itself when the Claude limit is over."}[pressure]
            return True
        state.paused_reason = None
        state.stop = StopStatus(state="running")
        return False

    def _cancelled(self) -> bool:
        return bool(getattr(self.env, "cancelled", lambda: False)())

    def _clear_measuring(self, issue: int) -> None:
        with self._lock:
            state = self.get(issue)
            if state.measuring:
                state.measuring = False
                self._save(state)

    def _cannot_measure(self, state: NetLoopState, failure: str, nxt: str = "fix it, then press Go on") -> NetLoopState:
        if failure:
            state.unavailable = {k: reason_of(failure, nxt) for k in net_gauges.KEYS}
        state.stop = StopStatus(state="cannot_measure", reason=failure or "No gauge could be measured. " + " ".join(
            f"{k.capitalize()}: {v}" for k, v in state.unavailable.items()))
        state.round_open = False
        state.next_step = "Fix the cause shown on each gauge, then press Go on."
        return state

    def _problem(self, issue: int) -> str | None:
        """Why a ticket of the net needs a person (failed, cancelled, asks a question), when the env can tell."""
        ask = getattr(self.env, "child_problem", None)
        if ask is None:
            return None
        try:
            return ask(issue)
        except Exception:  # noqa: BLE001 - a hint for the page; never stops the step
            log.warning("could not read the runs of #%s", issue, exc_info=True)
            return None

    def _add_note(self, issue: int, notes: list[str]) -> None:
        """Put what the passes found (a PR whose scenarios fail) at the head of the next step's text."""
        with self._lock:
            state = self.get(issue)
            if state.stop.state != "running":
                return
            state.next_step = f"{'; '.join(notes[:3])}. {state.next_step}".strip()
            self._save(state)

    def _passes(self, pending: list[ChildTicket]) -> list[str]:
        """Run the changed scenarios of each net ticket's PR three times and write `<n>.passes` (outside every lock).
        Returns what a person must hear: the PRs whose scenarios fail or could not be run."""
        record = getattr(self.env, "record_passes", None)
        notes: list[str] = []
        if record is None:
            return notes
        for c in pending:
            if self._cancelled():
                break
            try:
                done = record(c.issue, c.pr)
            except TreeError as exc:
                notes.append(f"the scenarios of #{c.issue} could not be run ({exc}); it is tried again at the next check")
            except Exception:  # noqa: BLE001 - one PR that cannot be run must not stop the rest
                log.warning("could not run the passes of #%s", c.issue, exc_info=True)
            else:
                if done is not None and done[0] < net_gate.REQUIRED_PASSES:
                    notes.append(f"the scenarios of #{c.issue} failed at {done[1][:7]}: open it and fix them, or close it")
        return notes

    def mark_result_sent(self, issue: int) -> None:
        with self._lock:
            state = self.get(issue)
            if not state.result_sent:
                state.result_sent = True
                self._save(state)

    def note_queue_errors(self, issue: int, errors: list[str]) -> None:
        """A ticket that could not be queued is a reason the net waits: it is on the page."""
        with self._lock:
            state = self.get(issue)
            state.next_step = "Could not start " + "; ".join(errors[:3]) + ". It is tried again at the next check."
            self._save(state)

    # -- pause and go on (a person) -----------------------------------------------------------
    def pause(self, issue: int) -> NetLoopState:
        with self._lock:
            state = self._controllable(issue)
            state.user_paused = True
            state.paused_reason = "user"
            state.stop = StopStatus(state="paused", reason="You paused the net. Running tickets finish; nothing new is measured or filed.")
            state.next_step = "Press Go on to continue."
            return self._save(state)

    def resume(self, issue: int) -> NetLoopState:
        with self._lock:
            state = self._controllable(issue, allow_held=True)
            state.user_paused = False
            if state.paused_reason == "user":
                state.paused_reason = None
            if state.stop.state in ("paused", "cannot_measure"):
                state.stop = StopStatus(state="running")
            state.next_step = "The next step starts in a moment."
            return self._save(state)

    def _controllable(self, issue: int, allow_held: bool = False) -> NetLoopState:
        view = self.service.get(issue)
        if view.state != "approved":
            raise NetError(409, "the net is not approved", "not_approved")
        state = self.get(issue)
        if state.stop.state in TERMINAL or (state.stop.state == "cannot_measure" and not allow_held):
            raise NetError(409, "the net has finished", "net_finished")
        return state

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

    @staticmethod
    def _only(view: NetView) -> list[str]:
        """The folders and paths surfaces are judged in: the net's scope, narrowed by "Check new routes in"."""
        scope = view.paths if view.scope == "paths" else ([view.area] if view.scope == "area" else [])
        folders = [f.strip().strip("/") for f in view.check_folders if f.strip().strip("/")]
        if not folders:
            return scope
        if not scope:
            return folders
        inside = lambda a, b: a == b or a.startswith(b.rstrip("/") + "/")  # noqa: E731
        both = [f for f in folders if any(inside(f, p.rstrip("/")) for p in scope)] + [p for p in scope if any(inside(p.rstrip("/"), f) for f in folders)]
        return sorted(set(both)) or [".no-folder-is-checked"]  # an empty overlap scans nothing (an empty list would scan all)

    def _items(self, view: NetView, cfg: NetConfig, state: NetLoopState, root: Path | None = None) -> list[SurfaceItem]:
        root = root or self.project.root
        items = scan_surfaces(root, source_files(root), cfg.folder, self._only(view))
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

    def _measure(self, state: NetLoopState, view: NetView, cfg: NetConfig) -> Measured:
        """One round's measuring, on a snapshot and with no lock: the base branch in a checkout of its own (when the env
        makes one), else the repo. It takes minutes."""
        make = getattr(self.env, "measure_tree", None)
        with (make() if make is not None else contextlib.nullcontext(self.project.root)) as root:
            return self._measure_in(Path(root), state, view, cfg)

    def _measure_in(self, root: Path, state: NetLoopState, view: NetView, cfg: NetConfig) -> Measured:
        m = Measured(items=[])
        scratch = state.model_copy(deep=True)
        self._ingest(scratch, cfg, root)
        known_b, known_d = {b.id for b in state.bugs}, {d.id for d in state.dead_code}
        m.bugs = [b for b in scratch.bugs if b.id not in known_b]
        m.dead_code = [d for d in scratch.dead_code if d.id not in known_d]
        folder_file = f"{cfg.folder.rstrip('/')}/harness/harness.json"
        language = next((lang.language for lang in (view.survey.languages if view.survey else [])
                         if adapter_for(lang.language).reach_available), None)
        m.measured_on = getattr(self.env, "measured_on", "") or ""
        weak = state.weak
        if language is None:
            why = reason_of("there is no reach tool for this repo's languages", "the surface gauge still works; reach and mutation need Python or TypeScript code")
            m.unavailable = {"reach": why, "mutation": why}
        else:
            report = self.env.run_reach(language)
            if report is None:
                why = getattr(self.env, "last_reach_error", None) or "the reach tool could not run"
                why = f"the reach tool could not run: {why}" if "reach tool" not in why else why
                m.unavailable = {"reach": reason_of(why, f"fix `reach.{language}` in {folder_file}; it is tried again in the next round"),
                                 "mutation": reason_of("mutation needs the reach report, which is not available", "fix the reach gauge first")}
            else:
                m.reach = net_gauges.reach_pct(language, report, self._excluded(scratch))
                if m.reach is None:
                    m.unavailable["reach"] = reason_of("the reach report holds no lines of the repo's code", "check that the reach command measures the program, not the tests")
                m.scenarios = net_check.scenario_surfaces(root / cfg.folder)
                scenario_reach = getattr(self.env, "scenario_reach", None)
                if scenario_reach is not None and m.scenarios:
                    m.reach_map = scenario_reach(language, m.scenarios)
                if adapter_for(language).mutation_available:
                    reasons: list[str] = []
                    m.mutation, m.survivors, found = self._mutation(root, language, report, len(state.rounds) + 1, reasons)
                    if m.mutation is None:
                        why = reasons[0] if reasons else "no line that the tests reach could be changed"
                        m.unavailable["mutation"] = reason_of(why, f"make `{cfg.harness_command}` pass on the base branch; it is tried again in the next round")
                    else:
                        weak = found
                else:
                    m.unavailable["mutation"] = reason_of(f"there is no mutation tool for {language}", "the other gauges still work")
        m.weak = sorted(weak)
        m.items = self._items(view, cfg, state.model_copy(update={"weak": m.weak}), root)
        if not m.items:
            where = f" in {', '.join(view.check_folders)}" if view.check_folders else ""
            m.unavailable["surface"] = reason_of(f"no route, command or page was found{where}", "check the folders under Check new routes in")
        run_programs = getattr(self.env, "run_programs", None)
        if run_programs is not None:
            m.programs = run_programs(m.scenarios)
        return m

    def _apply(self, state: NetLoopState, m: Measured, view: NetView, cfg: NetConfig) -> list[SurfaceItem]:
        """Put a round's measuring into the (fresh) record and close the round."""
        known_b, known_d = {b.id for b in state.bugs}, {d.id for d in state.dead_code}
        state.bugs += [b.model_copy(update={"ticket": None}) for b in m.bugs if b.id not in known_b]
        state.dead_code += [d for d in m.dead_code if d.id not in known_d]
        state.unavailable = m.unavailable
        if m.mutation is not None:
            state.survivors = m.survivors
        state.weak = m.weak
        state.programs = m.programs
        state.measured_on = m.measured_on
        if m.reach_map is not None:
            self._write_reach_map(m.reach_map)
        gauges = Gauges(surface=net_gauges.surface_pct(m.items), reach=m.reach, mutation=m.mutation)
        prev = state.rounds[-1].gauges if state.rounds else None
        added = sum(1 for c in state.children if c.kind != "harness" and c.status == "merged" and c.round == len(state.rounds))
        cost_before = sum(r.cost_usd for r in state.rounds)
        state.rounds.append(Round(n=len(state.rounds) + 1, scenarios_added=added, gauges=gauges, delta=net_gauges.delta(prev, gauges),
                                  cost_usd=round(state.spent_usd - cost_before, 4), at=self.env.now()))
        state.gauges = gauges
        state.round_open = False
        state.missing = self._missing(m.items, gauges, self._targets(view, cfg))
        return m.items

    @staticmethod
    def _missing(items: list[SurfaceItem], gauges: Gauges, targets: Any) -> list[str]:
        """What is still missing for the targets, in plain words."""
        out: list[str] = []
        left = [i for i in items if i.status != "covered"]
        if left:
            out.append(f"{len(left)} of {len(items)} things it does still have no test that proves them")
        for key, label in (("reach", "Code the tests run"), ("mutation", "Mistakes the tests catch")):
            value, target = getattr(gauges, key), getattr(targets, key)
            if value is not None and value < target:
                out.append(f"{label} is {value:g}%, the target is {target:g}%")
        return out

    def _write_reach_map(self, reach: dict[str, dict[str, list[str]]]) -> None:
        path = self.project.mifal_dir / "net" / net_check.REACH_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(reach, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(path)

    def _mutation(self, root: Path, language: str, report: dict, seed: int,
                  reasons: list[str]) -> tuple[float | None, list[Mutant], list[str]]:
        cands: list[Mutant] = []
        for file, lines in sorted(net_gauges.reached_lines(language, report).items()):
            path = root / file
            try:
                source = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            cands.extend(net_mutate.candidates(source, lines, file))
        if not cands:
            reasons.append("no line that the tests reach could be changed")
            return None, [], []
        judged = self.env.run_mutants(net_mutate.sample(cands, MUTANT_SAMPLE, seed))
        score = net_mutate.score(judged)
        if score is None:
            why = getattr(self.env, "last_mutation_error", None)
            if why:
                reasons.append(why)
            return None, [], []
        survivors = [m for m in judged if m.killed is False]
        return score, survivors, sorted({s for m in survivors for s in m.reached_by})

    # -- findings (R46, R47) ----------------------------------------------------------------
    def _ingest(self, state: NetLoopState, cfg: NetConfig, root: Path | None = None) -> None:
        path = (root or self.project.root) / cfg.folder / FINDINGS_FILE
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
        with self._lock:
            state = self.get(issue)
            self._find(state, "dead", ident).status = "confirmed"
            return self._save(state)

    def reject_dead_code(self, issue: int, ident: str) -> NetLoopState:
        """The code is live after all: it counts toward reach again and a gap ticket asks for a scenario that reaches it."""
        with self._lock:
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
        with self._lock:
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

        with self._lock:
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
