"""Test time (docs/ci.md): per-test times from a JUnit report, the stored per-file times of the base branch, and the
comparison that warns on a PR. Pure logic over a scratch database; nothing touches the real ~/.mifal."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlmodel import Session, SQLModel, select

from mifal import db, test_time
from mifal.runtime import junit

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def report(cases: list[tuple[str, str, float]]) -> str:
    body = "".join(f'<testcase classname="{c}" name="{n}" time="{t}"/>' for c, n, t in cases)
    return f'<?xml version="1.0"?><testsuites><testsuite name="pytest">{body}</testsuite></testsuites>'


def times(cases) -> list[junit.CaseTime]:
    return junit.parse_times(report(cases))


@pytest.fixture()
def engine(tmp_path):
    eng = create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    SQLModel.metadata.create_all(eng, tables=db.REPO_TABLES)
    return eng


def test_parse_times_uses_the_last_attempt_and_tolerates_bad_times():
    xml = ('<testsuite>'
           '<testcase classname="tests.test_a" name="test_x" time="9.0"><failure/></testcase>'
           '<testcase classname="tests.test_a" name="test_x" time="1.5"/>'
           '<testcase classname="tests.test_a.TestK" name="test_y" time="oops"/>'
           '<testcase classname="tests.test_b" name="test_z"/>'
           '</testsuite>')
    got = {c.nodeid: c.seconds for c in junit.parse_times(xml)}
    assert got == {"tests/test_a.py::test_x": 1.5, "tests/test_a.py::TestK::test_y": 0.0, "tests/test_b.py::test_z": 0.0}


def test_parse_times_rejects_a_report_that_is_not_xml():
    with pytest.raises(ValueError):
        junit.parse_times("not xml")


def test_the_file_total_is_the_same_whatever_the_shard_split():
    a = times([("tests.test_a", "t1", 2.0), ("tests.test_a", "t2", 3.0), ("tests.test_b", "t3", 4.0)])
    shard1, shard2 = a[:1], a[1:]
    assert test_time.per_file(a) == test_time.per_file(shard1 + shard2)
    assert test_time.per_file(a)["tests/test_a.py"] == (5.0, 2)


def test_a_commit_is_recorded_once(engine):
    results = times([("tests.test_a", "t1", 2.0)])
    assert test_time.record(engine, "aaa", results, NOW) is True
    assert test_time.record(engine, "aaa", times([("tests.test_a", "t1", 99.0)]), NOW) is False
    assert test_time.commits(engine)[0].files == {"tests/test_a.py": 2.0}
    assert test_time.record(engine, "bbb", []) is False  # a report without tests stores nothing


def test_per_test_times_are_kept_for_the_newest_commit_only(engine):
    test_time.record(engine, "aaa", times([("tests.test_a", "old", 1.0)]), NOW - timedelta(days=1))
    test_time.record(engine, "bbb", times([("tests.test_a", "new", 1.0)]), NOW)
    with Session(engine) as s:
        rows = s.exec(select(db.TestCaseTime)).all()
    assert [(r.sha, r.test_id) for r in rows] == [("bbb", "tests/test_a.py::new")]
    assert len(test_time.commits(engine)) == 2  # per-file rows of both stay


def test_rows_older_than_90_days_are_dropped(engine):
    test_time.record(engine, "old", times([("tests.test_a", "t", 1.0)]), NOW - timedelta(days=91))
    test_time.record(engine, "new", times([("tests.test_a", "t", 1.0)]), NOW)
    assert [c.sha for c in test_time.commits(engine)] == ["new"]


def pr_vs_base(engine, base_cases, pr_cases, budget=20):
    test_time.record(engine, "base", times(base_cases), NOW)
    return test_time.compare(times(pr_cases), test_time.base(engine), budget)


def test_under_the_budget_does_not_warn(engine):
    c = pr_vs_base(engine, [("tests.test_a", "t1", 10.0)], [("tests.test_a", "t1", 25.0)])
    assert c.added_s == 15.0 and not c.warn


def test_over_the_budget_warns_and_says_how_much(engine):
    c = pr_vs_base(engine, [("tests.test_a", "t1", 10.0)], [("tests.test_a", "t1", 44.0)])
    assert c.added_s == 34.0 and c.warn and c.slow == []
    assert test_time.warning_text(c) == "Adds 34 s of tests"


def test_a_new_file_adds_its_whole_time(engine):
    c = pr_vs_base(engine, [("tests.test_a", "t1", 10.0)], [("tests.test_a", "t1", 10.0), ("tests.test_n", "t", 4.0)])
    assert c.added_s == 4.0


def test_a_new_test_over_five_seconds_warns_even_under_the_budget(engine):
    c = pr_vs_base(engine, [("tests.test_a", "t1", 10.0)], [("tests.test_a", "t1", 10.0), ("tests.test_a", "slow", 5.5)])
    assert c.added_s == 5.5 and c.warn and c.slow == [("tests/test_a.py::slow", 5.5)]


def test_an_old_slow_test_is_not_new(engine):
    c = pr_vs_base(engine, [("tests.test_a", "slow", 9.0)], [("tests.test_a", "slow", 9.5)])
    assert c.slow == [] and not c.warn


def test_a_file_missing_from_the_pr_report_never_subtracts(engine):
    c = pr_vs_base(engine, [("tests.test_a", "t1", 10.0), ("tests.test_b", "t2", 50.0)], [("tests.test_a", "t1", 12.0)])
    assert c.added_s == 2.0


def test_no_base_means_nothing_to_compare(engine):
    assert test_time.base(engine) is None


def test_series_with_no_data_is_empty(engine):
    assert test_time.series(engine, NOW) == {"totals": [], "slowest": [], "growth": []}


def test_series_total_slowest_and_growth(engine):
    test_time.record(engine, "c1", times([("tests.test_a", "t", 10.0), ("tests.test_b", "t", 5.0)]), NOW - timedelta(days=10))
    test_time.record(engine, "c2", times([("tests.test_a", "t", 11.0), ("tests.test_b", "t", 6.0)]), NOW - timedelta(days=5))
    test_time.record(engine, "c3", times([("tests.test_a", "t", 12.0), ("tests.test_b", "t", 20.0), ("tests.test_c", "t", 1.0)]), NOW)
    s = test_time.series(engine, NOW)
    assert [p["seconds"] for p in s["totals"]] == [15.0, 17.0, 33.0]
    assert s["slowest"][0] == {"file": "tests/test_b.py", "seconds": 20.0}
    # the growth is against c1, the newest commit at least 7 days older
    assert s["growth"][0] == {"file": "tests/test_b.py", "seconds": 20.0, "delta_s": 15.0}
    assert {g["file"] for g in s["growth"]} == {"tests/test_a.py", "tests/test_b.py", "tests/test_c.py"}


def test_growth_falls_back_to_the_oldest_commit_and_needs_two_commits(engine):
    test_time.record(engine, "c1", times([("tests.test_a", "t", 10.0)]), NOW - timedelta(days=2))
    assert test_time.series(engine, NOW)["growth"] == []
    test_time.record(engine, "c2", times([("tests.test_a", "t", 13.0)]), NOW)
    assert test_time.series(engine, NOW)["growth"] == [{"file": "tests/test_a.py", "seconds": 13.0, "delta_s": 3.0}]


def test_the_comment_has_the_marker_and_names_the_slow_tests(engine):
    c = pr_vs_base(engine, [("tests.test_a", "t1", 1.0)], [("tests.test_a", "t1", 1.0), ("tests.test_a", "slow", 30.0)])
    body = test_time.comment_body(c, "abcdef1234")
    assert body.startswith("<!-- mifal:test-time:abcdef1 -->")
    assert "tests/test_a.py::slow" in body and "not blocked" in body and "20 s" in body
