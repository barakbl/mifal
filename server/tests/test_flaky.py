from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import Session

from mifal import flaky
from mifal.db import FlakyTest, IssueRow, create_tables, make_engine

T0 = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
TID = "tests/t.py::t"


@pytest.fixture
def engine(tmp_path):
    e = make_engine(tmp_path / "db.sqlite")
    create_tables(e)
    return e


def rec(engine, head="a1", source="retry", at=T0, both=False, test=TID):
    return flaky.record_flake(engine, test, pr=7, head=head, run_url="https://x/runs/1", source=source,
                              both_attempts_failed=both, now=at)


def test_first_flake_is_new_and_counted(engine):
    r = rec(engine)
    assert r.new and r.added and r.row.count == 1 and r.row.state == "active"
    assert flaky.get(engine, TID).count == 1


def test_same_report_twice_is_one_occurrence(engine):
    rec(engine)
    again = rec(engine)
    assert not again.added and again.row.count == 1


def test_three_flakes_in_a_week_are_due_a_fix_ticket_once(engine):
    rec(engine, "a1", at=T0)
    rec(engine, "b2", at=T0 + timedelta(days=1))
    assert not flaky.fix_ticket_due(flaky.get(engine, TID), T0 + timedelta(days=1))
    rec(engine, "c3", at=T0 + timedelta(days=2))
    assert flaky.claim_fix_ticket(engine, TID, T0 + timedelta(days=2))
    assert not flaky.claim_fix_ticket(engine, TID, T0 + timedelta(days=2))  # claimed: no second ticket
    flaky.set_fix_ticket(engine, TID, 55)
    rec(engine, "d4", at=T0 + timedelta(days=3))
    row = flaky.get(engine, TID)
    assert row.fix_ticket == 55 and row.count == 4 and not flaky.fix_ticket_due(row, T0 + timedelta(days=3))


def test_flakes_more_than_a_week_apart_do_not_open_a_ticket(engine):
    rec(engine, "a1", at=T0)
    rec(engine, "b2", at=T0 + timedelta(days=9))
    assert not flaky.fix_ticket_due(flaky.get(engine, TID), T0 + timedelta(days=9))


def test_release_fix_ticket_claim(engine):
    rec(engine, "a1")
    rec(engine, "b2")
    rec(engine, "c3")
    assert flaky.claim_fix_ticket(engine, TID, T0)
    flaky.release_fix_ticket(engine, TID)
    assert flaky.claim_fix_ticket(engine, TID, T0)


def test_quarantine_needs_two_double_failures(engine):
    rec(engine, "a1", source="rerun", both=True)
    assert not flaky.quarantine_due(flaky.get(engine, TID), T0)
    rec(engine, "b2", source="rerun", both=False)
    assert not flaky.quarantine_due(flaky.get(engine, TID), T0)
    rec(engine, "c3", source="rerun", both=True)
    row = flaky.get(engine, TID)
    assert flaky.quarantine_due(row, T0)
    assert flaky.quarantine(engine, row.test_id, T0)
    assert not flaky.quarantine(engine, row.test_id, T0)
    assert flaky.quarantined_ids(engine) == {TID}


def test_only_the_last_ten_occurrences_are_kept(engine):
    for i in range(12):
        rec(engine, f"h{i}")
    row = flaky.get(engine, TID)
    assert row.count == 12 and len(flaky.occurrences(row)) == 10


def test_fixed_then_flaky_again_starts_over(engine):
    rec(engine, "a1")
    flaky.set_fix_ticket(engine, TID, 9)
    assert flaky.mark_fixed(engine, 9) == [TID]
    assert flaky.get(engine, TID).state == "fixed"
    r = rec(engine, "z9", at=T0 + timedelta(days=30))
    assert r.new and r.row.state == "active" and r.row.count == 1 and r.row.fix_ticket is None


def test_deadline_counts_and_escalates_the_fix_ticket(engine):
    rec(engine, "a1")
    flaky.set_fix_ticket(engine, TID, 55)
    flaky.quarantine(engine, TID, T0)
    with Session(engine) as s:
        s.add(IssueRow(number=55, low_priority=True, queue_pos=9.0))
        s.add(IssueRow(number=3, queue_pos=1.0))
        s.commit()
    assert flaky.overdue_count(engine, T0 + timedelta(days=6)) == 0
    assert flaky.escalate_overdue(engine, T0 + timedelta(days=6)) == []
    now = T0 + timedelta(days=8)
    assert flaky.overdue_count(engine, now) == 1
    assert flaky.days_quarantined(flaky.get(engine, TID), now) == 8
    assert flaky.escalate_overdue(engine, now) == [55]
    assert flaky.escalate_overdue(engine, now) == []  # once
    with Session(engine) as s:
        t = s.get(IssueRow, 55)
        assert not t.low_priority and t.queue_pos < 1.0


def test_twenty_quarantine_passes_in_a_row_are_ready_once(engine):
    rec(engine, "a1")
    flaky.quarantine(engine, TID, T0)
    ready = []
    for i in range(20):
        ready += flaky.record_quarantine_run(engine, f"h{i}", {TID: True})
    assert [r.test_id for r in ready] == [TID]
    assert flaky.record_quarantine_run(engine, "h20", {TID: True}) == []
    flaky.record_quarantine_run(engine, "h21", {TID: False})
    assert flaky.get(engine, TID).quarantine_passes == 0


def test_same_head_counts_once_for_the_streak(engine):
    rec(engine, "a1")
    flaky.quarantine(engine, TID, T0)
    flaky.record_quarantine_run(engine, "h1", {TID: True})
    flaky.record_quarantine_run(engine, "h1", {TID: True})
    assert flaky.get(engine, TID).quarantine_passes == 1


def test_ticket_body_lists_occurrences_and_docs(engine):
    rec(engine, "abcdef1234")
    row = flaky.get(engine, TID)
    body = flaky.fix_ticket_body(row, {TID: "boom"})
    assert "`abcdef1`" in body and "PR #7" in body and "docs/flaky-tests.md" in body and "boom" in body
    assert isinstance(row, FlakyTest)



# ---- local sources (#243) ---------------------------------------------------------------------------------------


def local(engine, source, head="l1", at=T0, test=TID):
    return flaky.record_flake(engine, test, pr=None, head=head, run_url="", source=source, now=at,
                              run="12/3", step="05-run-tests")


@pytest.mark.parametrize("source", ["check", "repair"])
def test_a_local_source_stores_the_run_step_and_commit(engine, source):
    local(engine, source)
    (o,) = flaky.occurrences(flaky.get(engine, TID))
    assert (o["source"], o["run"], o["step"], o["head"]) == (source, "12/3", "05-run-tests", "l1")


def test_a_check_and_a_repair_on_one_commit_are_two_occurrences_but_a_repeat_is_not(engine):
    assert local(engine, "check").added and local(engine, "repair").added
    assert not local(engine, "check").added
    assert flaky.get(engine, TID).count == 2


def test_local_flakes_count_towards_the_fix_ticket_but_not_the_quarantine(engine):
    local(engine, "check", head="l1", at=T0)
    local(engine, "repair", head="l2", at=T0 + timedelta(days=1))
    local(engine, "base", head="l3", at=T0 + timedelta(days=1))
    row = flaky.get(engine, TID)
    assert flaky.fix_ticket_due(row, T0 + timedelta(days=2))
    assert not flaky.quarantine_due(row, T0 + timedelta(days=2))


def test_known_flaky_needs_an_active_test_seen_in_the_last_week(engine):
    rec(engine, test="a", at=T0)
    rec(engine, test="b", at=T0 - timedelta(days=3))
    rec(engine, test="q", at=T0)
    flaky.quarantine(engine, "q")
    rec(engine, test="f", at=T0)
    flaky.set_fix_ticket(engine, "f", 9)
    flaky.mark_fixed(engine, 9)
    now = T0 + timedelta(days=5)
    assert set(flaky.known_flaky(engine, ["a", "b", "q", "f", "unknown"], now)) == {"a"}
    assert set(flaky.known_flaky(engine, ["a"], T0 + timedelta(days=8))) == set()


def test_the_fix_ticket_body_says_where_a_local_flake_came_from(engine):
    local(engine, "check")
    body = flaky.fix_ticket_body(flaky.get(engine, TID))
    assert "seen in a local check · run 12/3 step 05-run-tests" in body


# ---- any source, overloaded runs, the clean-up (#383) -------------------------------------------------------------


def test_three_local_occurrences_in_seven_days_open_one_low_priority_fix_ticket(tmp_path):
    import asyncio

    from mifal import flaky_tickets
    from mifal.db import IssueRow as Row
    from mifal.github.fake import FakeGitHub

    engine = make_engine(tmp_path / "t.sqlite")
    create_tables(engine)
    for i in range(3):
        flaky.record_flake(engine, TID, pr=None, head=f"h{i}", run_url="", source="check", run="1/1", step="s")
    hub = FakeGitHub()
    opened = asyncio.run(flaky_tickets.open_due(engine, hub, None, [TID]))
    assert opened == [TID]
    again = asyncio.run(flaky_tickets.open_due(engine, hub, None, [TID]))
    assert again == []  # claimed: one ticket
    row = flaky.get(engine, TID)
    assert row.fix_ticket
    with Session(engine) as s:
        assert s.get(Row, row.fix_ticket).low_priority is True


def test_a_run_that_retries_more_than_ten_tests_or_hits_a_full_disk_is_overloaded():
    assert not flaky.overloaded(10)
    assert flaky.overloaded(11)
    assert flaky.overloaded(0, "OSError: [Errno 28] ENOSPC")
    assert flaky.overloaded(0, "timeout after 600s")
    assert not flaky.overloaded(2, None)


def test_prune_keeps_rows_seen_twice_on_two_days(engine):
    rec(engine, "a1", test="once", at=T0)
    rec(engine, "a1", test="same-day", at=T0)
    rec(engine, "a2", test="same-day", at=T0 + timedelta(hours=1))
    rec(engine, "a1", test="repeat", at=T0)
    rec(engine, "a2", test="repeat", at=T0 + timedelta(days=1))
    rec(engine, "a1", test="ticketed", at=T0)
    flaky.set_fix_ticket(engine, "ticketed", 9)
    assert flaky.prune(engine, T0 + timedelta(days=30)) == 2
    assert {r.test_id for r in flaky.list_all(engine)} == {"repeat", "ticketed"}


@pytest.mark.parametrize("text", [
    "OSError: [Errno 24] Too many open files", "EMFILE", "sqlite3.OperationalError: unable to open database file",
    "ENOSPC", "No space left on device", "operation timed out"])
def test_environment_errors_are_not_flakes(text):
    assert flaky.environment_failure(2, [text, text]) is not None
    assert flaky.environment_failure(2, ["AssertionError", text]) is not None  # half is mostly enough
    assert flaky.environment_failure(2, ["AssertionError", "AssertionError"], text) is not None  # the run's own error


def test_failures_over_the_threshold_are_not_flakes():
    assert flaky.environment_failure(flaky.MAX_FLAKES_PER_RUN, []) is None
    assert flaky.environment_failure(flaky.MAX_FLAKES_PER_RUN + 1, []) is not None


def test_ordinary_failures_stay_flake_candidates():
    assert flaky.environment_failure(2, ["AssertionError: 1 != 2", "KeyError"]) is None
    assert flaky.environment_failure(3, ["AssertionError", "AssertionError", "Too many open files"]) is None
