"""What a Trial has shown (docs/lab.md, "The verdicts"). Code decides, not an agent.

A pure function: no model, no database, no clock, no numpy. The same input and seed give the same output.
`judge` takes the pairs of the main measure (ticket, a, b) and says go on or stop, and why. It works with "higher is better"
inside: a measure where lower is better is turned around there (`lower_is_better`), and what comes out is in the measure's own sign.
`power` says before approval how likely a real difference is found.
"""

from __future__ import annotations

import math
import random
from dataclasses import asdict, dataclass
from functools import lru_cache
from operator import add
from statistics import NormalDist
from typing import Any, Iterable, Sequence

EXACT_MAX = 14  # up to this many tickets all sign patterns are tried
PATTERNS = 20_000  # above it: this many seeded random sign patterns
BLOCK = 2_000  # `passes` counts them in blocks of this size and stops as soon as the answer is known
LEAN_P = 0.20  # at the last look, p under this without passing is `leaning`
HOPELESS_RUNS = 200  # simulations of the early stop
HOPELESS_SHARE = 0.10  # fewer successes than this share: hopeless
POWER_TRIALS = 4_000
MAX_ABS = 1e100  # a larger value would overflow the sums
REL_TOL = 1e-9

# Limits on p per look, keyed by the number of looks (the last one is at the end of the plan). Early looks are stricter:
# each row's limits add up to at most 0.06, so the chance of a false `clear` or `worse` stays under 6% (the tests simulate
# 2,000 Trials without a difference for every row). 3 looks at 10, 20 and 30 tickets: 4.7% in 15,000 simulated Trials,
# against 11.0% for 0.05 at every look.
LIMITS: dict[int, tuple[float, ...]] = {
    1: (0.05,),
    2: (0.01, 0.045),
    3: (0.005, 0.014, 0.04),
    4: (0.001, 0.005, 0.014, 0.04),
}
DEFAULT_LOOKS = (10, 20, 30)

VERDICTS = ("clear", "worse", "leaning", "no_difference_seen", "not_proven")

_T95 = (6.314, 2.920, 2.353, 2.132, 2.015, 1.943, 1.895, 1.860, 1.833, 1.812)  # t(0.95) for 1..10 degrees of freedom


@dataclass(frozen=True)
class Result:
    stop: bool  # True: the Trial is over; False: go on
    verdict: str  # one of VERDICTS ("not_proven" while going on)
    leans: str | None  # "a" or "b" for `leaning`
    reason: str  # one sentence
    n: int
    b_better: int
    a_better: int
    equal: int
    mean_difference: float | None  # b - a
    low: float | None  # 90% range of the mean difference
    high: float | None
    p: float | None  # None when no test was made (between looks)
    limit: float | None
    stopped_early: bool

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _bad(msg: str) -> ValueError:
    return ValueError(msg)


def _clean_number(x: Any, what: str) -> float:
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        raise _bad(f"{what} is not a number: {x!r}")
    try:
        x = float(x)
    except OverflowError:
        raise _bad(f"{what} is not a usable number") from None
    if not math.isfinite(x) or abs(x) > MAX_ABS:
        raise _bad(f"{what} is not a usable number: {x!r}")
    return x


def _t_quantile(q: float, df: int) -> float:
    """The q quantile (q > 0.5) of Student's t: a table for 95% and few degrees, else a Cornish-Fisher series."""
    if df < 1:
        return math.inf
    if df <= len(_T95) and abs(q - 0.95) < 1e-12:
        return _T95[df - 1]
    z = NormalDist().inv_cdf(q)
    return (
        z
        + (z**3 + z) / (4 * df)
        + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * df**2)
        + (3 * z**7 + 19 * z**5 + 17 * z**3 - 15 * z) / (384 * df**3)
    )


def _mean_sd(diffs: Sequence[float]) -> tuple[float, float]:
    n = len(diffs)
    mean = math.fsum(diffs) / n
    if n < 2:
        return mean, 0.0
    return mean, math.sqrt(math.fsum((d - mean) ** 2 for d in diffs) / (n - 1))


def _range(diffs: Sequence[float]) -> tuple[float, float | None, float | None]:
    """The mean and its 90% range (None for one pair)."""
    mean, sd = _mean_sd(diffs)
    n = len(diffs)
    if n < 2:
        return mean, None, None
    half = _t_quantile(0.95, n - 1) * sd / math.sqrt(n)
    return mean, mean - half, mean + half


# ---------------------------------------------------------------- the sign-flip test


def _exact_sums(diffs: Sequence[float]) -> list[float]:
    sums = [0.0]
    for d in diffs:
        sums = [s + d for s in sums] + [s - d for s in sums]
    return sums


@lru_cache(maxsize=32)
def _columns(seed: Any, groups: int) -> bytes:
    return random.Random(f"{seed}:{groups}").randbytes(PATTERNS * groups)


def _group_table(group: Sequence[float]) -> list[float]:
    sums = [0.0]
    for d in reversed(group):  # bit j of the index is the sign of group[j]: 1 = plus
        sums = [s - d for s in sums] + [s + d for s in sums]
    return sums


def _random_sums(diffs: Sequence[float], seed: Any, start: int, stop: int) -> list[float]:
    groups = (len(diffs) + 7) // 8
    cols = _columns(seed, groups)
    total: list[float] | None = None
    for g in range(groups):
        table = _group_table(diffs[g * 8 : g * 8 + 8] + [0.0] * (8 - len(diffs[g * 8 : g * 8 + 8])))
        col = cols[g * PATTERNS + start : g * PATTERNS + stop]
        part = list(map(table.__getitem__, col))
        total = part if total is None else list(map(add, total, part))
    return total or []


def _threshold(diffs: Sequence[float]) -> float:
    obs = abs(math.fsum(diffs))
    return obs * (1 - REL_TOL) - 1e-12 * max(1.0, max(abs(d) for d in diffs))


def p_value(diffs: Sequence[float], seed: Any = 0) -> float:
    """Two-sided paired sign-flip test; equal pairs stay in as 0."""
    diffs = [float(d) for d in diffs]
    if not diffs:
        raise _bad("no pairs")
    thr = _threshold(diffs)
    if len(diffs) <= EXACT_MAX:
        sums = _exact_sums(diffs)
        return sum(map(thr.__le__, map(abs, sums))) / len(sums)
    hits = sum(map(thr.__le__, map(abs, _random_sums(diffs, seed, 0, PATTERNS))))
    return (hits + 1) / (PATTERNS + 1)


def passes(diffs: Sequence[float], limit: float, seed: Any = 0) -> bool:
    """`p_value(diffs, seed) < limit`, but it stops counting as soon as the hits rule it out."""
    diffs = [float(d) for d in diffs]
    if len(diffs) <= EXACT_MAX:
        return p_value(diffs, seed) < limit
    thr = _threshold(diffs)
    hits = 0
    for start in range(0, PATTERNS, BLOCK):
        hits += sum(map(thr.__le__, map(abs, _random_sums(diffs, seed, start, start + BLOCK))))
        if (hits + 1) / (PATTERNS + 1) >= limit:
            return False
    return (hits + 1) / (PATTERNS + 1) < limit


# ---------------------------------------------------------------- the verdict table


def classify(p: float, mean: float, low: float | None, high: float | None, min_difference: float | None, limit: float, final: bool) -> tuple[str, str | None]:
    """The table of docs/lab.md in its order: (verdict, leans)."""
    mn = min_difference or 0.0
    under = p < limit
    if under and mean > 0 and mean >= mn - REL_TOL * max(mn, 1e-12):
        return "clear", None
    if under and mean < 0:
        return "worse", None
    if final:
        if mean != 0 and ((under and mean > 0) or p < LEAN_P):
            return "leaning", "b" if mean > 0 else "a"
        if mn > 0 and low is not None and high is not None and low >= -mn and high <= mn:
            return "no_difference_seen", None
    return "not_proven", None


def _t_passes(diffs: Sequence[float], limit: float) -> bool:
    """A quick stand-in for the sign-flip test (used by the early stop and `power`): B better and t over the limit's quantile."""
    n = len(diffs)
    mean, sd = _mean_sd(diffs)
    if mean <= 0 or n < 2:
        return False
    if sd == 0:
        return True
    return mean / (sd / math.sqrt(n)) > _t_quantile(1 - limit / 2, n - 1)


def _analysis_points(tickets: int, looks: Iterable[int]) -> list[int]:
    return sorted({*looks, tickets})


def _hopeless(diffs: Sequence[float], points: list[int], limits: Sequence[float], index: int, min_difference: float, seed: Any) -> bool:
    mean, _ = _mean_sd(diffs)
    resid = [d - mean for d in diffs]
    rng = random.Random(f"{seed}:hopeless:{len(diffs)}")
    wins = 0
    for _ in range(HOPELESS_RUNS):
        cur = list(diffs)
        for k in range(index + 1, len(points)):
            cur += [min_difference + rng.choice(resid) for _ in range(points[k] - len(cur))]
            if _t_passes(cur, limits[k]) and math.fsum(cur) / len(cur) >= min_difference:
                wins += 1
                break
    return wins < HOPELESS_SHARE * HOPELESS_RUNS


def _same_sign(mean: float, low: float | None, high: float | None) -> tuple[float, float | None, float | None]:
    return mean, low, high


def _own_sign(mean: float, low: float | None, high: float | None) -> tuple[float, float | None, float | None]:
    """The mean and its range of a measure where lower is better, back in its own sign: the range turns around, so `low <= high`."""
    return 0.0 - mean, None if high is None else 0.0 - high, None if low is None else 0.0 - low


def _fmt(x: float) -> str:
    return f"{x:+.3g}"


def _unit_text(unit: str) -> str:
    return "" if unit == "fraction" else f" {unit}"


def judge(
    pairs: Sequence[tuple[Any, Any, Any]], *, tickets: int, looks: Sequence[int] | None = (), min_difference: float | None = None,
    seed: Any = 0, lower_is_better: bool = False, unit: str = "fraction", short: bool = False,
) -> Result:
    """Go on or stop, and the verdict. `pairs` is `(ticket, a, b)` per ticket in run order. With `lower_is_better` the side with the
    smaller number is the better one: the counts, the test and the verdict follow that, while `mean_difference`, `low` and `high`
    stay B minus A in the measure's own sign (`low <= high`). `unit` ends the numbers of the reason (nothing for a fraction).

    A test is only made when the number of pairs equals a planned look (or `tickets`); in between it says go on.
    With `short` (#1461: the Trial ended with fewer pairs than planned, because tickets had no value) the test is made at any
    count, as the final one with the last limit of the plan, and it never says "the next look is at N".
    Bad input raises ValueError with a plain message."""
    if isinstance(tickets, bool) or not isinstance(tickets, int) or tickets < 1:
        raise _bad(f"tickets must be a whole number of at least 1: {tickets!r}")
    looks = list(looks or [])
    if any(isinstance(x, bool) or not isinstance(x, int) or x < 1 or x > tickets for x in looks):
        raise _bad("looks must be whole numbers from 1 to tickets")
    mn = None if min_difference is None else _clean_number(min_difference, "min_difference")
    if mn is not None and mn < 0:
        raise _bad("min_difference cannot be negative")
    points = _analysis_points(tickets, looks)
    if len(points) not in LIMITS:
        raise _bad(f"a plan can have 1 to {max(LIMITS)} looks including the end, not {len(points)}")
    pairs = list(pairs)
    if not pairs:
        raise _bad("no pairs: nothing to judge yet")
    if len(pairs) > tickets:
        raise _bad(f"{len(pairs)} pairs for a plan of {tickets} tickets")
    seen = set()
    diffs: list[float] = []  # B minus A, turned around when lower is better: positive always means B is better
    for item in pairs:
        try:
            ticket, a, b = item
        except (TypeError, ValueError):
            raise _bad(f"a pair must be (ticket, a, b): {item!r}") from None
        if ticket in seen:
            raise _bad(f"ticket {ticket!r} appears twice")
        seen.add(ticket)
        d = _clean_number(b, f"b of ticket {ticket!r}") - _clean_number(a, f"a of ticket {ticket!r}")
        diffs.append(0.0 - d if lower_is_better else d)
    n = len(diffs)
    counts = dict(n=n, b_better=sum(d > 0 for d in diffs), a_better=sum(d < 0 for d in diffs), equal=sum(d == 0 for d in diffs))
    mean, low, high = _range(diffs)
    own = _own_sign if lower_is_better else _same_sign
    if n not in points and not short:
        nxt = next(x for x in points if x > n)
        return Result(False, "not_proven", None, f"{n} of {tickets} tickets counted; the next look is at {nxt}, so no test yet.", **counts, mean_difference=own(mean, low, high)[0], low=None, high=None, p=None, limit=None, stopped_early=False)
    index = points.index(n) if n in points else len(points) - 1
    limits = LIMITS[len(points)]
    limit = limits[index]
    final = index == len(points) - 1
    p = p_value(diffs, seed)
    verdict, leans = classify(p, mean, low, high, mn, limit, final)
    early = False
    stop = final or verdict in ("clear", "worse")
    if not stop and mn and _hopeless(diffs, points, limits, index, mn, seed):
        stop, early = True, True
        verdict, leans = classify(p, mean, low, high, mn, limit, True)
    shown_mean, shown_low, shown_high = own(mean, low, high)
    u = _unit_text(unit)
    rng_txt = f"{_fmt(shown_mean)}{u} (90% range {_fmt(shown_low)} to {_fmt(shown_high)}{u})" if low is not None else f"{_fmt(shown_mean)}{u}"
    head = f"after {n} of {tickets} tickets, B minus A is {rng_txt} and p is {p:.3g} against the limit {limit:g}"
    tail = {
        "clear": "B is clearly better" + (f" by at least {mn:g}{u}" if mn else ""),
        "worse": "B is worse",
        "leaning": f"it leans towards {'B' if leans == 'b' else 'A'} but is not proven",
        "no_difference_seen": f"the whole range lies within ±{(mn or 0):g}{u}: no difference worth having",
        "not_proven": "not proven" if stop else "not decided yet, go on",
    }[verdict]
    reason = f"{head}: {tail}" + ("; stopped early because a real difference of the smallest size would rarely show as clear in the remaining tickets" if early else "") + "."
    return Result(stop, verdict, leans, reason, **counts, mean_difference=shown_mean, low=shown_low, high=shown_high, p=p, limit=limit, stopped_early=early)


def power(tickets: int, min_difference: float, spread: float, looks: Sequence[int] | None = None, seed: Any = 0) -> float:
    """How likely a real difference of `min_difference` (spread = standard deviation per ticket) passes the limit of some look.

    Simulated with 4,000 seeded Trials; "found" is passing the limit in B's favour at any look. The word `clear` also needs
    the mean to reach `min_difference`, so this is the chance of at least `leaning`-or-better with B ahead."""
    if isinstance(tickets, bool) or not isinstance(tickets, int) or tickets < 2:
        raise _bad("tickets must be a whole number of at least 2")
    min_difference = _clean_number(min_difference, "min_difference")
    spread = _clean_number(spread, "spread")
    if spread < 0:
        raise _bad("spread cannot be negative")
    pts = _analysis_points(tickets, [x for x in (DEFAULT_LOOKS if looks is None else looks) if x < tickets])
    if len(pts) not in LIMITS:
        raise _bad("too many looks")
    limits = LIMITS[len(pts)]
    rng = random.Random(f"{seed}:power:{tickets}")
    found = 0
    for _ in range(POWER_TRIALS):
        diffs = [rng.gauss(min_difference, spread) for _ in range(tickets)]
        if any(_t_passes(diffs[:k], lim) for k, lim in zip(pts, limits)):
            found += 1
    return found / POWER_TRIALS
