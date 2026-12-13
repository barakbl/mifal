"""The flake budget: the share of base-branch pushes with a retried test and the active flaky tests (flake_budget.py)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from engine_stubs import Harness
from test_api_integration import live  # noqa: F401  (fixture)

from mifal import base_health, flake_budget, flaky, merge_ci

DATA = Path(__file__).parent / "data"
NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def push(h, n: int, retried: bool, age_days: float = 0.0) -> None:
    assert flake_budget.record_push(h.engine, f"{n:040x}", retried, now=NOW - timedelta(days=age_days))


def active(h, n: int) -> None:
    for i in range(n):
        flaky.record_flake(h.engine, f"tests/t.py::t{i}", pr=None, head="h", run_url="", source="retry", now=NOW)


def test_the_share_counts_only_the_last_seven_days_and_the_banner_needs_more_than_two_percent(tmp_path) -> None:
    h = Harness(tmp_path)
    assert flake_budget.compute(h.engine, NOW) == {
        "pushes": 0, "retried": 0, "share": 0.0, "active": 0, "banner": False,
        "max_share": flake_budget.MAX_SHARE, "max_active": flake_budget.MAX_ACTIVE, "over_share": False, "over_active": False,
    }
    for n in range(50):
        push(h, n, retried=(n == 0))
    push(h, 100, True, age_days=9)  # too old
    got = flake_budget.compute(h.engine, NOW)
    assert (got["pushes"], got["retried"], got["share"]) == (50, 1, 0.02) and got["banner"] is False  # exactly 2%: no banner
    push(h, 51, True)
    got = flake_budget.compute(h.engine, NOW)
    assert got["retried"] == 2 and got["banner"] is True


def test_more_than_five_active_flaky_tests_show_the_banner_and_quarantined_or_old_ones_do_not_count(tmp_path) -> None:
    h = Harness(tmp_path)
    active(h, 5)
    assert flake_budget.compute(h.engine, NOW)["active"] == 5 and not flake_budget.compute(h.engine, NOW)["banner"]
    flaky.record_flake(h.engine, "tests/t.py::six", pr=None, head="h", run_url="", source="retry", now=NOW)
    assert flake_budget.compute(h.engine, NOW)["banner"] is True
    flaky.quarantine(h.engine, "tests/t.py::six", NOW)
    flaky.record_flake(h.engine, "tests/t.py::old", pr=None, head="h", run_url="", source="retry", now=NOW - timedelta(days=9))
    got = flake_budget.compute(h.engine, NOW)
    assert got["active"] == 5 and got["banner"] is False


def test_a_push_is_counted_once(tmp_path) -> None:
    h = Harness(tmp_path)
    assert flake_budget.record_push(h.engine, "a" * 40, True) is True
    assert flake_budget.record_push(h.engine, "a" * 40, False) is False
    assert flake_budget.compute(h.engine)["retried"] == 1


def test_the_base_health_pass_counts_the_push_from_the_report_it_reads_for_the_test_times(tmp_path) -> None:
    h = Harness(tmp_path)
    h.gh.set_run_report(7, merge_ci.TEST_REPORT, (DATA / "junit_green_retry.xml").read_text())  # a retried test that passed
    h.gh.set_run_report(8, merge_ci.TEST_REPORT, (DATA / "junit_shard_2.xml").read_text())
    base_health.record_test_times(h.gh, h.engine, "a" * 40, 7)
    base_health.record_test_times(h.gh, h.engine, "a" * 40, 7)
    base_health.record_test_times(h.gh, h.engine, "b" * 40, 8)
    got = flake_budget.compute(h.engine)
    assert (got["pushes"], got["retried"]) == (2, 1)


def test_the_board_payload_carries_the_budget(live) -> None:
    from api_helpers import R, ctx_of

    engine = ctx_of(live).engine
    flake_budget.record_push(engine, "a" * 40, True)
    for i in range(6):
        flaky.record_flake(engine, f"tests/t.py::t{i}", pr=None, head="h", run_url="", source="retry")
    board = live.get(f"{R}/workflows/default/board").json()
    assert board["flake_budget"]["banner"] is True and board["flake_budget"]["active"] == 6
    assert board["flake_budget"]["pushes"] == 1 and board["flake_budget"]["share"] == 1.0


def test_the_budget_says_which_limit_was_crossed(tmp_path) -> None:
    h = Harness(tmp_path)
    active(h, 6)
    got = flake_budget.compute(h.engine, NOW)
    assert (got["over_active"], got["over_share"], got["banner"]) == (True, False, True)
    push(h, 1, True)
    got = flake_budget.compute(h.engine, NOW)
    assert (got["over_active"], got["over_share"]) == (True, True)
