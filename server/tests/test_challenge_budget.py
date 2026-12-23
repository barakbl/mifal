"""The Challenger's weekly budget (#1212): the ISO week in UTC, reserve / book / release, the cap. A fixed `now` is
passed in everywhere: no clock, no sleeps."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import Session, select

from mifal import challenge_budget as cb
from mifal import challenges as ch
from mifal import features
from mifal.db import ChallengeSpendRow, create_tables, make_engine
from mifal.home import Home, home_dir

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)  # a Sunday, ISO week 2026-W51
CAP = 25.0


@pytest.fixture
def engine(tmp_path):
    e = make_engine(tmp_path / "repo.db")
    create_tables(e)
    yield e
    e.dispose()


@pytest.fixture
def home() -> Home:
    h = Home(home_dir())
    features.set_feature(h, ch.TOGGLE, "on", by="test")
    return h


def test_week_is_iso_in_utc_and_starts_on_monday():
    assert cb.week_key(NOW) == "2026-W51"
    assert cb.week_start(NOW) == datetime(2026, 12, 14, tzinfo=timezone.utc)
    assert cb.week_end(NOW) == datetime(2026, 12, 21, tzinfo=timezone.utc)
    # 2026 has 53 ISO weeks: the year boundary
    assert cb.week_key(datetime(2027, 1, 3, 23, 59, 59, tzinfo=timezone.utc)) == "2026-W53"
    assert cb.week_key(datetime(2027, 1, 4, tzinfo=timezone.utc)) == "2027-W01"
    # another zone is read as UTC: Sunday 23:00 in UTC-5 is already Monday in UTC
    est = timezone(timedelta(hours=-5))
    assert cb.week_key(datetime(2026, 12, 20, 19, 0, tzinfo=est)) == "2026-W52"


def test_week_rolls_over_and_the_spent_amount_starts_again(engine, home):
    sunday_end = datetime(2026, 12, 20, 23, 59, 59, tzinfo=timezone.utc)
    monday = sunday_end + timedelta(seconds=1)
    cb.reserve(engine, "j1", 20, CAP, sunday_end, home=home)
    cb.book(engine, "j1", 20, sunday_end, home=home)
    assert cb.spent(engine, sunday_end) == 20
    assert cb.spent(engine, monday) == 0
    cb.reserve(engine, "j2", 20, CAP, monday, home=home)  # would be refused in the old week
    st = cb.status(engine, CAP, monday)
    assert st["week"] == "2026-W52" and st["spent_usd"] == 20 and st["blocked"] is None
    assert [w["spent_usd"] for w in st["weeks"]][-2:] == [20, 20]


def test_reserve_then_book_writes_the_real_amount_and_release_frees_the_hold(engine, home):
    cb.reserve(engine, "a", 1.0, CAP, NOW, kind="look", challenge_id=7, home=home)
    assert cb.spent(engine, NOW) == 1.0
    row = cb.book(engine, "a", 0.4, NOW, home=home)
    assert (row.status, row.amount, row.kind, row.challenge_id) == ("booked", 0.4, "look", 7)
    assert cb.spent(engine, NOW) == 0.4
    cb.reserve(engine, "b", 5.0, CAP, NOW, home=home)
    assert cb.release(engine, "b", home=home) is True and cb.release(engine, "b", home=home) is False
    assert cb.spent(engine, NOW) == 0.4


def test_booking_above_the_reserved_maximum_is_capped(engine, home):
    cb.reserve(engine, "a", 1.0, CAP, NOW, home=home)
    assert cb.book(engine, "a", 3.0, NOW, home=home).amount == 1.0


def test_book_without_a_hold_is_refused(engine, home):
    with pytest.raises(ch.ChallengeError) as e:
        cb.book(engine, "nope", 1.0, NOW, home=home)
    assert e.value.status == 404 and "next:" in e.value.message


def test_a_subscription_amount_counts_and_is_split_out(engine, home):
    cb.reserve(engine, "s", 2.0, CAP, NOW, billing="subscription", home=home)
    cb.book(engine, "s", 1.5, NOW, home=home)
    cb.reserve(engine, "p", 1.0, CAP, NOW, home=home)
    st = cb.status(engine, CAP, NOW)
    assert st["by_billing"] == {"api": 1.0, "subscription": 1.5} and st["spent_usd"] == 2.5


def test_the_kinds_table_has_count_share_and_the_free_work(engine, home):
    """#1312 D20: By kind lists each paid kind with its count and share, and the free work of the week after them."""
    from mifal.db import FactCheckRow, ScorecardRow

    for job, kind, amount in (("l1", "look", 3.0), ("l2", "look", 1.0)):
        cb.reserve(engine, job, amount, CAP, NOW, kind=kind, home=home)
        cb.book(engine, job, amount, NOW, home=home)
    with Session(engine) as s:
        s.add(FactCheckRow(subject="1", last_at=NOW.strftime("%Y-%m-%dT%H:%M:%S")))
        s.add(FactCheckRow(subject="2", last_at="2020-01-01T00:00:00"))
        s.add(ScorecardRow(ticket="1", seq=1, built_at=NOW))
        s.commit()
    kinds = cb.status(engine, CAP, NOW)["kinds"]
    assert kinds[0] == {"kind": "look", "count": 2, "spent_usd": 4.0, "share": 1.0, "free": False}
    assert [(k["kind"], k["count"], k["free"]) for k in kinds[1:]] == [("fact_check_runs", 1, True), ("scorecards", 1, True)]


def test_at_the_cap_a_paid_job_is_refused_with_a_readable_reason_and_free_work_goes_on(engine, home):
    cb.reserve(engine, "a", 25.0, CAP, NOW, home=home)
    with pytest.raises(cb.BudgetRefused) as e:
        cb.reserve(engine, "b", 0.01, CAP, NOW, home=home)
    msg = e.value.message
    assert msg.startswith("error: ") and " next: " in msg and "Monday 00:00 UTC" in msg and e.value.reason == "budget_cap"
    assert cb.reserve(engine, "free", 0, CAP, NOW, home=home).amount == 0
    st = cb.status(engine, CAP, NOW)
    assert st["blocked"] == {"reason": "budget_cap", "message": cb.refused_message(25.0, CAP, NOW)}
    cb.release(engine, "a", home=home)
    assert cb.status(engine, CAP, NOW)["blocked"] is None


def test_reserving_the_same_job_again_returns_the_hold(engine, home):
    a = cb.reserve(engine, "a", 10, CAP, NOW, home=home)
    assert cb.reserve(engine, "a", 10, CAP, NOW, home=home).id == a.id
    assert cb.spent(engine, NOW) == 10


def test_a_bad_kind_or_billing_or_amount_is_refused(engine, home):
    for kw in ({"kind": "x"}, {"billing": "x"}):
        with pytest.raises(ch.ChallengeError) as e:
            cb.reserve(engine, "a", 1, CAP, NOW, home=home, **kw)
        assert e.value.status == 422 and "next:" in e.value.message
    with pytest.raises(ch.ChallengeError):
        cb.reserve(engine, "a", -1, CAP, NOW, home=home)


def test_two_jobs_reserving_at_once_cannot_pass_the_cap_together(engine, home):
    n = 6
    barrier = threading.Barrier(n)
    results: list[str] = []
    lock = threading.Lock()

    def go(i: int) -> None:
        barrier.wait(timeout=30)
        try:
            cb.reserve(engine, f"j{i}", 10, CAP, NOW, home=home)
            out = "ok"
        except cb.BudgetRefused:
            out = "refused"
        with lock:
            results.append(out)

    threads = [threading.Thread(target=go, args=(i,), name=f"test-reserve-{i}") for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert not any(t.is_alive() for t in threads)
    assert sorted(results) == ["ok", "ok"] + ["refused"] * (n - 2)
    assert cb.spent(engine, NOW) == 20


def test_with_the_toggle_off_nothing_is_written(engine):
    features.set_feature(Home(home_dir()), ch.TOGGLE, "off", by="test")
    with pytest.raises(ch.ChallengerOff):
        cb.reserve(engine, "a", 1, CAP, NOW, home=Home(home_dir()))
    with Session(engine) as s:
        assert s.exec(select(ChallengeSpendRow)).all() == []
