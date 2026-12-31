"""Rebuilding a run's frontier from its steps: crash recovery and resume-from-failed-step (docs/phase2.md §5.6, §8)."""

from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass, field
from datetime import datetime

from .states import is_executing, is_resumable_step
from ..schemas import Activation, JoinState, RunRecord, StepRecord, WorkflowGraph
from .executor import RunGraph, initial_frontier
from .paths import PROMPT_MD, TRACE_JSONL, RuntimePaths
from .runindex import RunIndex, append_event, now_iso, save_record

log = logging.getLogger("mifal.runtime")


def activation_of(step: StepRecord) -> Activation:
    return Activation(node_id=step.node_id, via_edge=step.via_edge, parents=list(step.parents), group=step.group)


def _elapsed_ms(started: str | None, finished: str) -> int | None:
    try:
        a, b = datetime.fromisoformat(started or ""), datetime.fromisoformat(finished)
    except ValueError:
        return None
    return max(0, int((b - a).total_seconds() * 1000))


def interrupt_running_steps(paths: RuntimePaths, record: RunRecord) -> int:
    """Mark the record's running steps `interrupted` and put their activations back on the frontier."""
    n = 0
    for ls in record.lane_steps:  # #1583: a lane's step that was running goes on from where it is
        if ls.status == "running":
            ls.status = "interrupted"
    for step in sorted(record.steps, key=lambda s: s.index, reverse=True):
        if step.status != "running":
            continue
        step.status = "interrupted"
        step.finished_at = now_iso()
        step.duration_ms = _elapsed_ms(step.started_at, step.finished_at)
        step.summary = step.summary or "interrupted"
        step_dir = paths.step_dir(record.ticket, record.seq, step.id)
        step.files.trace = TRACE_JSONL if (step_dir / TRACE_JSONL).is_file() else None
        step.files.prompt = PROMPT_MD if (step_dir / PROMPT_MD).is_file() else None
        record.frontier.insert(0, activation_of(step))
        n += 1
    record.active = []
    return n


def mark_stopped(paths: RuntimePaths, index: RunIndex, record: RunRecord) -> None:
    """Graceful shutdown: a running run becomes `interrupted` (files tell the truth while no engine runs it)."""
    if record.status != "running":
        return
    interrupt_running_steps(paths, record)
    record.status = "interrupted"
    append_event(paths, record.ticket, record.seq, "info", "Run interrupted: the runtime stopped; it resumes on restart")
    save_record(paths, record)
    index.upsert(record)


def recover_interrupted(paths: RuntimePaths, index: RunIndex) -> list[RunRecord]:
    """Runs left `running` by a dead process (or `interrupted` by a graceful stop) continue where they were.

    Running steps become `interrupted` and their activations are re-queued; the run goes back to `running` and the
    scheduler resumes it from the persisted frontier.
    """
    recovered: list[RunRecord] = []
    for record in index.active():
        if not is_executing(record.status):
            continue
        interrupt_running_steps(paths, record)
        record.status = "running"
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
    # a skipped check (no command for its kind) passed through: its outgoing edge was followed
    return step.status == "succeeded" or (step.status == "skipped" and step.outcome is not None) or (step.status == "failed" and step.outcome is not None and step.error is None)


def failed_step(old: RunRecord) -> StepRecord | None:
    if old.error and old.error.step:
        found = next((s for s in old.steps if s.id == old.error.step), None)
        if found:
            return found
    candidates = [s for s in old.steps if is_resumable_step(s.status) and not _is_finished(s)]
    return min(candidates, key=lambda s: s.index, default=None)


def plan_resume(old: RunRecord, workflow: WorkflowGraph | None) -> ResumePlan:
    """Which finished steps carry over, what runs next, and the retry state as it was before the failed step.

    The finished steps that started before the failed step are copied. The new frontier is every activation those
    steps produced that no copied step consumed: the failed step itself, its parallel siblings, and any other branch
    that was in flight (or not yet started) when the run stopped. Join arrivals are re-queued the same way, so a join
    fires once every branch is back.
    """
    failed = failed_step(old)
    if failed is None:
        raise ValueError("nothing to resume")
    copied = sorted((s for s in old.steps if s.index < failed.index and _is_finished(s)), key=lambda s: s.index)
    plan = ResumePlan(failed=failed, copied=copied, frontier=[])
    if workflow is None:  # no graph to replay (explore runs): re-run the failed step and its siblings
        copied_ids = {s.id for s in copied}
        plan.frontier = [activation_of(failed)] + [
            activation_of(s) for s in sorted(old.steps, key=lambda s: s.index)
            if failed.group and s.id != failed.id and s.id not in copied_ids and s.group == failed.group
        ]
        return plan
    graph = RunGraph(workflow)
    by_id = {s.id: s for s in old.steps}
    # A step that failed on the way (a check timeout, an environment problem) is not copied, but the steps after it
    # handled it, so the activation it took is consumed too. Counting only copied steps re-queued the edge into each
    # such check, and a resume ran several copies of one check at once.
    has_children = {p for s in old.steps for p in s.parents}
    handled = [s for s in old.steps if s.index < failed.index and s.status == "failed" and s.id in has_children]
    consumed = {(p, s.node_id) for s in [*copied, *handled] for p in s.parents}
    seen: set[tuple[str, str | None, tuple[str, ...]]] = set()

    def push(act: Activation) -> None:
        key = (act.node_id, act.via_edge, tuple(act.parents))
        if key not in seen:
            seen.add(key)
            plan.frontier.append(act)

    for s in copied:
        if s.node_type == "check" and s.failure_category == "environment":
            continue  # phase 6: an environment problem never traversed an edge; the repair or retry re-runs the check
        if _no_progress_coder(s, by_id):
            continue  # the executor turned it into an environment problem instead of following its edge
        env_review = s.node_type == "review" and s.review is not None and s.review.kind == "environment"
        if s.node_type == "repair" or env_review:
            # an applied repair or an answered environment review re-activated its target (a check node, or setup);
            # a repair that fixed nothing went on to an environment review instead
            if s.node_type == "repair" and not (s.repair is not None and s.repair.applied):
                continue
            target = s.review.target if env_review and s.review is not None else s.node_id
            if target and (s.id, target) not in consumed:
                push(Activation(node_id=target, parents=[s.id]))
            continue
        edges = [e for e in graph.out.get(s.node_id, []) if e.outcome == s.outcome]
        group = f"{s.id}:{s.outcome}" if len(edges) > 1 else None
        for e in edges:
            if e.max_retries is not None:
                plan.retries[e.id] = plan.retries.get(e.id, 0) + 1
            if (s.id, e.target) not in consumed:
                push(Activation(node_id=e.target, via_edge=e.id, parents=[s.id], group=group))
    if not copied:
        for act in initial_frontier(workflow, old.kind):
            push(act)
    elif not any(a.node_id == failed.node_id for a in plan.frontier):
        push(activation_of(failed))  # e.g. an environment review whose check was not copied: run that check again
    return plan


def _no_progress_coder(step: StepRecord, by_id: dict[str, StepRecord]) -> bool:
    """Mirrors RunExecutor._no_progress: a Coder that ran after a failed check and committed nothing."""
    if step.role != "coder" or step.commit is not None or step.status != "succeeded" or not step.parents:
        return False
    parent = by_id.get(step.parents[0])
    return parent is not None and parent.node_type == "check" and parent.outcome == "fail" and parent.node_id != step.node_id


def copy_step_folders(paths: RuntimePaths, old: RunRecord, new: RunRecord, steps: list[StepRecord]) -> None:
    for s in steps:
        src = paths.step_dir(old.ticket, old.seq, s.id)
        if src.is_dir():
            shutil.copytree(src, paths.step_dir(new.ticket, new.seq, s.id), dirs_exist_ok=True)
