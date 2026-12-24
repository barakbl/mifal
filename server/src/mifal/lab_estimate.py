"""The estimate of a Planner Trial before it is approved (#1388, docs/lab.md "The estimate"): what the two sides will cost in
dollars and take in hours, from the past Planner steps of this repo with that model and effort; with fewer than 5 of them, from
the price ratio of the models. It says which of the two it used. Reading only: no model runs."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from .agents import load_agent_meta
from .config import Project
from .db import LabExperimentRow
from .model_override import MIN_SAMPLES, PRICE_RATIO, WINDOW
from .runtime.coder_tip import family
from .runtime.paths import RuntimePaths


@dataclass(frozen=True)
class Sample:
    started_at: str
    model: str
    effort: str | None
    cost_usd: float
    minutes: float | None


def samples(paths: RuntimePaths) -> list[Sample]:
    """Every priced Planner step of this repo's runs of a known model family, oldest first. Kept per full model id, so that
    two versions of a model are never averaged together."""
    out: list[Sample] = []
    for path in paths.root.glob("*/runs/*/run.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for s in data.get("steps") or []:
            if not isinstance(s, dict) or s.get("role") != "planner" or s.get("node_type") != "agent":
                continue
            model, cost, ms = str(s.get("model") or ""), s.get("cost_usd"), s.get("duration_ms")
            if family(model) not in PRICE_RATIO or isinstance(cost, bool) or not isinstance(cost, (int, float)) or cost <= 0:
                continue
            minutes = ms / 60000.0 if isinstance(ms, (int, float)) and not isinstance(ms, bool) and ms > 0 else None
            out.append(Sample(str(s.get("started_at") or ""), model, s.get("effort"), float(cost), minutes))
    out.sort(key=lambda x: x.started_at)
    return out


def _avg(values: list[float]) -> float:
    return sum(values) / len(values)


def side_estimate(rows: list[Sample], model: str, effort: str | None) -> dict[str, Any]:
    """`{basis, usd, minutes, samples}` for one side: `history` (the average of the last 30 steps with that model id and
    effort, at least 5), else `price_ratio` (the repo's Planner cost normalised to Sonnet, times the model's ratio), else `none`."""
    mine = [r for r in rows if r.model == model and r.effort == effort][-WINDOW:]
    recent = rows[-WINDOW:]
    times_all = [r.minutes for r in recent if r.minutes is not None]
    if len(mine) >= MIN_SAMPLES:
        times = [r.minutes for r in mine if r.minutes is not None]
        return {
            "basis": "history", "usd": round(_avg([r.cost_usd for r in mine]), 2), "samples": len(mine),
            "minutes": round(_avg(times), 1) if times else (round(_avg(times_all), 1) if times_all else None),
        }
    fam = family(model)
    if recent and fam in PRICE_RATIO:
        base = _avg([r.cost_usd / PRICE_RATIO[family(r.model) or ""] for r in recent])
        return {
            "basis": "price_ratio", "usd": round(base * PRICE_RATIO[fam], 2), "samples": len(mine),
            "minutes": round(_avg(times_all), 1) if times_all else None,
        }
    return {"basis": "none", "usd": None, "minutes": None, "samples": len(mine)}


def estimate(rows: list[Sample], a: tuple[str, str | None], b: tuple[str, str | None], tickets: int) -> dict[str, Any]:
    """The estimate of a Trial of `tickets` tickets: both sides run on every ticket. Dollars and hours are null when a side has
    nothing to go on, and the text says so."""
    sa, sb = side_estimate(rows, *a), side_estimate(rows, *b)
    usd = hours = None
    if sa["usd"] is not None and sb["usd"] is not None:
        usd = round((sa["usd"] + sb["usd"]) * tickets, 2)
    if sa["minutes"] is not None and sb["minutes"] is not None:
        hours = round((sa["minutes"] + sb["minutes"]) * tickets / 60.0, 1)
    if usd is None:
        text = "no estimate: this repo has no past Planner steps with a price to go on"
    else:
        used = {sa["basis"], sb["basis"]}
        if used == {"history"}:
            why = f"from {sa['samples'] + sb['samples']} past Planner steps with these models and efforts"
        else:
            why = "from the price ratio of the models: fewer than %d past Planner steps have that model and effort" % MIN_SAMPLES
        time_text = f" and {hours:g} hours" if hours is not None else ", time unknown"
        text = f"about ${usd:g}{time_text}, {why}"
    return {"usd": usd, "hours": hours, "sides": {"a": sa, "b": sb}, "text": text}


def for_row(project: Project, row: LabExperimentRow) -> dict[str, Any] | None:
    """The estimate of a Planner Trial, or None when its change cannot be read yet (a draft that is not complete)."""
    from . import lab, lab_trial  # lab_trial needs the runtime; this module is imported by the API only

    try:
        sides = lab_trial.sides_of(lab.plan_of(row)["change"], equal_allowed=True)
    except lab.LabError:
        return None
    resolved = lab_trial.resolve(sides, load_agent_meta(project, lab_trial.AGENT_FILE), project)
    a, b = (resolved[s] for s in ("a", "b"))
    return estimate(
        samples(RuntimePaths(project)), (a["model"] or "", a["effort"]), (b["model"] or "", b["effort"]), row.tickets or 0,
    )
