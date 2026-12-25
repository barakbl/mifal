"""The Lab's verdicts (docs/lab.md, "The verdicts"): a pure function, so these tests use fixed numbers and seeds."""

from __future__ import annotations

import random

import pytest

from mifal import lab_blocks
from mifal import lab_verdict as lv
from mifal.lab_verdict import LIMITS, classify, judge, passes, p_value, power


def pairs(diffs):
    return [(i, 0.5, 0.5 + d) for i, d in enumerate(diffs)]


CLEAR = [0.3, 0.2] * 5
MIXED = [0.4, -0.3, 0.5, -0.4, 0.1, -0.2, 0.3, -0.1, 0.2, -0.1]  # docs/lab.md example for not_proven
NOTHING = [0.01, -0.01, 0.02, -0.02, 0, 0.01, -0.01, 0, 0.01, -0.01]
LEAN_B = [0.3, 0.1, 0.2, 0.1, 0.3, -0.05, 0.2, -0.1, 0.1, -0.1]
LEAN_FAR = [0.2, 0.1, 0.2, 0.1, 0.3, -0.05, 0.2, -0.1, -0.1, -0.1]


def one(diffs, **kw):
    kw.setdefault("tickets", len(diffs))
    kw.setdefault("min_difference", 0.1)
    return judge(pairs(diffs), **kw)


# ------------------------------------------------------------------ each verdict, fixed numbers


def test_clear():
    r = one(CLEAR)
    assert (r.stop, r.verdict, r.leans, r.stopped_early) == (True, "clear", None, False)
    assert r.p == pytest.approx(2 / 1024)
    assert r.mean_difference == pytest.approx(0.25)
    assert (r.low, r.high) == (pytest.approx(0.2194, abs=1e-4), pytest.approx(0.2806, abs=1e-4))
    assert (r.n, r.b_better, r.a_better, r.equal) == (10, 10, 0, 0)
    assert r.limit == 0.05 and "clearly better" in r.reason


def test_worse():
    r = one([-d for d in CLEAR])
    assert (r.stop, r.verdict) == (True, "worse")
    assert r.mean_difference == pytest.approx(-0.25)
    assert (r.a_better, r.b_better) == (10, 0)


def test_leaning_b_under_the_limit_but_below_min_difference():
    r = one([0.05, 0.04] * 5)
    assert (r.verdict, r.leans) == ("leaning", "b")
    assert r.p < r.limit and r.mean_difference == pytest.approx(0.045)


def test_leaning_b_p_between_limit_and_020():
    r = one(LEAN_FAR, min_difference=0.3)
    assert (r.verdict, r.leans) == ("leaning", "b")
    assert 0.05 < r.p < 0.20


def test_leaning_a():
    r = one([-d for d in LEAN_B], min_difference=0.3)
    assert (r.verdict, r.leans) == ("leaning", "a")
    assert "A" in r.reason


def test_no_difference_seen():
    r = one(NOTHING)
    assert (r.stop, r.verdict) == (True, "no_difference_seen")
    assert -0.1 <= r.low and r.high <= 0.1 and r.equal == 2


def test_not_proven():
    r = one(MIXED)
    assert (r.stop, r.verdict, r.leans) == (True, "not_proven", None)
    assert r.p == pytest.approx(0.7578125) and r.mean_difference == pytest.approx(0.04)


def test_between_looks_there_is_no_test():
    r = judge(pairs(CLEAR[:7]), tickets=30, looks=[10, 20, 30], min_difference=0.1)
    assert (r.stop, r.verdict, r.p, r.low, r.high) == (False, "not_proven", None, None, None)
    assert "10" in r.reason and r.n == 7


def test_result_is_json_safe():
    import json

    assert json.loads(json.dumps(one(CLEAR).as_dict()))["verdict"] == "clear"


# ------------------------------------------------------------------ both sides of every limit


def test_limits_match_the_ticket():
    assert LIMITS[3] == (0.005, 0.014, 0.04)
    for row in LIMITS.values():
        assert sum(row) <= 0.06 and list(row) == sorted(row)


@pytest.mark.parametrize("limit", [0.005, 0.014, 0.04])
def test_each_limit_both_sides(limit):
    assert classify(limit * 0.99, 0.2, 0.1, 0.3, 0.1, limit, True)[0] == "clear"
    assert classify(limit, 0.2, 0.1, 0.3, 0.1, limit, True)[0] == "leaning"  # strict: p == limit does not pass
    assert classify(limit * 0.99, -0.2, -0.3, -0.1, 0.1, limit, False)[0] == "worse"
    assert classify(limit, -0.2, -0.3, -0.1, 0.1, limit, False)[0] == "not_proven"


def test_min_difference_edge_for_clear():
    assert classify(0.01, 0.1, 0.0, 0.2, 0.1, 0.05, True)[0] == "clear"
    assert classify(0.01, 0.0999, 0.0, 0.2, 0.1, 0.05, True)[0] == "leaning"
    assert classify(0.01, 0.0999, 0.0, 0.2, 0.1, 0.05, False)[0] == "not_proven"  # early look: go on


def test_lean_limit_020():
    assert classify(0.199, 0.2, -0.1, 0.5, 0.3, 0.05, True) == ("leaning", "b")
    assert classify(0.2, 0.2, -0.1, 0.5, 0.3, 0.05, True)[0] == "not_proven"
    assert classify(0.199, 0.2, -0.1, 0.5, 0.3, 0.05, False)[0] == "not_proven"


def test_no_difference_range_edge():
    assert classify(0.9, 0.0, -0.1, 0.1, 0.1, 0.05, True)[0] == "no_difference_seen"
    assert classify(0.9, 0.0, -0.1001, 0.1, 0.1, 0.05, True)[0] == "not_proven"
    assert classify(0.9, 0.0, -0.1, 0.1001, 0.1, 0.05, True)[0] == "not_proven"
    assert classify(0.9, 0.0, 0.0, 0.0, 0.1, 0.05, False)[0] == "not_proven"  # only at the last look


def test_order_worse_before_leaning():
    assert classify(0.01, -0.05, -0.1, 0.0, 0.1, 0.05, True)[0] == "worse"


# ------------------------------------------------------------------ the test itself


def test_p_value_exact_fixed():
    assert p_value([1, 1, 1], 0) == pytest.approx(2 / 8)
    assert p_value([1, -1, 0], 0) == 1.0
    assert p_value([0] * 5) == 1.0


def test_passes_agrees_with_p_value():
    rng = random.Random(3)
    for n in (8, 14, 15, 30, 45):
        for shift in (0.0, 0.1, 0.3):
            d = [rng.gauss(shift, 0.3) for _ in range(n)]
            p = p_value(d, 5)
            for limit in (0.005, 0.014, 0.04, 0.3):
                assert passes(d, limit, 5) is (p < limit)


def test_swapping_a_and_b():
    for diffs in (CLEAR, MIXED, LEAN_B, [random.Random(1).gauss(0.1, 0.3) for _ in range(20)]):
        n = len(diffs)
        a = judge(pairs(diffs), tickets=n, min_difference=0.1, seed=4)
        swapped = [(t, y, x) for t, x, y in pairs(diffs)]
        b = judge(swapped, tickets=n, min_difference=0.1, seed=4)
        assert a.p == b.p
        assert b.mean_difference == -a.mean_difference
        assert (b.low, b.high) == (-a.high, -a.low)
    assert one(CLEAR).verdict == "clear" and one([-d for d in CLEAR]).verdict == "worse"


# ------------------------------------------------------------------ edges


def test_all_pairs_equal():
    r = one([0] * 10)
    assert r.verdict == "no_difference_seen" and r.p == 1.0 and r.equal == 10
    assert one([0] * 10, min_difference=None).verdict == "not_proven"


def test_one_pair():
    r = one([0.5], tickets=1)
    assert r.verdict == "not_proven" and r.low is None and r.high is None


def test_one_very_large_difference():
    r = one([1e99] + [0.1] * 9)
    assert r.verdict in lv.VERDICTS


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), "0.5", None, True, 1e101, [1], 10**400])
def test_values_that_are_not_numbers(bad):
    with pytest.raises(ValueError, match="number"):
        judge([(1, 0.5, bad)], tickets=10, min_difference=0.1)
    with pytest.raises(ValueError, match="number"):
        judge([(1, bad, 0.5)], tickets=10, min_difference=0.1)


@pytest.mark.parametrize(
    "kw, text",
    [
        ({"tickets": 0}, "tickets"),
        ({"tickets": 10, "looks": [11]}, "looks"),
        ({"tickets": 10, "min_difference": -1}, "min_difference"),
        ({"tickets": 10, "min_difference": float("nan")}, "min_difference"),
        ({"tickets": 60, "looks": [10, 20, 30, 40]}, "looks"),
    ],
)
def test_bad_plans(kw, text):
    kw.setdefault("min_difference", 0.1)
    with pytest.raises(ValueError, match=text):
        judge(pairs([0.1]), **kw)


def test_bad_pairs():
    with pytest.raises(ValueError, match="no pairs"):
        judge([], tickets=10)
    with pytest.raises(ValueError, match="twice"):
        judge([(1, 0, 1), (1, 0, 1)], tickets=10)
    with pytest.raises(ValueError, match="pairs for a plan"):
        judge(pairs([0.1] * 3), tickets=2)
    with pytest.raises(ValueError, match=r"\(ticket, a, b\)"):
        judge([(1, 2)], tickets=10)


@pytest.mark.parametrize("n", [14, 15])
def test_same_input_same_output(n):
    d = [random.Random(2).gauss(0.1, 0.3) for _ in range(n)]
    one_ = judge(pairs(d), tickets=n, min_difference=0.1, seed=9)
    assert judge(pairs(d), tickets=n, min_difference=0.1, seed=9) == one_
    assert one_.as_dict() == judge(pairs(d), tickets=n, min_difference=0.1, seed=9).as_dict()


# ------------------------------------------------------------------ stopping early


def test_hopeless_stops_early():
    r = judge(pairs(MIXED[:9] + [-0.4]), tickets=30, looks=[10, 20, 30], min_difference=0.1)
    assert (r.stop, r.stopped_early, r.verdict) == (True, True, "not_proven")
    assert "stopped early" in r.reason


def test_not_hopeless_goes_on():
    r = judge(pairs(MIXED), tickets=30, looks=[10, 20, 30], min_difference=0.1)
    assert (r.stop, r.stopped_early, r.verdict) == (False, False, "not_proven")


def test_clear_at_first_look_stops():
    r = judge(pairs(CLEAR), tickets=30, looks=[10, 20, 30], min_difference=0.1)
    assert (r.stop, r.verdict, r.limit, r.stopped_early) == (True, "clear", 0.005, False)


def test_no_early_stop_at_the_last_look():
    r = judge(pairs(MIXED), tickets=10, looks=[10], min_difference=0.1)
    assert (r.stop, r.stopped_early) == (True, False)


def test_without_min_difference_never_hopeless():
    r = judge(pairs(MIXED[:9] + [-0.4]), tickets=30, looks=[10, 20, 30])
    assert r.stop is False


def test_the_end_of_the_plan_is_a_look_even_after_the_last_one():
    r = judge(pairs(CLEAR), tickets=60, looks=[10, 20, 30])
    assert r.limit == LIMITS[4][0]


# ------------------------------------------------------------------ the false results and the power

PLANS = [(30, []), (20, [10]), (30, [10, 20]), (60, [10, 20, 30])]  # one per row of LIMITS


@pytest.mark.parametrize("tickets, looks", PLANS, ids=["1 look", "2 looks", "3 looks", "4 looks"])
def test_no_difference_is_rarely_called(tickets, looks):
    points = sorted({*looks, tickets})
    row = LIMITS[len(points)]
    rng = random.Random(7)
    called = 0
    for i in range(2000):
        x = [rng.gauss(0, 0.29) for _ in range(tickets)]
        if any(passes(x[:k], lim, i) for k, lim in zip(points, row)):
            called += 1
    assert called <= 120
    assert called == EXPECTED_CALLED[len(points)]  # the same number on every run


EXPECTED_CALLED = {1: 97, 2: 96, 3: 90, 4: 94}


@pytest.mark.parametrize("difference, expected", [(0.10, 0.38), (0.15, 0.69), (0.20, 0.90)])
def test_power_of_30_tickets(difference, expected):
    got = power(30, difference, 0.29)
    assert abs(got - expected) <= 0.06
    assert got == power(30, difference, 0.29)


def test_power_input_and_spreads():
    assert power(30, 0.1, 0.0) == 1.0
    assert lab_blocks.measure("file_match").spread == 0.29  # the catalog holds the spread (#1460)
    with pytest.raises(ValueError):
        power(30, float("nan"), 0.29)


# ------------------------------------------------------------------ a measure where lower is better (#1460)


@pytest.mark.parametrize("diffs", [CLEAR, MIXED, NOTHING, LEAN_B, LEAN_FAR, [-0.3, 0.2, 0.0] * 3 + [0.1]])
def test_lower_is_better_mirrors_higher_is_better(diffs):
    """The same numbers turned around: the smaller number wins, and the verdict, the counts and the p are the mirror image."""
    up = one(diffs)
    down = one([-d for d in diffs], lower_is_better=True)
    assert (down.verdict, down.leans, down.stop, down.stopped_early) == (up.verdict, up.leans, up.stop, up.stopped_early)
    assert (down.b_better, down.a_better, down.equal, down.p, down.limit) == (up.b_better, up.a_better, up.equal, up.p, up.limit)
    assert down.mean_difference == pytest.approx(-up.mean_difference)  # in the measure's own sign
    assert (down.low, down.high) == (pytest.approx(-up.high), pytest.approx(-up.low))
    assert down.low <= down.high


def test_lower_is_better_counts_the_side_with_the_smaller_number_as_better():
    r = judge([(1, 10.0, 6.0), (2, 8.0, 7.0), (3, 5.0, 9.0), (4, 5.0, 5.0)], tickets=4, looks=[], min_difference=None, lower_is_better=True, unit="minutes")
    assert (r.b_better, r.a_better, r.equal) == (2, 1, 1)
    assert r.mean_difference == pytest.approx(-0.25)  # B minus A, in minutes


def test_lower_is_better_reason_has_the_unit_and_the_own_sign():
    faster = [(i, 10.0 + 0.1 * (i % 3), 6.0 + 0.1 * (i % 2)) for i in range(10)]
    r = judge(faster, tickets=10, looks=[], min_difference=1.0, lower_is_better=True, unit="minutes")
    assert r.verdict == "clear" and r.mean_difference < 0 and r.low <= r.mean_difference <= r.high < 0
    assert "B minus A is -4" in r.reason and " minutes (90% range" in r.reason and "by at least 1 minutes" in r.reason
    slower = judge([(i, 6.0 + 0.1 * (i % 2), 10.0 + 0.1 * (i % 3)) for i in range(10)], tickets=10, looks=[], min_difference=1.0, lower_is_better=True, unit="minutes")
    assert slower.verdict == "worse" and slower.mean_difference > 0 and slower.a_better == 10


def test_a_fraction_reads_as_before_with_the_default_arguments():
    explicit = one(MIXED, lower_is_better=False, unit="fraction")
    assert explicit == one(MIXED) and "minutes" not in explicit.reason
