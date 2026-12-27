"""The Flaky tests panel's API and the board's quarantine banner count."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from api_helpers import R, ctx_of
from test_api_integration import live  # noqa: F401  (fixture)

from mifal import flaky


def test_the_registry_is_listed_quarantined_first(live):
    engine = ctx_of(live).engine
    assert live.get(f"{R}/flaky-tests").json() == []
    flaky.record_flake(engine, "tests/a.py::one", pr=5, head="abc", run_url="https://x/runs/1", source="retry")
    flaky.record_flake(engine, "tests/b.py::two", pr=6, head="def", run_url="", source="rerun", both_attempts_failed=True)
    flaky.set_fix_ticket(engine, "tests/b.py::two", 12)
    flaky.quarantine(engine, "tests/b.py::two", datetime.now(timezone.utc) - timedelta(days=9))

    rows = live.get(f"{R}/flaky-tests").json()

    assert [r["test_id"] for r in rows] == ["tests/b.py::two", "tests/a.py::one"]
    two, one = rows
    assert two["state"] == "quarantined" and two["days_quarantined"] == 9 and two["overdue"] is True
    assert two["fix_ticket"] == 12 and two["occurrences"][0]["both_attempts_failed"] is True
    assert one["state"] == "active" and one["count"] == 1 and one["days_quarantined"] is None and one["overdue"] is False
    assert one["fix_ticket"] is None and one["occurrences"][0]["pr"] == 5


def test_the_failure_text_of_a_retried_attempt_is_listed_and_capped(live):
    engine = ctx_of(live).engine
    flaky.record_flake(engine, "tests/a.py::one", pr=5, head="abc", run_url="", source="retry", excerpt="x" * 9000 + "END")
    flaky.record_flake(engine, "tests/a.py::two", pr=5, head="abc", run_url="", source="nightly")

    rows = {r["test_id"]: r for r in live.get(f"{R}/flaky-tests").json()}

    text = rows["tests/a.py::one"]["occurrences"][0]["excerpt"]
    assert len(text) == flaky.EXCERPT_CAP and text.endswith("END")
    assert rows["tests/a.py::two"]["occurrences"][0]["excerpt"] == ""
    assert rows["tests/a.py::two"]["occurrences"][0]["source"] == "nightly"


def test_the_board_counts_tests_quarantined_for_over_a_week(live):
    engine = ctx_of(live).engine
    board = lambda: live.get(f"{R}/workflows/default/board").json()  # noqa: E731
    assert board()["quarantine_overdue"] == 0
    assert "flake_budget" not in board()
    for test_id, days in (("t.py::old", 8), ("t.py::new", 3), ("t.py::older", 30)):
        flaky.record_flake(engine, test_id, pr=1, head=test_id, run_url="", source="rerun")
        flaky.quarantine(engine, test_id, datetime.now(timezone.utc) - timedelta(days=days))
    assert board()["quarantine_overdue"] == 2
    flaky.set_fix_ticket(engine, "t.py::old", 7)
    flaky.mark_fixed(engine, 7)  # its fix merged: no longer counted
    assert board()["quarantine_overdue"] == 1



def test_a_dormant_row_is_served_after_the_active_ones(live):
    engine = ctx_of(live).engine
    from datetime import datetime, timedelta, timezone

    old = datetime.now(timezone.utc) - timedelta(days=9)
    flaky.record_flake(engine, "tests/a.py::quiet", pr=1, head="x", run_url="", source="base", now=old)
    flaky.record_flake(engine, "tests/a.py::live", pr=1, head="y", run_url="", source="retry", now=old - timedelta(days=1))
    flaky.retire_dormant(engine, lambda n: False)
    flaky.record_flake(engine, "tests/a.py::live", pr=1, head="z", run_url="", source="rerun")
    rows = live.get(f"{R}/flaky-tests").json()
    assert [(r["test_id"], r["state"]) for r in rows] == [("tests/a.py::live", "active"), ("tests/a.py::quiet", "dormant")]
    assert rows[0]["occurrences"][0]["source"] == "rerun"


def test_the_cause_of_the_last_fix_is_listed(live):
    engine = ctx_of(live).engine
    flaky.record_flake(engine, "tests/a.py::fixed", pr=1, head="x", run_url="", source="retry")
    flaky.set_fix_ticket(engine, "tests/a.py::fixed", 7)
    flaky.mark_fixed(engine, 7, cause=lambda: "Two runs raced to the same step.")
    flaky.record_flake(engine, "tests/a.py::plain", pr=1, head="y", run_url="", source="retry")
    rows = {r["test_id"]: r for r in live.get(f"{R}/flaky-tests").json()}
    assert rows["tests/a.py::fixed"]["cause"] == "Two runs raced to the same step."
    assert rows["tests/a.py::plain"]["cause"] == ""
