"""The Lab's blocks (#1460, docs/lab.md "Blocks"): everything a Trial can replay, change and count, described in one place.

Three kinds, each a registry read at call time (so a test adds a made-up block with `monkeypatch.setitem` and removes it again):

- a **step** (`STEPS`): what is replayed, today the Planner;
- a **change** (`CHANGES`): what is different between side A and side B, the step it belongs to, a plain name, one sentence, the
  type of its value, the allowed values, and the code that applies it to one side (`apply`);
- a **measure** (`MEASURES`): what is counted, the step, a plain name, one sentence, the unit, the direction (higher or lower is
  better), the usual spread when it is known, and its limit note ("what this does not say").

The Trial's checks, its template, its errors, its estimate, the verdict, the CLI, the page and an agent read this module. It is
pure: it imports neither `lab` nor `lab_trial` (they import it), and a parser raises `BlockError`, which the caller turns into
its own refusal. Blocks are part of mifal's code; a user cannot add one by a file."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass
from typing import Any, Callable

from . import models

CHANGE_TYPES = ("choice", "number", "text", "on_off")
DIRECTIONS = ("higher", "lower")
FRACTION = "fraction"  # the unit of a measure between 0 and 1: the page shows it as points, the CLI as 0.00


class BlockError(ValueError):
    """A value a block cannot take: `what` is wrong, `next` says what to do. The caller makes its own error of it."""

    def __init__(self, what: str, next_: str) -> None:
        super().__init__(what)
        self.what = what
        self.next = next_


@dataclass(frozen=True)
class Step:
    id: str
    name: str
    sentence: str


@dataclass(frozen=True)
class Change:
    """One thing that can differ between the two sides.

    `names` are the settings of a side the change names (`model`, `effort`, or its own key): both sides must give them, and they
    must differ. A setting a change does not name is equal on both sides. `touches` are the `AgentRequest` fields that differ
    between the two requests (a test checks that nothing else does). `parse(value, name)` turns a bare value of a side into its
    settings, or raises `BlockError`. `apply(request, settings)` returns the request of one side."""

    id: str
    step: str
    name: str
    sentence: str
    type: str
    names: tuple[str, ...]
    touches: tuple[str, ...]
    parse: Callable[[Any, str], dict[str, Any]]
    apply: Callable[[Any, dict[str, Any]], Any]
    values: tuple[tuple[str, str], ...] = ()  # (value, label) the page offers
    open: bool = False  # other values are accepted too (a model id)
    combines: tuple[str, ...] = ()  # the changes this one makes at once


@dataclass(frozen=True)
class Measure:
    """One thing that is counted for each side of a ticket. `value(side_result)` reads it from what a side's job returned."""

    id: str
    step: str
    name: str
    sentence: str
    unit: str
    direction: str
    limit_note: str
    value: Callable[[dict[str, Any]], float]
    spread: float | None = None  # the usual standard deviation of the difference per ticket, when it is known

    @property
    def lower_is_better(self) -> bool:
        return self.direction == "lower"


# -- the Planner ---------------------------------------------------------------------------------------------------------------

#: the efforts a Planner can think with, as the page names them
EFFORT_LABELS: dict[str, str] = {
    "low": "Low effort", "medium": "Medium effort", "high": "High effort", "xhigh": "Extra high effort", "max": "Max effort",
}

LIMIT_NOTE = (
    "File match only says whether the plan named the right files. It does not say whether the code that followed was good. "
    "The merged files were written by following an older plan, so this measure leans to the kind of Planner that wrote it."
)

_WORD = "write it as sonnet, or {model: opus, effort: high}"


def _word_error(name: str) -> BlockError:
    return BlockError(f"change.{name} must be a word or {{model, effort}}", _WORD)


def _parse_model(value: Any, name: str) -> dict[str, Any]:
    if isinstance(value, str):
        return {"model": value}
    raise _word_error(name)


def _parse_effort(value: Any, name: str) -> dict[str, Any]:
    if isinstance(value, str):
        return {"effort": value}
    raise _word_error(name)


def _parse_both(value: Any, name: str) -> dict[str, Any]:
    if isinstance(value, str):
        raise BlockError(f"change.{name} must name both the model and the effort", "write it as {model: opus, effort: high}")
    raise _word_error(name)


def _apply_model(request: Any, settings: dict[str, Any]) -> Any:
    return dataclasses.replace(request, model=settings["model"])


def _apply_effort(request: Any, settings: dict[str, Any]) -> Any:
    return dataclasses.replace(request, effort=settings["effort"])


def _apply_both(request: Any, settings: dict[str, Any]) -> Any:
    return dataclasses.replace(request, model=settings["model"], effort=settings["effort"])


def file_match_value(result: dict[str, Any]) -> float:
    """How well the plan names the files the merged change touched, 0 to 1 (`lab_match`)."""
    return float(result["file_match"])


def _models() -> tuple[tuple[str, str], ...]:
    return tuple((i, models.label_of(i)) for i in models.known_ids())


STEPS: dict[str, Step] = {
    "planner": Step("planner", "The Planner", "The Planner step of an old ticket is replayed."),
}

CHANGES: dict[str, Change] = {
    c.id: c
    for c in (
        Change(
            "planner_model", "planner", "The model", "Which model the Planner uses.", "choice", ("model",), ("model",),
            _parse_model, _apply_model, values=_models(), open=True,
        ),
        Change(
            "planner_effort", "planner", "The effort", "How hard the Planner thinks.", "choice", ("effort",), ("effort",),
            _parse_effort, _apply_effort, values=tuple(EFFORT_LABELS.items()),
        ),
        Change(
            "planner_model_effort", "planner", "The model and the effort", "Both at once: which model the Planner uses and how hard it thinks.",
            "choice", ("model", "effort"), ("model", "effort"), _parse_both, _apply_both, combines=("planner_model", "planner_effort"),
        ),
    )
}

MEASURES: dict[str, Measure] = {
    m.id: m
    for m in (
        Measure(
            "file_match", "planner", "File match", "How well the plan names the files the merged change touched.", FRACTION, "higher",
            LIMIT_NOTE, file_match_value, spread=0.29,
        ),
        Measure(
            "right_files", "planner", "Right files", "The same number as file match, under its older name.", FRACTION, "higher",
            LIMIT_NOTE, file_match_value, spread=0.29,
        ),
    )
}

DEFAULT_MEASURE = "file_match"


# -- reading the catalog -------------------------------------------------------------------------------------------------------


def change(id_: Any) -> Change | None:
    return CHANGES.get(id_) if isinstance(id_, str) else None


def measure(id_: Any) -> Measure | None:
    return MEASURES.get(id_) if isinstance(id_, str) else None


def changes(step: str | None = None) -> list[Change]:
    return [c for c in CHANGES.values() if step is None or c.step == step]


def measures(step: str | None = None) -> list[Measure]:
    return [m for m in MEASURES.values() if step is None or m.step == step]


def step_ids() -> tuple[str, ...]:
    return tuple(STEPS)


def measure_or_default(id_: Any) -> Measure:
    """The measure a stored experiment names. A read path never raises: an id that is no longer in the catalog reads as file match."""
    return measure(id_) or MEASURES[DEFAULT_MEASURE]


def ref(m: Measure) -> dict[str, Any]:
    """The short form of a measure that an experiment shows (`measure` of its detail)."""
    return {"id": m.id, "name": m.name, "unit": m.unit, "direction": m.direction}


def catalog() -> dict[str, Any]:
    """The whole catalog as `GET /lab/blocks` and `mifal lab blocks --json` show it."""
    return {
        "steps": [{"id": s.id, "name": s.name, "sentence": s.sentence} for s in STEPS.values()],
        "changes": [
            {
                "id": c.id, "step": c.step, "name": c.name, "sentence": c.sentence, "type": c.type,
                "values": [{"value": v, "label": label} for v, label in c.values], "open": c.open, "combines": list(c.combines),
            }
            for c in CHANGES.values()
        ],
        "measures": [
            {**ref(m), "step": m.step, "sentence": m.sentence, "spread": m.spread, "limit_note": m.limit_note}
            for m in MEASURES.values()
        ],
    }
