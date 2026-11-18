"""Rebuilding a run's frontier from its steps: crash recovery and resume-from-failed-step (docs/phase2.md §5.6, §8)."""

from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass, field

from ..schemas import Activation, Factory, JoinState, RunRecord, StepRecord
from .executor import FactoryGraph
from .paths import RuntimePaths
from .runindex import RunIndex, append_event, now_iso, save_record

log = logging.getLogger("mifal.runtime")


def activation_of(step: StepRecord) -> Activation:
    return Activation(node_id=step.node_id, via_edge=step.via_edge, parents=list(step.parents), group=step.group)


def recover_interrupted(paths: RuntimePaths, index: RunIndex) -> list[RunRecord]:
    """Runs left `running` by a dead process: mark their running steps interrupted and re-queue the activations.

    The runs keep status `running`; the scheduler resumes them from the persisted frontier.
    """
    recovered: list[RunRecord] = []
    for record in index.active():
        if record.status != "running":
            continue
        for step in record.steps:
            if step.status == "running":
                step.status = "interrupted"
                step.finished_at = now_iso()
                step.summary = step.summary or "interrupted"
                record.frontier.insert(0, activation_of(step))
        record.active = []
        append_event(paths, record.ticket, record.seq, "run.resumed", "Run resumed after the runtime restarted")
        save_record(paths, record)
        index.upsert(record)
        recovered.append(record)
        log.info("recovered run %s/%s (%d activations)", record.ticket, record.seq, len(record.frontier))
    return recovered


@dataclass
class ResumePlan:
    failed: StepRecord
    copied: list[StepRecord]
    frontier: list[Activation]
    joins: dict[str, JoinState] = field(default_factory=dict)
    retries: dict[str, int] = field(default_factory=dict)


def _is_finished(step: StepRecord) -> bool:
    return step.status == "succeeded" or (step.status == "failed" and step.outcome is not None and step.error is None)


def failed_step(old: RunRecord) -> StepRecord | None:
    if old.error and old.error.step:
        found = next((s for s in old.steps if s.id == old.error.step), None)
        if found:
            return found
    candidates = [s for s in old.steps if s.status in ("failed", "cancelled", "interrupted") and not _is_finished(s)]
    return min(candidates, key=lambda s: s.index, default=None)


def plan_resume(old: RunRecord, factory: Factory | None) -> ResumePlan:
    """Which finished steps carry over, what runs next, and the retry/join state as it was before the failed step."""
    failed = failed_step(old)
    if failed is None:
        raise ValueError("nothing to resume")
    copied = sorted((s for s in old.steps if s.index < failed.index and _is_finished(s)), key=lambda s: s.index)
    copied_ids = {s.id for s in copied}
    frontier = [activation_of(failed)]
    if failed.group:  # parallel siblings that did not finish run again with it
        frontier += [
            activation_of(s) for s in sorted(old.steps, key=lambda s: s.index)
            if s.id != failed.id and s.id not in copied_ids and s.group == failed.group
        ]
    plan = ResumePlan(failed=failed, copied=copied, frontier=frontier)
    if factory is not None:
        graph = FactoryGraph(factory)
        for s in copied:
            if s.node_type == "join":
                plan.joins[s.node_id] = JoinState()
            for e in graph.out.get(s.node_id, []):
                if e.outcome != s.outcome:
                    continue
                if e.max_retries is not None:
                    plan.retries[e.id] = plan.retries.get(e.id, 0) + 1
                if graph.nodes[e.target].type == "join":
                    plan.joins.setdefault(e.target, JoinState()).arrived.append(s.id)
    return plan


def copy_step_folders(paths: RuntimePaths, old: RunRecord, new: RunRecord, steps: list[StepRecord]) -> None:
    for s in steps:
        src = paths.step_dir(old.ticket, old.seq, s.id)
        if src.is_dir():
            shutil.copytree(src, paths.step_dir(new.ticket, new.seq, s.id), dirs_exist_ok=True)
