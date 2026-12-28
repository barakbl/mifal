"""The Lab's money ledger and its jobs (#1386, docs/lab.md "Budget")."""

from __future__ import annotations

import threading
from datetime import datetime, timezone

import pytest
from lab_helpers import REPO, approved, install
from sqlalchemy import text

from mifal import lab, lab_budget
from mifal.db import LabExperimentRow, LabJobRow, LabSpendRow, create_tables, ensure_columns, make_engine
from mifal.lab_runner import JobSpec
from sqlmodel import Session, select

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def engine(tmp_path):
    e = make_engine(tmp_path / "repo.db")
    create_tables(e)
    yield e
    e.dispose()


@pytest.fixture
def exp(engine, monkeypatch):
    install(monkeypatch)
    return approved(engine, budget_usd=5)


def plan(engine, i, n=3, max_usd=2.0):
    lab_budget.add_jobs(engine, i, [JobSpec(f"k{j}", f"job {j}", max_usd) for j in range(n)], NOW)
    return [j.id for j in lab_budget.jobs_of(engine, i)]


def spend(engine) -> list[tuple[str, float]]:
    with Session(engine) as s:
        return [(r.status, r.amount) for r in s.exec(select(LabSpendRow).order_by(LabSpendRow.id)).all()]


def job(engine, jid) -> LabJobRow:
    j = lab_budget.get_job(engine, jid)
    assert j is not None
    return j


def test_two_jobs_that_reserve_at_the_same_moment_cannot_pass_the_budget(engine, exp):
    ids = plan(engine, exp, n=6, max_usd=2.0)  # a budget of 5 pays for two jobs of 2
    gate = threading.Barrier(len(ids))
    won: list[bool] = []

    def go(jid):
        gate.wait(timeout=10)
        won.append(lab_budget.begin_job(engine, jid, "api", NOW))

    threads = [threading.Thread(target=go, args=(j,), name=f"test-reserve-{j}") for j in ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not any(t.is_alive() for t in threads)
    assert sum(won) == 2
    held = [a for st, a in spend(engine) if st == "reserved"]
    assert held == [2.0, 2.0]
    assert sum(1 for j in lab_budget.jobs_of(engine, exp) if j.status == "running") == 2


def test_a_job_that_does_not_fit_changes_nothing(engine, exp):
    (jid,) = plan(engine, exp, n=1, max_usd=6.0)
    assert not lab_budget.begin_job(engine, jid, "api", NOW)
    assert spend(engine) == [] and job(engine, jid).status == "open" and job(engine, jid).attempts == 0


def test_a_free_job_always_fits(engine, exp):
    (jid,) = plan(engine, exp, n=1, max_usd=0.0)
    assert lab_budget.begin_job(engine, jid, "api", NOW)


def test_book_release_and_the_rest_of_the_budget(engine, exp):
    a, b, c = plan(engine, exp)
    assert lab_budget.begin_job(engine, a, "subscription", NOW)
    assert lab_budget.left(engine, lab.get_row(engine, exp)) == 3.0
    assert lab_budget.finish_job(engine, a, {"x": 1}, 0.5, "subscription", NOW)  # the rest of the 2 is free again
    assert spend(engine) == [("booked", 0.5)]
    done = job(engine, a)
    assert (done.status, done.cost_usd, done.billing, done.attempts) == ("done", 0.5, "subscription", 1)
    assert lab_budget.left(engine, lab.get_row(engine, exp)) == 4.5
    assert lab_budget.begin_job(engine, b, "api", NOW) and lab_budget.give_back(engine, b, NOW)
    assert spend(engine) == [("booked", 0.5), ("released", 2.0)]
    assert job(engine, b).status == "open"
    assert lab_budget.left(engine, lab.get_row(engine, exp)) == 4.5


def test_a_cost_above_the_maximum_is_booked_in_full(engine, exp):
    (jid, *_) = plan(engine, exp)
    lab_budget.begin_job(engine, jid, "api", NOW)
    lab_budget.finish_job(engine, jid, None, 3.5, "api", NOW)
    assert spend(engine) == [("booked", 3.5)]
    assert lab_budget.left(engine, lab.get_row(engine, exp)) == 1.5


def test_a_failed_job_books_the_whole_maximum_when_its_cost_is_unknown(engine, exp):
    a, b, _ = plan(engine, exp)
    lab_budget.begin_job(engine, a, "api", NOW)
    assert lab_budget.fail_job(engine, a, "boom", None, None, NOW)
    lab_budget.begin_job(engine, b, "api", NOW)
    assert lab_budget.fail_job(engine, b, "boom", 0.25, "api", NOW)
    assert spend(engine) == [("booked", 2.0), ("booked", 0.25)]
    assert (job(engine, a).status, job(engine, a).error) == ("failed", "boom")


def test_a_cut_off_job_keeps_the_cost_it_reported_as_its_own_line(engine, exp):
    (jid, *_) = plan(engine, exp)
    lab_budget.begin_job(engine, jid, "api", NOW)
    assert lab_budget.give_back(engine, jid, NOW, spent=0.75, billing="subscription")
    assert spend(engine) == [("released", 2.0), ("booked", 0.75)]
    assert lab_budget.money(engine, exp) == (0.75, 0.0, {"api": 0.0, "subscription": 0.75})
    assert job(engine, jid).status == "open"


def test_a_job_that_is_done_cannot_begin_again_nor_finish_twice(engine, exp):
    (jid, *_) = plan(engine, exp)
    lab_budget.begin_job(engine, jid, "api", NOW)
    lab_budget.finish_job(engine, jid, {}, 1.0, "api", NOW)
    assert not lab_budget.begin_job(engine, jid, "api", NOW)
    assert not lab_budget.finish_job(engine, jid, {}, 1.0, "api", NOW)
    assert not lab_budget.give_back(engine, jid, NOW)
    assert spend(engine) == [("booked", 1.0)] and job(engine, jid).status == "done"


def test_a_running_job_cannot_reserve_twice(engine, exp):
    (jid, *_) = plan(engine, exp)
    assert lab_budget.begin_job(engine, jid, "api", NOW)
    assert not lab_budget.begin_job(engine, jid, "api", NOW)
    assert spend(engine) == [("reserved", 2.0)]


@pytest.mark.parametrize("state", ["paused", "stopped"])
def test_an_experiment_that_is_not_running_cannot_reserve(engine, exp, state):
    (jid, *_) = plan(engine, exp)
    if state == "paused":
        lab.pause(engine, exp, "ticket", "ticket #1 is running")
    else:
        lab.stop(engine, REPO, exp, "no", "owner")
    assert not lab_budget.begin_job(engine, jid, "api", NOW)
    assert spend(engine) == []


def test_recover_gives_back_what_a_killed_process_left_and_never_touches_a_done_job(engine, exp):
    a, b, _ = plan(engine, exp)
    lab_budget.begin_job(engine, a, "api", NOW)
    lab_budget.finish_job(engine, a, {}, 1.0, "api", NOW)
    lab_budget.begin_job(engine, b, "api", NOW)  # the process dies here
    assert lab_budget.recover(engine, NOW) == [b]
    assert job(engine, a).status == "done" and job(engine, b).status == "open"
    assert spend(engine) == [("booked", 1.0), ("released", 2.0)]
    assert lab_budget.recover(engine, NOW) == []  # nothing is left to give back


def test_a_key_is_planned_once(engine, exp):
    plan(engine, exp, n=2)
    assert lab_budget.add_jobs(engine, exp, [JobSpec("k0", "again", 9.0), JobSpec("new", "n", 1.0)], NOW) == 1
    assert [j.key for j in lab_budget.jobs_of(engine, exp)] == ["k0", "k1", "new"]
    assert lab_budget.jobs_of(engine, exp)[0].title == "job 0"


def test_the_summary_is_the_contract(engine, exp):
    a, b, _ = plan(engine, exp)
    lab_budget.begin_job(engine, a, "subscription", NOW)
    lab_budget.finish_job(engine, a, {}, 1.2, "subscription", NOW)
    lab_budget.begin_job(engine, b, "api", NOW)
    s = lab.detail(engine, lab.get_row(engine, exp))
    assert s["budget"] == {"limit_usd": 5.0, "spent_usd": 1.2, "held_usd": 2.0, "left_usd": 1.8,
                           "by_billing": {"api": 0.0, "subscription": 1.2}}
    assert {k: s["jobs"][k] for k in ("open", "running", "done", "failed")} == {"open": 1, "running": 1, "done": 1, "failed": 0}
    assert s["jobs"]["items"][0] == {"key": "k0", "title": "job 0", "status": "done", "max_usd": 2.0, "cost_usd": 1.2,
                                     "billing": "subscription", "error": "", "attempts": 1}
    assert s["jobs"]["items"][2]["cost_usd"] is None and s["jobs"]["items"][2]["billing"] is None


def test_a_draft_without_a_budget_has_none(engine):
    i = lab.create(engine, REPO, {"question": "Does it?"}, "owner").id
    s = lab.detail(engine, lab.get_row(engine, i))
    assert s["budget"] is None and s["jobs"]["items"] == []


# -- the words of a budget that cannot pay ----------------------------------------------------------------------


def reason(engine, i, max_usd=2.0):
    row = lab.get_row(engine, i)
    return lab.budget_reason(row, lab_budget.summary(engine, row), max_usd)


def test_a_budget_below_100_says_stop_or_a_new_version_that_costs_again(engine, exp):
    (jid, *_) = plan(engine, exp)
    lab_budget.begin_job(engine, jid, "api", NOW)
    lab_budget.finish_job(engine, jid, {}, 4.0, "api", NOW)
    text_ = reason(engine, exp)
    assert "$4.00 of $5.00 is used" in text_ and "$1.00 left" in text_ and "up to $2.00" in text_
    assert "new version with a larger budget" in text_ and f"mifal lab edit {exp} --new-version" in text_
    assert "starts from the beginning, so its jobs run and cost again" in text_
    assert "only be stopped" not in text_


def test_a_budget_at_100_can_only_be_stopped(engine, monkeypatch):
    install(monkeypatch)
    i = approved(engine, budget_usd=100)
    text_ = reason(engine, i, 120.0)
    assert "maximum of $100" in text_ and "can only be stopped" in text_
    assert "new version" not in text_ and "larger budget" not in text_


def test_a_replication_below_100_is_told_to_start_a_new_replication(engine, monkeypatch):
    install(monkeypatch)
    orig = approved(engine, budget_usd=5)
    lab.finish(engine, orig, "clear", {})
    rep = lab.create(engine, REPO, {"replicates": orig, "budget_usd": 5}, "owner").id
    lab.submit(engine, REPO, rep, "owner")
    lab.approve(engine, REPO, rep, "owner")
    text_ = reason(engine, rep)
    assert f"mifal lab new --replicates {orig}" in text_ and "new replication" in text_
    assert "new version" not in text_


def test_running_out_of_money_never_ends_the_experiment(engine, exp):
    # the reason is only words: the loop pauses with it and never calls `finish` or `stop`
    reason(engine, exp)
    assert lab.get_row(engine, exp).state == "running" and lab.get_row(engine, exp).verdict is None


# -- the schema -------------------------------------------------------------------------------------------------

NEW_COLUMNS = ("pause_code", "pause_reason")


def test_an_old_database_gets_the_tables_and_columns_and_the_downgrade_loses_only_them(tmp_path, monkeypatch):
    """upgrade (create_tables), downgrade (drop what #1386 added), upgrade again: the experiment survives."""
    install(monkeypatch)
    e = make_engine(tmp_path / "old.db")
    create_tables(e)
    i = approved(e, budget_usd=5)

    def columns() -> set[str]:
        with e.begin() as c:
            return {r[1] for r in c.exec_driver_sql('PRAGMA table_info("lab_experiments")')}

    def tables() -> set[str]:
        with e.begin() as c:
            return {r[0] for r in c.execute(text("SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE 'lab_%'"))}

    def downgrade() -> None:
        with e.begin() as c:
            for t in ("lab_spend", "lab_jobs"):
                c.exec_driver_sql(f'DROP TABLE "{t}"')
            for col in NEW_COLUMNS:
                c.exec_driver_sql(f'ALTER TABLE "lab_experiments" DROP COLUMN "{col}"')

    downgrade()
    assert not set(NEW_COLUMNS) & columns() and not {"lab_spend", "lab_jobs"} & tables()
    create_tables(e)  # the upgrade of an old file
    assert set(NEW_COLUMNS) <= columns() and {"lab_spend", "lab_jobs"} <= tables()
    row = lab.get_row(e, i)
    assert (row.state, row.budget_usd, row.pause_code, row.pause_reason) == ("running", 5.0, "", "")
    downgrade()
    assert ensure_columns(e, [LabExperimentRow.__table__]) == [f"lab_experiments.{c}" for c in NEW_COLUMNS]
    e.dispose()


def test_an_old_database_gets_the_no_wait_column_switched_off(tmp_path, monkeypatch):
    """#1409: the column is added with a default of 0, and an experiment that was running does not start to skip tickets."""
    install(monkeypatch)
    e = make_engine(tmp_path / "old.db")
    create_tables(e)
    i = approved(e, budget_usd=5)
    with e.begin() as c:
        c.exec_driver_sql('ALTER TABLE "lab_experiments" DROP COLUMN "no_wait"')
    assert ensure_columns(e, [LabExperimentRow.__table__]) == ["lab_experiments.no_wait"]
    row = lab.get_row(e, i)
    assert row.no_wait is False and row.state == "running"
    e.dispose()


# -- a job that was given back asks for what is left (#1464) ----------------------------------------------------------------


def test_an_open_job_can_be_resized_dropped_or_given_extra_money_booked(engine, exp):
    (jid,) = plan(engine, exp, 1, max_usd=4.0)
    assert lab_budget.resize_job(engine, jid, 2.5) and job(engine, jid).max_usd == 2.5
    lab_budget.book_extra(engine, exp, jid, 0.7, "api", NOW)
    lab_budget.book_extra(engine, exp, jid, 0.0, "api", NOW)  # nothing to book
    assert spend(engine) == [("booked", 0.7)] and lab_budget.left(engine, lab.get_row(engine, exp)) == pytest.approx(5.0 - 0.7)
    with pytest.raises(ValueError):
        lab_budget.book_extra(engine, exp, jid, 1.0, "gold", NOW)
    assert lab_budget.begin_job(engine, jid, "api", NOW)
    assert not lab_budget.resize_job(engine, jid, 1.0) and job(engine, jid).max_usd == 2.5  # a running job holds its maximum
    assert not lab_budget.drop_job(engine, jid, {"x": 1}, NOW)
    lab_budget.give_back(engine, jid, NOW)
    assert lab_budget.drop_job(engine, jid, {"x": 1}, NOW)
    done = job(engine, jid)
    assert (done.status, done.cost_usd, done.result_json) == ("done", 0.0, '{"x": 1}') and lab_budget.next_open(engine, exp) is None
