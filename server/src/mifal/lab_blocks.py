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
    hidden: tuple[str, ...] = ()  # settings that travel with a side but are never shown as a setting (the text of instructions)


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


@dataclass(frozen=True)
class Number:
    """A number the Trial stores for each side of a ticket. A measure can be one of them, or one divided by another (#1461).
    `per` is how one unit of it is called in a ratio ("cost per right file")."""

    id: str
    name: str
    unit: str
    direction: str
    per: str
    value: Callable[[dict[str, Any]], float]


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


def _cost(result: dict[str, Any]) -> float:
    return float(result["cost_usd"])


def _minutes(result: dict[str, Any]) -> float:
    return float(result["minutes"])


def _turns(result: dict[str, Any]) -> float:
    return float(result["turns"])


def _recall(result: dict[str, Any]) -> float:
    return float(result["recall"])


def _precision(result: dict[str, Any]) -> float:
    return float(result["precision"])


def _hits(result: dict[str, Any]) -> float:
    return float(len(result["hit"]))


COST_NOTE = (
    "Cost, time and turns do not say whether the plan is good. A cheap plan that names the wrong files is no win: "
    "read file match next to it."
)

BRAIN = "brain_notes"
INSTRUCTIONS_LABEL_MAX = 60
TURNS_MIN, TURNS_MAX = 1, 500


def _parse_brain(value: Any, name: str) -> dict[str, Any]:
    if isinstance(value, bool):
        return {BRAIN: value}
    raise BlockError(f"change.{name} must be on or off (true or false)", "write true for the prompt with the brain notes, false without")


def _apply_brain(request: Any, settings: dict[str, Any]) -> Any:
    """Side with notes: the saved prompt as it was. Side without: the same prompt without the section "Brain briefing"."""
    if settings[BRAIN]:
        return request
    from . import lab_brain

    cut, why = lab_brain.cut(request.prompt)
    if cut is None:
        raise RuntimeError(f"the brain section cannot be cut out of the saved prompt ({why})")
    return dataclasses.replace(request, prompt=cut)


def _parse_instructions(value: Any, name: str) -> dict[str, Any]:
    if isinstance(value, str) and value.strip():
        return {"instructions": value.strip()}
    raise BlockError(f"change.{name} must name the instructions", "write today, commit:<sha> or {text, name}")


def _apply_instructions(request: Any, settings: dict[str, Any]) -> Any:
    """The system prompt of the side is built from its text by the runner (`lab_trial`), which puts it in `system_prompt`."""
    return dataclasses.replace(request, system_prompt=settings["system_prompt"])


def _parse_turns(value: Any, name: str) -> dict[str, Any]:
    if isinstance(value, int) and not isinstance(value, bool) and TURNS_MIN <= value <= TURNS_MAX:
        return {"max_turns": value}
    raise BlockError(f"change.{name} must be a whole number from {TURNS_MIN} to {TURNS_MAX}", "write the most turns the Planner may take")


def _apply_turns(request: Any, settings: dict[str, Any]) -> Any:
    return dataclasses.replace(request, max_turns=settings["max_turns"])


def _models() -> tuple[tuple[str, str], ...]:
    return tuple((i, models.label_of(i)) for i in models.known_ids())


NUMBERS: dict[str, Number] = {
    n.id: n
    for n in (
        Number("cost_usd", "Cost", "USD", "lower", "dollar", _cost),
        Number("minutes", "Minutes", "minutes", "lower", "minute", _minutes),
        Number("turns", "Turns", "turns", "lower", "turn", _turns),
        Number("file_match", "File match", FRACTION, "higher", "point of file match", file_match_value),
        Number("recall", "Recall", FRACTION, "higher", "point of recall", _recall),
        Number("precision", "Precision", FRACTION, "higher", "point of precision", _precision),
        Number("hits", "Right files", "files", "higher", "right file", _hits),
    )
}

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
        Change(
            "planner_brain_notes", "planner", "The brain notes", "With or without the section \"Brain briefing\" in the Planner's prompt.",
            "on_off", (BRAIN,), ("prompt",), _parse_brain, _apply_brain,
        ),
        Change(
            "planner_instructions", "planner", "The instructions", "Which text the Planner's instructions have: today's, an older one, or a file.",
            "text", ("instructions",), ("system_prompt",), _parse_instructions, _apply_instructions, hidden=("source", "ref", "text"),
        ),
        Change(
            "planner_turns", "planner", "The turn limit", "How many turns the Planner may take.", "number", ("max_turns",), ("max_turns",),
            _parse_turns, _apply_turns,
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
        Measure("cost_usd", "planner", "Cost", "What a plan cost.", "USD", "lower", COST_NOTE, _cost),
        Measure("minutes", "planner", "Minutes", "How long a plan took.", "minutes", "lower", COST_NOTE, _minutes),
        Measure("turns", "planner", "Turns", "How many turns a plan took.", "turns", "lower", COST_NOTE, _turns),
    )
}

DEFAULT_MEASURE = "file_match"


# -- reading the catalog -------------------------------------------------------------------------------------------------------


def change(id_: Any) -> Change | None:
    return CHANGES.get(id_) if isinstance(id_, str) else None


def number(id_: Any) -> Number | None:
    return NUMBERS.get(id_) if isinstance(id_, str) else None


def ratio(id_: Any) -> Measure | None:
    """The measure `<number>/<number>` ("cost_usd/hits": cost per right file), or None. Both must be numbers the Trial stores, and
    their directions must be opposite, which fixes the way the ratio is better: the direction of the first. A zero divisor gives
    no value (the ticket is left out, with that reason)."""
    if not isinstance(id_, str) or id_.count("/") != 1:
        return None
    top, bottom = (number(x) for x in id_.split("/"))
    if top is None or bottom is None or top.id == bottom.id or top.direction == bottom.direction:
        return None

    def value(result: dict[str, Any]) -> float:
        divisor = bottom.value(result)
        if divisor == 0:
            raise ValueError(f"{bottom.id} is 0")
        return top.value(result) / divisor

    name = f"{top.name} per {bottom.per}"
    note = (f"{name} divides {top.name.lower()} by {bottom.name.lower()}. A ticket where {bottom.name.lower()} is 0 has no value and is left out. "
            + COST_NOTE)
    return Measure(id_, "planner", name, f"{top.name} divided by {bottom.name.lower()}.", f"{top.name.lower() if top.unit == FRACTION else top.unit} per {bottom.per}", top.direction, note, value)


def measure(id_: Any) -> Measure | None:
    if not isinstance(id_, str):
        return None
    return MEASURES.get(id_) or ratio(id_)


def changes(step: str | None = None) -> list[Change]:
    return [c for c in CHANGES.values() if step is None or c.step == step]


def numbers() -> list[Number]:
    return list(NUMBERS.values())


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
        "numbers": [{"id": n.id, "name": n.name, "unit": n.unit, "direction": n.direction} for n in NUMBERS.values()],
    }
