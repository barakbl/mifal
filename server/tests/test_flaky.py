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


def rec(engine, head="a1", source="retry", at=T0, both=False, test=TID, excerpt="E   assert 1 == 2"):
    return flaky.record_flake(engine, test, pr=7, head=head, run_url="https://x/runs/1", source=source,
                              both_attempts_failed=both, now=at, excerpt=excerpt)


def test_first_flake_is_new_and_counted(engine):
    r = rec(engine)
    assert r.new and r.added and r.row.count == 1 and r.row.state == "active"
    assert flaky.get(engine, TID).count == 1


def test_same_report_twice_is_one_occurrence(engine):
    rec(engine)
    again = rec(engine)
    assert not again.added and again.row.count == 1


def test_two_flakes_in_a_week_are_due_a_fix_ticket_once(engine):
    rec(engine, "a1", at=T0)
    assert not flaky.fix_ticket_due(flaky.get(engine, TID), T0)
    rec(engine, "c3", at=T0 + timedelta(days=2))
    assert flaky.claim_fix_ticket(engine, TID, T0 + timedelta(days=2))
    assert not flaky.claim_fix_ticket(engine, TID, T0 + timedelta(days=2))  # claimed: no second ticket
    flaky.set_fix_ticket(engine, TID, 55)
    rec(engine, "d4", at=T0 + timedelta(days=3))
    row = flaky.get(engine, TID)
    assert row.fix_ticket == 55 and row.count == 3 and not flaky.fix_ticket_due(row, T0 + timedelta(days=3))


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
    flaky.set_fix_proof(engine, [TID], True)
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
                              run="12/3", step="05-run-tests", excerpt="E   assert 1 == 2")


@pytest.mark.parametrize("source", ["check", "repair"])
def test_a_local_source_stores_the_run_step_and_commit(engine, source):
    local(engine, source)
    (o,) = flaky.occurrences(flaky.get(engine, TID))
    assert (o["source"], o["run"], o["step"], o["head"]) == (source, "12/3", "05-run-tests", "l1")


def test_a_check_and_a_repair_on_one_commit_are_two_occurrences_but_a_repeat_is_not(engine):
    assert local(engine, "check").added and local(engine, "repair").added
    assert not local(engine, "check").added
    row = flaky.get(engine, TID)
    assert len(flaky.occurrences(row)) == 2 and row.count == 1  # one run: one count


def test_local_flakes_count_towards_the_fix_ticket_but_not_the_quarantine(engine):
    local(engine, "check", head="l1", at=T0)
    flaky.record_flake(engine, TID, pr=None, head="l3", run_url="", source="base", now=T0 + timedelta(days=1),
                       run="13/1", excerpt="E   assert 1 == 2")  # a second run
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


def test_two_local_runs_in_seven_days_open_one_low_priority_fix_ticket(tmp_path):
    import asyncio

    from mifal import flaky_tickets
    from mifal.db import IssueRow as Row
    from mifal.github.fake import FakeGitHub

    engine = make_engine(tmp_path / "t.sqlite")
    create_tables(engine)
    for i in range(2):
        flaky.record_flake(engine, TID, pr=None, head=f"h{i}", run_url="", source="check", run=f"{i}/1", step="s",
                           excerpt="E   assert 1 == 2")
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


# ---- the 7-8 Dec cleanup and the dormant state (#614) -----------------------------------------------------------

IN = flaky.INCIDENT_START + timedelta(hours=5)  # inside the incident window
NEVER = lambda n: False  # noqa: E731


def test_the_cleanup_removes_exactly_the_incidents_base_records(engine):
    rec(engine, "b1", source="base", at=IN, test="only", excerpt="")  # emptied: the row goes
    rec(engine, "b1", source="base", at=IN, test="mixed", excerpt="")
    rec(engine, "r1", source="retry", at=IN + timedelta(hours=1), test="mixed")  # another source in the window stays
    rec(engine, "b0", source="base", at=flaky.INCIDENT_START - timedelta(minutes=1), test="mixed", excerpt="")  # before it stays
    rec(engine, "b2", source="base", at=flaky.INCIDENT_END + timedelta(minutes=1), test="mixed", excerpt="")  # after it stays
    flaky.record_flake(engine, "mixed", pr=None, head="b3", run_url="", source="base", now=IN, excerpt="E assert")  # excerpt stays
    out = flaky.cleanup_base_incident(engine, NEVER)
    assert out == {"occurrences_removed": 2, "rows_deleted": 1, "rows_recomputed": 1, "links_cleared": 0}
    assert flaky.get(engine, "only") is None
    row = flaky.get(engine, "mixed")
    assert sorted(o["head"] for o in flaky.occurrences(row)) == ["b0", "b2", "b3", "r1"]
    assert row.count == 4
    assert flaky._aware(row.first_seen) == flaky.INCIDENT_START - timedelta(minutes=1)
    assert flaky._aware(row.last_seen) == flaky.INCIDENT_END + timedelta(minutes=1)


def test_the_cleanup_is_idempotent(engine):
    rec(engine, "b1", source="base", at=IN, test="only", excerpt="")
    rec(engine, "r1", source="retry", at=IN, test="kept")
    rec(engine, "b1", source="base", at=IN, test="kept", excerpt="")
    flaky.set_fix_ticket(engine, "kept", 5)
    flaky.cleanup_base_incident(engine, lambda n: True)
    before = [(r.test_id, r.count, r.occurrences_json, r.fix_ticket) for r in flaky.list_all(engine)]
    assert flaky.cleanup_base_incident(engine, lambda n: True) == {
        "occurrences_removed": 0, "rows_deleted": 0, "rows_recomputed": 0, "links_cleared": 0}
    assert [(r.test_id, r.count, r.occurrences_json, r.fix_ticket) for r in flaky.list_all(engine)] == before


def test_the_cleanup_clears_the_link_to_a_not_planned_ticket_only(engine):
    for test, ticket in (("np", 10), ("done", 11), ("open", 12)):
        rec(engine, "r1", test=test)
        flaky.set_fix_ticket(engine, test, ticket)
    out = flaky.cleanup_base_incident(engine, lambda n: n == 10)
    assert out["links_cleared"] == 1
    assert [flaky.get(engine, t).fix_ticket for t in ("np", "done", "open")] == [None, 11, 12]


def test_seven_days_without_an_occurrence_make_a_row_dormant(engine):
    rec(engine, "a1", test="old", at=T0)
    rec(engine, "a1", test="recent", at=T0 + timedelta(days=2))
    rec(engine, "a1", test="ticketed", at=T0)
    flaky.set_fix_ticket(engine, "ticketed", 9)
    rec(engine, "a1", test="closed", at=T0)
    flaky.set_fix_ticket(engine, "closed", 8)
    now = T0 + timedelta(days=8)
    assert sorted(flaky.retire_dormant(engine, lambda n: n == 9, now)) == ["closed", "old"]
    assert flaky.retire_dormant(engine, lambda n: n == 9, now) == []  # nothing left to retire
    states = {r.test_id: r.state for r in flaky.list_all(engine)}
    assert states == {"old": "dormant", "recent": "active", "ticketed": "active", "closed": "dormant"}


def test_a_new_occurrence_makes_a_dormant_row_active_again_as_a_new_episode(engine):
    rec(engine, "a1", at=T0)
    rec(engine, "a2", at=T0 + timedelta(days=1))
    assert flaky.retire_dormant(engine, NEVER, T0 + timedelta(days=9)) == [TID]
    again = rec(engine, "a3", at=T0 + timedelta(days=10))
    assert again.new and again.added
    row = flaky.get(engine, TID)
    assert row.state == "active" and row.count == 1 and row.fix_ticket is None


def test_a_dormant_row_is_ignored_by_known_flaky_quarantine_and_fix_tickets(engine):
    rec(engine, "a1", both=True, at=T0)
    rec(engine, "a2", both=True, at=T0 + timedelta(hours=1))
    rec(engine, "a3", at=T0 + timedelta(hours=2))
    now = T0 + timedelta(hours=3)
    assert flaky.known_flaky(engine, [TID], now) and flaky.quarantine_due(flaky.get(engine, TID), now)
    with Session(engine) as s:
        row = s.get(FlakyTest, TID)
        row.state = "dormant"
        s.add(row)
        s.commit()
    row = flaky.get(engine, TID)
    assert flaky.known_flaky(engine, [TID], now) == {}
    assert not flaky.quarantine_due(row, now) and not flaky.fix_ticket_due(row, now)
    assert flaky.quarantine(engine, TID) is False


def rec_run(engine, run, source="check", at=T0, excerpt="E   assert 1 == 2", load=False, test=TID):
    return flaky.record_flake(engine, test, pr=None, head="base1", run_url="", source=source, now=at, run=run,
                              step=f"s-{source}", excerpt=excerpt, load=load)


def test_one_run_counts_once_whatever_the_source(engine):
    rec_run(engine, "5/1", "repair")
    rec_run(engine, "5/1", "check")
    row = flaky.get(engine, TID)
    assert len(flaky.occurrences(row)) == 2 and row.count == 1
    assert flaky.runs_seen(row, T0) == 1 and not flaky.fix_ticket_due(row, T0)
    rec_run(engine, "6/1", "check", at=T0 + timedelta(days=1))
    row = flaky.get(engine, TID)
    assert row.count == 2 and flaky.runs_seen(row, T0 + timedelta(days=1)) == 2
    assert flaky.fix_ticket_due(row, T0 + timedelta(days=1))


def test_ci_retry_and_rerun_of_one_head_count_once(engine):
    rec(engine, "a1", source="retry")
    rec(engine, "a1", source="rerun")
    row = flaky.get(engine, TID)
    assert row.count == 1 and flaky.runs_seen(row, T0) == 1


def test_a_load_occurrence_is_shown_but_does_not_count(engine):
    rec_run(engine, "5/1", load=True)
    rec_run(engine, "6/1", load=True, source="repair")
    row = flaky.get(engine, TID)
    assert row.count == 0 and flaky.runs_seen(row, T0) == 0 and flaky.load_runs(row, T0) == 2
    assert not flaky.fix_ticket_due(row, T0)
    again = rec_run(engine, "5/1")  # the same occurrence repeats with fewer runs going: it counts
    assert again.added
    row = flaky.get(engine, TID)
    assert row.count == 1 and flaky.runs_seen(row, T0) == 1 and flaky.load_runs(row, T0) == 1
    rec_run(engine, "7/1", at=T0 + timedelta(hours=1))
    assert flaky.fix_ticket_due(flaky.get(engine, TID), T0 + timedelta(hours=1))


@pytest.mark.parametrize("text,expected", [
    ("TimeoutError: condition not met", True), ("Failed: Timeout >120.0s", True),
    ("engine did not become idle", True), ("assert 1 == 2", False), ("", False)])
def test_is_timeout(text, expected):
    assert flaky.is_timeout(text) is expected


def test_the_view_gives_the_runs_and_the_runs_under_load(engine):
    from mifal.api.flaky_routes import view

    rec_run(engine, "5/1", "repair")
    rec_run(engine, "5/1", "check")
    rec_run(engine, "6/1", "check", load=True)
    v = view(flaky.get(engine, TID), T0)
    assert (v.runs, v.load_runs) == (1, 1)
    assert [o.load for o in v.occurrences] == [True, False, False]


def test_mark_fixed_stores_the_cause_once_and_a_second_call_keeps_it(engine):
    rec(engine)
    flaky.set_fix_ticket(engine, TID, 9)
    asked: list[int] = []

    def cause() -> str:
        asked.append(1)
        return "Two runs raced.  \n"

    assert flaky.mark_fixed(engine, 9, cause=cause, now=T0) == [TID]
    row = flaky.get(engine, TID)
    assert row.cause == "Two runs raced." and row.cause_at is not None
    assert flaky.mark_fixed(engine, 9, cause=lambda: "A later answer.") == []  # sync calls it on every pass
    assert flaky.get(engine, TID).cause == "Two runs raced." and asked == [1]


def test_mark_fixed_corrects_a_wrong_merge_sha_on_a_later_call(engine):
    rec(engine)
    flaky.set_fix_ticket(engine, TID, 9)
    assert flaky.mark_fixed(engine, 9, "", now=T0) == [TID]
    assert flaky.get(engine, TID).fixed_sha in ("", None)
    assert flaky.mark_fixed(engine, 9, "abc") == []  # not newly fixed: duplicates are not closed twice
    row = flaky.get(engine, TID)
    assert row.fixed_sha == "abc" and row.state == "unproven" and row.fixed_at is not None


def test_mark_fixed_redacts_and_caps_the_cause(engine):
    rec(engine)
    flaky.set_fix_ticket(engine, TID, 9)
    secret = "ghp_" + "A1b2C3d4" * 5
    flaky.mark_fixed(engine, 9, cause=lambda: f"{secret} " + "k" * 500)
    cause = flaky.get(engine, TID).cause
    assert secret not in cause and len(cause) == flaky.CAUSE_CAP


def test_a_new_fix_without_a_line_clears_the_cause_of_the_earlier_one(engine):
    rec(engine)
    flaky.set_fix_ticket(engine, TID, 9)
    flaky.mark_fixed(engine, 9, cause=lambda: "First cause.", now=T0)
    rec(engine, "z9", at=T0 + timedelta(days=30))  # it flakes again: the last cause stays until the next fix
    assert flaky.get(engine, TID).state == "active" and flaky.get(engine, TID).cause == "First cause."
    assert flaky.recent_causes(engine) == [(TID, "First cause.")]
    flaky.set_fix_ticket(engine, TID, 10)
    flaky.set_fix_proof(engine, [TID], True)
    flaky.mark_fixed(engine, 10, cause=lambda: "")
    row = flaky.get(engine, TID)
    assert row.state == "fixed" and row.cause == "" and row.cause_at is None
    assert flaky.recent_causes(engine) == []


def test_a_cause_lookup_that_raises_still_marks_the_test_fixed(engine):
    rec(engine)
    flaky.set_fix_ticket(engine, TID, 9)

    def broken() -> str:
        raise OSError("run.json is gone")

    flaky.set_fix_proof(engine, [TID], True)
    assert flaky.mark_fixed(engine, 9, "abc", cause=broken) == [TID]
    row = flaky.get(engine, TID)
    assert row.state == "fixed" and row.fixed_sha == "abc" and row.cause == ""


def test_recent_causes_are_newest_first_and_limited(engine):
    for i in range(7):
        test = f"tests/t.py::t{i}"
        rec(engine, test=test)
        flaky.set_fix_ticket(engine, test, 20 + i)
        flaky.mark_fixed(engine, 20 + i, cause=lambda i=i: f"cause {i}", now=T0 + timedelta(days=i))
    rec(engine, test="tests/t.py::none")  # no cause: left out
    assert [c for _, c in flaky.recent_causes(engine)] == [f"cause {i}" for i in (6, 5, 4, 3, 2)]
    assert len(flaky.recent_causes(engine, limit=3)) == 3


# ---- a fix that is not proven (#1519) ---------------------------------------------------------------------------


def _merged_without_proof(engine, ticket=9, sha="f" * 40, at=T0):
    rec(engine, "a1", at=at)
    flaky.set_fix_ticket(engine, TID, ticket)
    assert flaky.mark_fixed(engine, ticket, sha, now=at + timedelta(days=1)) == [TID]


def test_a_merge_without_a_proof_is_unproven_and_a_repeated_merge_only_corrects_the_sha(engine):
    _merged_without_proof(engine)
    row = flaky.get(engine, TID)
    assert row.state == "unproven" and row.fixed_sha == "f" * 40 and row.fixed_at is not None
    assert flaky.mark_fixed(engine, 9, "e" * 40) == []  # the sync calls it again for every merged PR
    again = flaky.get(engine, TID)  # only the sha is corrected: the state and the date stay
    assert again.fixed_sha == "e" * 40 and again.state == "unproven" and again.fixed_at == row.fixed_at


def test_a_proof_makes_the_merge_fixed(engine):
    rec(engine, "a1")
    flaky.set_fix_ticket(engine, TID, 9)
    flaky.set_fix_proof(engine, [TID], True)
    flaky.mark_fixed(engine, 9)
    assert flaky.get(engine, TID).state == "fixed"


def test_a_failed_proof_is_still_unproven(engine):
    rec(engine, "a1")
    flaky.set_fix_ticket(engine, TID, 9)
    flaky.set_fix_proof(engine, [TID], False)
    flaky.mark_fixed(engine, 9)
    assert flaky.get(engine, TID).state == "unproven"


def test_an_unproven_fix_is_fixed_after_14_quiet_days_not_before(engine):
    _merged_without_proof(engine)
    merged = T0 + timedelta(days=1)
    assert flaky.settle_unproven(engine, merged + timedelta(days=13)) == []
    assert flaky.settle_unproven(engine, merged + timedelta(days=14)) == [TID]
    assert flaky.get(engine, TID).state == "fixed"


def test_one_new_failure_after_an_unproven_fix_opens_a_ticket_with_the_older_one_linked(engine):
    _merged_without_proof(engine)
    r = rec(engine, "z9", at=T0 + timedelta(days=3))
    row = r.row
    assert r.new and row.state == "active" and row.count == 1
    assert row.prior_ticket == 9 and row.fix_ticket is None and row.fixed_sha == "f" * 40
    assert flaky.fix_ticket_due(row, T0 + timedelta(days=3))  # one failure is enough
    body = flaky.fix_ticket_body(row)
    assert "Earlier attempt" in body and "#9" in body and "not proven" in body and ("f" * 7) in body


def test_a_load_failure_does_not_reopen_an_unproven_fix(engine):
    _merged_without_proof(engine)
    flaky.record_flake(engine, TID, pr=None, head="z9", run_url="", source="check", now=T0 + timedelta(days=3),
                       load=True, excerpt="TimeoutError")
    row = flaky.get(engine, TID)
    assert row.state == "unproven" and row.fix_ticket == 9 and row.prior_ticket is None


def test_a_failure_only_on_commits_without_the_fix_puts_the_row_back(engine):
    _merged_without_proof(engine)
    rec(engine, "old1", at=T0 + timedelta(days=3))
    assert flaky.get(engine, TID).state == "active"
    flaky.drop_before_fix(engine, TID, lambda fix, head: False)  # no head contains the fix
    row = flaky.get(engine, TID)
    assert row.state == "unproven" and row.fix_ticket == 9 and row.prior_ticket is None


def test_the_seed_of_a_failure_is_kept_and_shown(engine):
    flaky.record_flake(engine, TID, pr=None, head="n1", run_url="", source="nightly", now=T0, seed=17, excerpt="E boom")
    row = flaky.get(engine, TID)
    assert flaky.occurrences(row)[0]["seed"] == 17
    assert "MIFAL_TEST_SEED=17" in "\n".join(flaky.occurrence_lines(row))


def test_fix_test_ids_reads_the_row_then_the_marker_then_the_title(engine):
    rec(engine, "a1")
    flaky.set_fix_ticket(engine, TID, 9)
    assert flaky.fix_test_ids(engine, 9, "x", "") == [TID]
    body = f"text\n\n{flaky.marker_of('tests/x.py::a>b')}"
    assert flaky.fix_test_ids(engine, 5, "x", body) == ["tests/x.py::a>b"]
    assert flaky.fix_test_ids(engine, 6, "Fix flaky test `tests/y.py::z`", "") == ["tests/y.py::z"]
    assert flaky.fix_test_ids(engine, 7, "Other", "") == []


def test_an_old_database_gets_the_proof_columns_and_keeps_its_rows(tmp_path):
    import sqlite3

    path = tmp_path / "old.sqlite"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE flaky_tests (test_id VARCHAR PRIMARY KEY, first_seen DATETIME, last_seen DATETIME, count INTEGER, "
                "state VARCHAR, quarantined_at DATETIME, fix_ticket INTEGER, fixed_sha VARCHAR, occurrences_json VARCHAR, "
                "quarantine_passes INTEGER, last_pass_head VARCHAR, ready_noted BOOLEAN, escalated BOOLEAN)")
    con.execute("INSERT INTO flaky_tests VALUES ('t.py::t', '2026-12-01 00:00:00', '2026-12-02 00:00:00', 2, 'fixed', NULL, 4, "
                "'abc', '[]', 0, '', 0, 0)")
    con.commit()
    con.close()
    engine = make_engine(path)
    create_tables(engine)
    row = flaky.get(engine, "t.py::t")
    assert row.state == "fixed" and row.fix_ticket == 4  # a fix that is fixed today stays fixed
    assert row.fix_proof == "" and row.fixed_at is None and row.prior_ticket is None
