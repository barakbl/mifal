"""Stop rule (R31): targets met > budget > plateau > running; an unavailable gauge is skipped."""

from __future__ import annotations

from mifal.net_stop import evaluate
from mifal.schemas import Gauges, NetTargets, Round

T = NetTargets(surface=100, reach=90, mutation=80)


def _round(n: int, gain: float) -> Round:
    return Round(n=n, delta=Gauges(surface=gain, reach=0, mutation=0))


def _run(gauges: Gauges, rounds: list[Round] | None = None, spent: float = 1, budget: float = 50) -> str:
    return evaluate(rounds or [], gauges, T, spent, budget, 2, 1.0).state


def test_targets_met_skips_unavailable_gauges() -> None:
    assert _run(Gauges(surface=100, reach=95, mutation=85)) == "targets_met"
    assert _run(Gauges(surface=100, reach=None, mutation=None)) == "targets_met"
    assert _run(Gauges(surface=99, reach=95, mutation=85)) == "running"
    assert _run(Gauges()) == "running"


def test_budget_stops_and_targets_win_over_it() -> None:
    assert _run(Gauges(surface=50), spent=50) == "budget"
    assert _run(Gauges(surface=100), spent=60) == "targets_met"


def test_plateau_needs_every_recent_round_under_the_gain() -> None:
    g = Gauges(surface=50)
    assert _run(g, [_round(1, 20), _round(2, 0.5), _round(3, 0.4)]) == "plateau"
    assert _run(g, [_round(1, 0.2), _round(2, 5)]) == "running"
    assert _run(g, [_round(1, 0.2)]) == "running"  # fewer rounds than plateau_rounds
    assert _run(g, [_round(1, 0.1), _round(2, 0.1)]) == "running"  # round 1 is the baseline
