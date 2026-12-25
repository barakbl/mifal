"""#1462, docs/lab.md "Ask in plain words": what the owner should see in one place before a draft goes to approval. What it costs, how
likely it finds a real difference of the chosen size, how many Trials this repo already counted with the false results to expect, and
an earlier experiment with the same blocks. Reading only: no model runs. Every word and number is made here, so the page, the CLI
and an agent say the same."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from sqlalchemy import Engine

from . import lab, lab_blocks
from .config import Project
from .db import LabExperimentRow

NO_TRIALS_TEXT = "No Trial was counted in this repo yet."
#: the verdicts in plain words, after "ended"
VERDICT_WORDS = {
    "clear": "with a clear difference", "worse": "with B worse", "leaning": "leaning one way, not proven",
    "no_difference_seen": "with no difference seen", "not_proven": "not proven",
}


@lru_cache(maxsize=256)
def _power(tickets: int, min_difference: float, spread: float, looks: tuple[int, ...] | None) -> float | None:
    from .lab_verdict import power

    try:
        return power(tickets, min_difference, spread, list(looks) if looks is not None else None)
    except ValueError:
        return None


def power_of(main_measure: Any, tickets: Any, min_difference: Any, looks: Any = None) -> float | None:
    """The share (0 to 1) of Trials that find a real difference of `min_difference`; None when the measure has no known spread, no
    smallest difference is set or the tickets are no whole number. The simulation is slow (4,000 Trials), so a result is kept."""
    known = lab_blocks.measure(main_measure)
    spread = known.spread if known is not None else None
    if spread is None or isinstance(tickets, bool) or not isinstance(tickets, int):
        return None
    if isinstance(min_difference, bool) or not isinstance(min_difference, (int, float)) or min_difference <= 0:
        return None
    return _power(tickets, float(min_difference), float(spread), tuple(looks) if looks else None)


def _power_text(row: LabExperimentRow, share: float | None) -> str:
    if row.self_check:
        return "This is the self-check: it has no real difference to find."
    if lab_blocks.measure(row.main_measure) is None or lab_blocks.measure(row.main_measure).spread is None:  # type: ignore[union-attr]
        return "Not known: the usual spread of the main measure is not known."
    if not row.min_difference:
        return "Not known: no smallest difference was chosen. Choose one to see the chance of finding it."
    if share is None:
        return "Not known for this plan."
    m = lab_blocks.measure_or_default(row.main_measure)
    unit = "" if m.unit == lab_blocks.FRACTION else f" {m.unit}"
    return (f"If B is really better by {row.min_difference:g}{unit}, this plan finds it in about {round(share * 100)} of 100 Trials. "
            "In the rest it says \"not proven\" or \"leaning\".")


def before(project: Project, engine: Engine, row: LabExperimentRow) -> dict[str, Any]:
    """The facts for a draft: `{estimate, budget_usd, power, power_text, count, trials_text, earlier}`."""
    from . import lab_estimate

    share = None if row.self_check else power_of(row.main_measure, row.tickets, row.min_difference, lab.plan_of(row)["looks"] or None)
    counts = lab.counts_of(engine, row.repo)
    other = lab.same_blocks(engine, row.repo, row)
    earlier = None
    if other is not None:
        earlier = {
            "id": other.id, "state": other.state, "verdict": other.verdict, "question": other.question,
            "text": (f"Experiment #{other.id} tested the same blocks and ended {VERDICT_WORDS.get(other.verdict, 'with no result')}."
                     if other.verdict else f"Experiment #{other.id} tests the same blocks and has no result yet ({other.state})."),
        }
    return {
        "estimate": lab_estimate.for_row(project, row), "budget_usd": row.budget_usd, "power": share, "power_text": _power_text(row, share),
        "count": counts, "trials_text": counts["chance_text"] or NO_TRIALS_TEXT, "earlier": earlier,
    }
