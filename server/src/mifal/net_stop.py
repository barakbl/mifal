"""The stop rule of the gauge loop (R31): targets met > budget > plateau > running."""

from __future__ import annotations

from .net_gauges import KEYS
from .schemas import Gauges, NetTargets, Round, StopStatus


def _total(g: Gauges) -> float:
    return sum(v for k in KEYS if (v := getattr(g, k)) is not None)


def evaluate(rounds: list[Round], gauges: Gauges, targets: NetTargets, spent: float, budget: float,
             plateau_rounds: int, plateau_gain: float) -> StopStatus:
    avail = [k for k in KEYS if getattr(gauges, k) is not None]
    if avail and all(getattr(gauges, k) >= getattr(targets, k) for k in avail):  # an unavailable gauge is skipped
        return StopStatus(state="targets_met", reason="Every available gauge reached its target.")
    if spent >= budget:
        return StopStatus(state="budget", reason=f"The budget of ${budget:g} is spent (${spent:.2f}).")
    measured = rounds[1:]  # the first round is the baseline: its "change" is the starting point, not a gain
    if len(measured) >= plateau_rounds:
        last = measured[-plateau_rounds:]
        # a round's gain = the sum of the changes of the available gauges
        if all(_total(r.delta) < plateau_gain for r in last):
            return StopStatus(state="plateau", reason=f"The last {plateau_rounds} rounds each gained under {plateau_gain:g} point(s).")
    return StopStatus(state="running")
