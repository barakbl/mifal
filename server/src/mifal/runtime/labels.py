"""Label policy (docs/phase2.md §4): which GitHub labels a run adds and removes, and their colours."""

from __future__ import annotations

from dataclasses import dataclass

from ..schemas import EndNode, StartNode, WorkflowGraph
from ..workflows import claim_label
from .ports import LabelSpec

IN_PROGRESS = "mifal:in-progress"
FAILED = "mifal:failed"
DEFAULT_TRIGGER = "mifal:ready"
DEFAULT_FINAL = "mifal:done"

_COLORS = {
    "trigger": "0e8a16", "in_progress": "1d76db", "edge": "c5def5", "final": "5319e7", "failed": "d93f0b",
    "claim": "bfdadc",
}


@dataclass(frozen=True)
class LabelChange:
    add: tuple[str, ...] = ()
    remove: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.add or self.remove)


def trigger_label(graph: WorkflowGraph | None) -> str:
    for n in graph.nodes if graph else []:
        if isinstance(n, StartNode):
            return n.trigger_label
    return DEFAULT_TRIGGER


def final_label(graph: WorkflowGraph | None) -> str | None:
    for n in graph.nodes if graph else []:
        if isinstance(n, EndNode):
            return n.final_label
    return DEFAULT_FINAL


def required_labels(graphs: list[WorkflowGraph], claim_ids: list[str] | None = None) -> list[LabelSpec]:
    """Every label the active workflows can apply, with colours, for `ensure_labels`.

    `graphs`: the active versions' graphs ([] still yields the default trigger and the fixed labels);
    `claim_ids`: the workflows whose `mifal:wf:<id>` claim label must exist."""
    specs: dict[str, LabelSpec] = {}

    def add(name: str | None, color: str, description: str) -> None:
        if name:
            specs.setdefault(name, (name, color, description))

    for g in graphs or [None]:  # type: ignore[list-item]
        add(trigger_label(g), _COLORS["trigger"], "mifal: queued for a workflow")
        add(final_label(g), _COLORS["final"], "mifal: pull request opened")
        for e in g.edges if g else []:
            add(e.label, _COLORS["edge"], "mifal: progress")
    add(IN_PROGRESS, _COLORS["in_progress"], "mifal: a run is active")
    add(FAILED, _COLORS["failed"], "mifal: run failed or was cancelled")
    for wid in claim_ids or []:
        add(claim_label(wid), _COLORS["claim"], "mifal: claimed by a workflow")
    return list(specs.values())


def on_start(trigger: str, final: str | None = None) -> LabelChange:
    """A run starts: in progress; drop the trigger, a previous failure and a previous success (feedback runs)."""
    return LabelChange(add=(IN_PROGRESS,), remove=tuple(x for x in (trigger, FAILED, final) if x))


def on_edge(held: list[str], label: str) -> LabelChange:
    """An edge label replaces the previous edge label (everything held except in-progress)."""
    old = tuple(h for h in held if h not in (IN_PROGRESS, label))
    return LabelChange(add=() if label in held else (label,), remove=old)


def on_success(held: list[str], final: str | None) -> LabelChange:
    return LabelChange(add=(final,) if final else (), remove=tuple(h for h in held if h != final))


def on_failure(held: list[str], trigger: str) -> LabelChange:
    """Failure or cancel: drop everything this run holds (and the trigger, so sync does not requeue it)."""
    return LabelChange(add=(FAILED,), remove=(*held, trigger))


def apply(held: list[str], change: LabelChange) -> list[str]:
    """The labels a run holds after `change`."""
    out = [h for h in held if h not in change.remove]
    out.extend(a for a in change.add if a not in out)
    return out


# ---- phase 5 (docs/research-review.md §9) — STUBS: S2 implements ------------------------------------

RISK_PREFIX = "mifal:risk:"
NEEDS_INPUT = "mifal:needs-input"


def risk_label(level: str) -> str:
    return f"{RISK_PREFIX}{level}"


def on_risk(held: list[str], level: str) -> LabelChange:
    """Add `mifal:risk:<level>`, remove the other two risk labels. Risk labels outlive the run."""
    raise NotImplementedError


def on_wait(held: list[str]) -> LabelChange:
    """The run parks at a User review: add `mifal:needs-input`."""
    raise NotImplementedError


def on_continue(held: list[str]) -> LabelChange:
    """The run continues (answered / closed / cancelled): remove `mifal:needs-input`."""
    raise NotImplementedError
