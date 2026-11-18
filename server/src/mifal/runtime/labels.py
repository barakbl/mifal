"""Label policy (docs/phase2.md §4): which GitHub labels a run adds and removes, and their colours."""

from __future__ import annotations

from dataclasses import dataclass

from ..schemas import EndNode, Factory, StartNode
from .ports import LabelSpec

IN_PROGRESS = "mifal:in-progress"
FAILED = "mifal:failed"
DEFAULT_TRIGGER = "mifal:ready"
DEFAULT_FINAL = "mifal:done"

_COLORS = {"trigger": "0e8a16", "in_progress": "1d76db", "edge": "c5def5", "final": "5319e7", "failed": "d93f0b"}


@dataclass(frozen=True)
class LabelChange:
    add: tuple[str, ...] = ()
    remove: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.add or self.remove)


def trigger_label(factory: Factory | None) -> str:
    for n in factory.nodes if factory else []:
        if isinstance(n, StartNode):
            return n.trigger_label
    return DEFAULT_TRIGGER


def final_label(factory: Factory | None) -> str | None:
    for n in factory.nodes if factory else []:
        if isinstance(n, EndNode):
            return n.final_label
    return DEFAULT_FINAL


def required_labels(factory: Factory | None) -> list[LabelSpec]:
    """Every label the factory can apply, with colours, for `ensure_labels`."""
    specs: dict[str, LabelSpec] = {}

    def add(name: str | None, color: str, description: str) -> None:
        if name:
            specs.setdefault(name, (name, color, description))

    add(trigger_label(factory), _COLORS["trigger"], "mifal: queued for the factory")
    add(IN_PROGRESS, _COLORS["in_progress"], "mifal: a run is active")
    add(final_label(factory), _COLORS["final"], "mifal: pull request opened")
    add(FAILED, _COLORS["failed"], "mifal: run failed or was cancelled")
    for e in factory.edges if factory else []:
        add(e.label, _COLORS["edge"], "mifal: progress")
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
