"""The loop `mifal-lab` (#1386, docs/lab.md "Stop and restart"): one job at a time, tickets first, nothing left open."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest
from engine_stubs import Harness, wait_for
from lab_helpers import REPO, FakeRunner, approved, install
from sqlalchemy import event
from sqlmodel import Session, select
from test_usage_limit import Clock, LimitedAgent
from timing import StillClock

from mifal import features, lab, lab_budget
from mifal.db import LabSpendRow
from mifal.home import Home, home_dir
from mifal.lab_runner import JobSpec
from mifal.runtime import lab_loop
from mifal.runtime.runindex import save_record
from mifal.runtime.usage_limit import UsageLimit
from mifal.schemas import RepoSettings
from mifal.settings import save_repo_settings

NOON = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def still(monkeypatch) -> StillClock:
    """The loop sleeps (a tick, a watch) on a clock that stands still: no real second is spent."""
    clock = StillClock()
    monkeypatch.setattr(lab_loop, "asyncio", clock.asyncio())
    monkeypatch.setattr(lab_loop, "clock", clock.monotonic)  # the retry after an error counts on the same clock
    clock.go()
    return clock


@pytest.fixture(autouse=True)
def lab_on():
    features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")


@pytest.fixture
def runner(monkeypatch) -> FakeRunner:
    return install(monkeypatch)


def make(tmp_path, loops=("lab",), **kw) -> Harness:
    h = Harness(tmp_path, loops=loops, defaults={}, **kw)
    h.rt.lab_clock = lambda: NOON
    return h


def run(coro):
    asyncio.run(coro)


def rows(h) -> list[tuple[str, float]]:
    with Session(h.engine) as s:
        return [(r.status, r.amount) for r in s.exec(select(LabSpendRow).order_by(LabSpendRow.id)).all()]


def statuses(h, i) -> dict[str, str]:
    return {j.key: j.status for j in lab_budget.jobs_of(h.engine, i)}


def state(h, i) -> str:
    return lab.get_row(h.engine, i).state


async def until(pred, what: str):
    await wait_for(pred, describe=lambda: what)


def set_status(h: Harness, n: int, status: str, **kw) -> None:
    rec = h.record(n)
    rec.status = status
    for k, v in kw.items():
        setattr(rec, k, v)
    save_record(h.paths, rec)
    h.rt.index.upsert(rec)


# -- the whole way ----------------------------------------------------------------------------------------------


def test_every_job_runs_once_and_the_experiment_is_counted(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the experiment counts")
        row = lab.get_row(h.engine, i)
        assert (row.verdict, runner.calls, runner.finished_with) == ("clear", {"a": 1, "b": 1}, [i])
        assert statuses(h, i) == {"a": "done", "b": "done"}
        assert rows(h) == [("booked", 1.0), ("booked", 1.0)]
        assert lab.detail(h.engine, row)["budget"]["left_usd"] == 8.0
        await h.rt.stop()
        assert runner.calls == {"a": 1, "b": 1}  # a finished job never runs twice

    run(main())


def test_one_job_at_a_time(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10)
        release = runner.holding("a")
        await h.rt.start()
        await until(lambda: runner.begin_event("a").is_set(), "job a begins")
        assert statuses(h, i) == {"a": "running", "b": "open"} and rows(h) == [("reserved", 2.0)]
        assert "b" not in runner.calls
        release.set()
        await until(lambda: state(h, i) == "counted", "the experiment counts")
        await h.rt.stop()

    run(main())


# -- tickets first ------------------------------------------------------------------------------------------------


def test_when_a_ticket_becomes_ready_the_job_finishes_and_no_new_one_starts_until_it_is_done(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10)
        release = runner.holding("a")
        await h.rt.start()
        await until(lambda: runner.begin_event("a").is_set(), "job a begins")
        n = h.issue()
        await h.rt.sync_now()  # the ticket is queued and could start now (no scheduler runs here)
        assert h.record(n).status == "queued"
        release.set()
        await until(lambda: statuses(h, i).get("a") == "done", "job a finishes in spite of the ticket")
        await until(lambda: state(h, i) == "paused", "the experiment pauses")
        row = lab.get_row(h.engine, i)
        assert (row.pause_code, row.pause_reason) == ("ticket", f"ticket #{n} is queued and can start now")
        assert "b" not in runner.calls and statuses(h, i)["b"] == "open"
        set_status(h, n, "running")  # the reason changes: the row says so, the history does not grow
        await until(lambda: lab.get_row(h.engine, i).pause_reason == f"ticket #{n} is running", "the new reason")
        assert [e["kind"] for e in lab.events_of(h.engine, i)].count("state") == 3  # submitted, approved, paused
        set_status(h, n, "succeeded")  # the ticket is done: the Lab goes on by itself
        await until(lambda: state(h, i) == "counted", "the experiment goes on and counts")
        assert runner.calls == {"a": 1, "b": 1}
        await h.rt.stop()

    run(main())


def test_after_the_usage_limit_resets_the_real_run_starts_before_the_lab(tmp_path, runner):
    async def main():
        h = make(tmp_path, loops=("scheduler", "lab"))
        clock = Clock(datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc))
        h.rt.usage_limit = UsageLimit(clock)
        agent = LimitedAgent(h.agents, "Coder", clock=clock)
        h.ports.agents = agent  # type: ignore[assignment]
        await h.rt.start()
        n = h.issue()
        await h.rt.sync_now()
        await until(lambda: h.record(n).wait_reason == "usage_limit", "the run waits for the limit")
        seen: list[tuple[int, bool]] = []
        original = runner.run

        async def spy(job, ctx):
            latest = h.rt.index.latest_for_issue(n)
            seen.append((latest.seq, bool(latest.started_at)))
            return await original(job, ctx)

        runner.run = spy  # type: ignore[method-assign]
        i = approved(h.engine, budget_usd=10)
        await until(lambda: lab.get_row(h.engine, i).pause_code == "usage_limit", "the Lab waits for the limit")
        assert runner.calls == {}
        clock.at = datetime(2026, 12, 4, 19, 21, 1, tzinfo=ul_tz())  # the window is over
        await until(lambda: state(h, i) == "counted", "the Lab runs after the ticket")
        assert seen and all(seq == 2 and started for seq, started in seen)  # the resumed run had started before every job
        assert h.record(n).status != "waiting"
        await h.rt.stop()

    run(main())


# -- an experiment that does not wait for tickets (#1409) -------------------------------------------------------------


def test_a_job_runs_in_spite_of_a_running_ticket_when_the_experiment_does_not_wait(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        n = h.issue()
        await h.rt.start()
        await h.rt.sync_now()
        set_status(h, n, "running")
        i = approved(h.engine, budget_usd=10, no_wait=True)
        await until(lambda: state(h, i) == "counted", "the experiment counts with a ticket running")
        assert runner.calls == {"a": 1, "b": 1}
        await h.rt.stop()

    run(main())


def test_a_paused_experiment_goes_on_after_no_wait_without_a_restart(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        n = h.issue()
        await h.rt.start()
        await h.rt.sync_now()
        set_status(h, n, "running")
        i = approved(h.engine, budget_usd=10)
        await until(lambda: lab.get_row(h.engine, i).pause_code == "ticket", "paused for the ticket")
        before = lab.get_row(h.engine, i).plan_hash
        lab.set_no_wait(h.engine, REPO, i, True, "owner")
        await until(lambda: state(h, i) == "counted", "the experiment goes on")
        row = lab.get_row(h.engine, i)
        assert row.plan_hash == before
        assert [(e["kind"], e["who"], e["note"]) for e in lab.events_of(h.engine, i) if e["kind"] == "no_wait"] == [("no_wait", "owner", "on")]
        await h.rt.stop()

    run(main())


def test_after_no_wait_is_off_the_running_job_finishes_and_the_next_one_waits_for_the_ticket(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        n = h.issue()
        await h.rt.start()
        await h.rt.sync_now()
        set_status(h, n, "running")
        i = approved(h.engine, budget_usd=10, no_wait=True)
        release = runner.holding("a")
        await until(lambda: runner.begin_event("a").is_set(), "job a begins with the ticket running")
        lab.set_no_wait(h.engine, REPO, i, False, "owner")
        release.set()
        await until(lambda: statuses(h, i).get("a") == "done", "job a finishes")
        await until(lambda: state(h, i) == "paused", "the next job waits")
        row = lab.get_row(h.engine, i)
        assert (row.pause_code, row.pause_reason) == ("ticket", f"ticket #{n} is running")
        assert "b" not in runner.calls
        await h.rt.stop()

    run(main())


def test_with_no_wait_the_paused_ticket_starts_before_the_first_lab_job(tmp_path, runner):
    async def main():
        h = make(tmp_path, loops=("scheduler", "lab"))
        clock = Clock(datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc))
        h.rt.usage_limit = UsageLimit(clock)
        agent = LimitedAgent(h.agents, "Coder", clock=clock)
        h.ports.agents = agent  # type: ignore[assignment]
        await h.rt.start()
        n = h.issue()
        await h.rt.sync_now()
        await until(lambda: h.record(n).wait_reason == "usage_limit", "the run waits for the limit")
        seen: list[tuple[int, bool]] = []
        original = runner.run

        async def spy(job, ctx):
            latest = h.rt.index.latest_for_issue(n)
            seen.append((latest.seq, (latest.ticket, latest.seq) in h.rt._run_tasks or latest.status != "queued"))
            return await original(job, ctx)

        runner.run = spy  # type: ignore[method-assign]
        i = approved(h.engine, budget_usd=10, no_wait=True)
        await until(lambda: lab.get_row(h.engine, i).pause_code == "usage_limit", "the Lab waits for the limit")
        assert runner.calls == {}
        clock.at = datetime(2026, 12, 4, 19, 21, 1, tzinfo=ul_tz())  # the window is over
        await until(lambda: state(h, i) == "counted", "the Lab runs after the ticket")
        assert seen and all(seq == 2 and started for seq, started in seen)  # the resumed run had started before every job
        await h.rt.stop()

    run(main())


def test_with_no_wait_a_resumed_ticket_that_is_still_queued_holds_the_lab_until_it_runs(tmp_path, runner):
    async def main():
        h = make(tmp_path, loops=("scheduler", "lab"), runtime_settings={"max_concurrent": 2})
        clock = Clock(datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc))
        h.rt.usage_limit = UsageLimit(clock)
        # both runs are at their Coder before the limit begins: neither slips past it, neither waits queued
        agent = LimitedAgent(h.agents, "Coder", times=2, clock=clock, together=2)
        held = asyncio.Event()
        release = asyncio.Event()
        real = h.agents

        class Holding:
            """The first real agent call waits until the test lets it go; the others pass."""

            async def run(self, req, on_trace):
                if req.node_name == "Coder" and not held.is_set():
                    held.set()
                    await release.wait()
                return await real.run(req, on_trace)

        agent.inner = Holding()
        h.ports.agents = agent  # type: ignore[assignment]
        await h.rt.start()
        first, second = h.issue(), h.issue()
        await h.rt.sync_now()
        await until(
            lambda: all(h.record(n).wait_reason == "usage_limit" for n in (first, second)), "both runs wait for the limit"
        )
        save_repo_settings(h.project, RepoSettings(max_concurrent=1))  # one slot: the second resumed run must queue
        i = approved(h.engine, budget_usd=10, no_wait=True)
        await until(lambda: lab.get_row(h.engine, i).pause_code == "usage_limit", "the Lab waits for the limit")
        clock.at = datetime(2026, 12, 4, 19, 21, 1, tzinfo=ul_tz())  # the window is over
        await until(held.is_set, "the first resumed run is at work")
        await until(
            lambda: lab.get_row(h.engine, i).pause_reason.endswith("is being resumed after the usage limit"),
            "the Lab waits for the resumed run that is still queued",
        )
        assert runner.calls == {}
        release.set()
        await until(lambda: state(h, i) == "counted", "the Lab runs once the tickets have started")
        await h.rt.stop()

    run(main())


def ul_tz():
    from zoneinfo import ZoneInfo

    return ZoneInfo("Asia/Jerusalem")


# -- the money ------------------------------------------------------------------------------------------------------


def test_money_that_cannot_pay_pauses_with_the_amounts_and_never_ends_the_experiment(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        runner.cost = 2.0
        i = approved(h.engine, budget_usd=3)
        await h.rt.start()
        await until(lambda: lab.get_row(h.engine, i).pause_code == "budget", "the budget pauses it")
        row = lab.get_row(h.engine, i)
        assert row.state == "paused" and row.verdict is None
        assert "$2.00 of $3.00 is used" in row.pause_reason and "$1.00 left" in row.pause_reason and "up to $2.00" in row.pause_reason
        assert "new version" in row.pause_reason
        assert statuses(h, i) == {"a": "done", "b": "open"} and runner.calls == {"a": 1}
        lab.stop(h.engine, REPO, i, "out of money", "owner")
        await h.rt.stop()
        assert state(h, i) == "stopped" and lab.get_row(h.engine, i).pause_reason == ""

    run(main())


def test_the_money_is_held_while_a_job_runs_and_what_it_does_not_use_is_free_again(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10)
        release = runner.holding("a")
        await h.rt.start()
        await until(lambda: runner.begin_event("a").is_set(), "job a begins")
        assert lab.detail(h.engine, lab.get_row(h.engine, i))["budget"]["held_usd"] == 2.0
        release.set()
        await until(lambda: statuses(h, i).get("a") == "done", "job a done")
        b = lab.detail(h.engine, lab.get_row(h.engine, i))["budget"]
        assert b["spent_usd"] + b["held_usd"] <= 2.0 + 1.0  # a booked 1.0, the rest of its 2.0 was given back
        await h.rt.stop()

    run(main())


# -- a job that fails, a limit that hits --------------------------------------------------------------------------


def test_a_failed_job_is_kept_with_its_error_is_not_retried_and_costs_the_whole_maximum(tmp_path, runner, caplog):
    async def main():
        h = make(tmp_path)
        runner.fail.add("a")
        i = approved(h.engine, budget_usd=10)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the experiment goes on")
        (a, b) = lab_budget.jobs_of(h.engine, i)
        assert (a.status, a.error, a.attempts, b.status) == ("failed", "job a broke", 1, "done")
        assert rows(h) == [("booked", 2.0), ("booked", 1.0)] and runner.calls == {"a": 1, "b": 1}
        await h.rt.stop()

    run(main())
    assert any("job a" in r.getMessage() and r.levelname == "ERROR" for r in caplog.records)


def test_a_result_that_cannot_be_stored_fails_the_job_and_leaves_no_reservation(tmp_path, runner, caplog):
    async def main():
        h = make(tmp_path)
        runner.unbookable.add("a")
        i = approved(h.engine, budget_usd=10)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the experiment goes on")
        (a, b) = lab_budget.jobs_of(h.engine, i)
        assert (a.status, a.attempts, b.status) == ("failed", 1, "done")
        assert "could not be booked" in a.error
        assert rows(h) == [("booked", 2.0), ("booked", 1.0)]  # the whole maximum, and nothing is `reserved`
        assert runner.calls == {"a": 1, "b": 1}  # not run again
        await h.rt.stop()

    run(main())
    assert any("could not be booked" in r.getMessage() for r in caplog.records)


def test_a_watch_that_fails_cuts_the_job_off_and_gives_its_reservation_back(tmp_path, runner, monkeypatch, caplog):
    async def main():
        h = make(tmp_path)
        release = runner.holding("a")
        real, calls = lab_loop._stop_reason, []

        def flaky(rt, row_id):
            calls.append(row_id)
            if len(calls) == 1:
                raise RuntimeError("the database could not be read")
            return real(rt, row_id)

        monkeypatch.setattr(lab_loop, "_stop_reason", flaky)
        i = approved(h.engine, budget_usd=10)
        await h.rt.start()
        await until(lambda: runner.cancelled == ["a"], "the job is cancelled")
        await until(lambda: ("released", 2.0) in rows(h), "the reservation is given back")
        assert "reserved" not in [status for status, _ in rows(h)]
        release.set()  # the job runs again from its start
        await until(lambda: state(h, i) == "counted", "the experiment goes on")
        assert statuses(h, i) == {"a": "done", "b": "done"}
        await h.rt.stop()

    run(main())
    assert any("watching job a" in r.getMessage() for r in caplog.records)


def test_a_job_the_usage_limit_cuts_off_starts_the_limit_and_runs_again_after_it(tmp_path, runner):
    async def main():
        h = make(tmp_path, loops=("scheduler", "lab"))
        clock = Clock(NOON)
        h.rt.usage_limit = UsageLimit(clock)
        runner.limited.add("a")
        i = approved(h.engine, budget_usd=10)
        await h.rt.start()
        await until(lambda: h.rt.usage_limit.until is not None, "the limit is in effect")
        await until(lambda: lab.get_row(h.engine, i).pause_code == "usage_limit", "the Lab waits")
        assert statuses(h, i)["a"] == "open" and rows(h) == [("released", 2.0)]
        runner.limited.clear()
        clock.at = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)
        await until(lambda: state(h, i) == "counted", "after the limit the job runs again")
        assert runner.calls["a"] == 2 and statuses(h, i) == {"a": "done", "b": "done"}
        await h.rt.stop()

    run(main())


# -- stop and restart -----------------------------------------------------------------------------------------------


def test_a_stop_ends_the_running_job_and_leaves_no_reservation(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10)
        runner.holding("a")
        runner.report_then_wait.add("a")
        await h.rt.start()
        await until(lambda: runner.begin_event("a").is_set(), "job a begins")
        lab.stop(h.engine, REPO, i, "no more", "owner")
        await until(lambda: runner.cancelled == ["a"], "the job is cancelled")
        await until(lambda: not any(s == "reserved" for s, _ in rows(h)), "the reservation is released")
        assert statuses(h, i) == {"a": "open", "b": "open"}
        assert rows(h) == [("released", 2.0), ("booked", 0.5)]  # the cost it reported stays
        assert state(h, i) == "stopped"
        await h.rt.stop()
        assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]

    run(main())


def test_a_job_that_returns_after_the_cancel_is_never_booked_as_done(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        runner.returns_after_cancel = True
        i = approved(h.engine, budget_usd=10)
        runner.holding("a")
        await h.rt.start()
        await until(lambda: runner.begin_event("a").is_set(), "job a begins")
        lab.stop(h.engine, REPO, i, "no", "owner")
        await until(lambda: statuses(h, i).get("a") == "open", "the job is open again")
        assert rows(h) == [("released", 2.0)]
        await h.rt.stop()

    run(main())


def test_a_shutdown_in_the_middle_of_a_job_releases_it_and_the_next_start_runs_the_same_job(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10)
        runner.holding("a")
        await h.rt.start()
        await until(lambda: runner.begin_event("a").is_set(), "job a begins")
        await h.rt.stop()
        assert statuses(h, i) == {"a": "open", "b": "open"} and rows(h) == [("released", 2.0)]
        assert state(h, i) == "running" and runner.cancelled == ["a"]
        assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        runner.hold.clear()  # the next start: the same job runs again from its start
        h.rt = h.make_runtime()
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the experiment goes on")
        assert runner.calls == {"a": 2, "b": 1}
        a = lab_budget.jobs_of(h.engine, i)[0]
        assert (a.status, a.attempts) == ("done", 2)
        await h.rt.stop()

    run(main())


def test_a_job_a_killed_process_left_is_given_back_at_the_start(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10)
        lab_budget.add_jobs(h.engine, i, [JobSpec("a", "job a", 2.0), JobSpec("b", "job b", 2.0)], NOON)
        (a, _) = lab_budget.jobs_of(h.engine, i)
        assert lab_budget.begin_job(h.engine, a.id, "subscription", NOON)  # the process dies here
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the experiment goes on")
        assert rows(h)[0] == ("released", 2.0) and runner.calls == {"a": 1, "b": 1}
        await h.rt.stop()

    run(main())


def test_turning_the_toggle_off_cuts_the_job_the_same_way_and_it_runs_again_when_it_is_on(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10)
        runner.holding("a")
        await h.rt.start()
        await until(lambda: runner.begin_event("a").is_set(), "job a begins")
        features.set_feature(Home(home_dir()), lab.TOGGLE, "off", by="test")
        await until(lambda: runner.cancelled == ["a"], "the job is cut off")
        await until(lambda: statuses(h, i).get("a") == "open", "the job is open, not done")
        assert rows(h) == [("released", 2.0)] and state(h, i) == "running"
        runner.hold.clear()
        features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")
        await until(lambda: state(h, i) == "counted", "it runs again")
        assert runner.calls["a"] == 2
        await h.rt.stop()

    run(main())


def test_a_job_that_does_not_end_after_the_cancel_is_logged_and_no_other_job_starts(tmp_path, runner, monkeypatch, caplog):
    monkeypatch.setattr(lab_loop, "CANCEL_S", 0.05)

    class Stubborn(FakeRunner):
        async def run(self, job, ctx):
            self.calls[job.key] = self.calls.get(job.key, 0) + 1
            self.begin_event(job.key).set()
            while not self.holding(job.key).is_set():
                try:
                    await self.holding(job.key).wait()
                except asyncio.CancelledError:
                    self.cancelled.append(job.key)  # it swallows the cancel
            return await super().run(job, ctx)

    async def main():
        stubborn = install(monkeypatch, Stubborn())
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10)
        await h.rt.start()
        await until(lambda: stubborn.begin_event("a").is_set(), "job a begins")
        lab.stop(h.engine, REPO, i, "no", "owner")
        await until(lambda: h.rt.lab_stuck, "the job is named as stuck")
        assert statuses(h, i)["a"] == "open" and rows(h) == [("released", 2.0)]
        other = approved(h.engine, budget_usd=10)  # a second experiment cannot start while the stuck job lives
        await until(lambda: lab.get_row(h.engine, other).pause_code == "experiment", "it waits")
        assert "b" not in stubborn.calls
        stubborn.holding("a").set()  # it ends at last
        await until(lambda: not h.rt.lab_stuck, "the stuck job ends")
        await h.rt.stop()

    run(main())
    assert any("did not end" in r.getMessage() for r in caplog.records)


# -- the runner and the loop's own rules ----------------------------------------------------------------------------


def test_an_experiment_with_no_runner_is_paused_and_says_so(tmp_path, runner, monkeypatch):
    async def main():
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10)
        monkeypatch.delitem(lab.RUNNERS, ("trial", "planner"))
        await h.rt.start()
        await until(lambda: lab.get_row(h.engine, i).pause_code == "no_runner", "it pauses")
        assert "no runner exists for a trial on the planner step" in lab.get_row(h.engine, i).pause_reason
        await h.rt.stop()

    run(main())


def test_with_no_running_experiment_a_step_is_one_cheap_read_and_with_the_toggle_off_none(tmp_path, runner):
    async def main():
        h = make(tmp_path, loops=())
        await h.rt.start()
        seen: list[str] = []
        event.listen(h.engine, "before_cursor_execute", lambda conn, cur, stmt, *a: seen.append(stmt))
        assert await lab_loop.step(h.rt) is False
        assert len(seen) == 1 and "lab_experiments" in seen[0]
        features.set_feature(Home(home_dir()), lab.TOGGLE, "off", by="test")
        seen.clear()
        assert await lab_loop.step(h.rt) is False and seen == []
        await h.rt.stop()

    run(main())


def test_a_headless_runtime_never_runs_the_lab(tmp_path, runner):
    async def main():
        h = make(tmp_path, loops=())
        approved(h.engine, budget_usd=10)
        h.rt = h.make_runtime(mode="headless")
        await h.rt.start()
        assert await lab_loop.step(h.rt) is False and runner.calls == {}
        await h.rt.stop()

    run(main())


def test_a_step_that_fails_is_logged_and_the_loop_goes_on(tmp_path, runner, monkeypatch, caplog):
    async def main():
        h = make(tmp_path)

        class Broken(FakeRunner):
            tries = 0

            async def plan(self, engine, row, jobs):
                Broken.tries += 1
                if Broken.tries == 1:
                    raise RuntimeError("plan broke")
                return await super().plan(engine, row, jobs)

        install(monkeypatch, Broken())
        i = approved(h.engine, budget_usd=10)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the loop goes on after the failure")
        await h.rt.stop()

    run(main())
    assert any("lab step failed" in r.getMessage() for r in caplog.records)


# -- one broken experiment does not stop the others (#1572) -----------------------------------------------------------


class Broken(FakeRunner):
    """Fails in `plan` or in `finish` for the experiments named in `plan_fails` / `finish_fails` while `broken` is true."""

    def __init__(self, **kw) -> None:
        super().__init__(**kw)
        self.broken = True
        self.plan_fails: set[int] = set()
        self.finish_fails: set[int] = set()
        self.plan_calls: list[int] = []
        self.states_seen: list[str] = []

    async def plan(self, engine, row, jobs):
        self.plan_calls.append(row.id)
        self.states_seen.append(lab.get_row(engine, row.id).state)
        if self.broken and row.id in self.plan_fails:
            raise RuntimeError("plan broke")
        return await super().plan(engine, row, jobs)

    async def finish(self, engine, row, jobs):
        if self.broken and row.id in self.finish_fails:
            raise RuntimeError("finish broke")
        return await super().finish(engine, row, jobs)


async def steps(h, still, n: int) -> None:
    """`n` steps of the loop, each after more than `RETRY_S` of the loop's clock."""
    for _ in range(n):
        still.now += lab_loop.RETRY_S + 1
        await lab_loop.step(h.rt)


def test_an_experiment_that_always_fails_is_paused_with_its_error_and_the_next_one_runs(tmp_path, monkeypatch, still):
    async def main():
        broken = install(monkeypatch, Broken())
        h = make(tmp_path, loops=())
        first, second = approved(h.engine, budget_usd=10), approved(h.engine, budget_usd=10)
        broken.plan_fails = {first}
        await h.rt.start()
        await steps(h, still, 2)
        assert state(h, first) == "running" and lab.get_row(h.engine, first).pause_code == ""  # two in a row: not yet
        await steps(h, still, 1)
        row = lab.get_row(h.engine, first)
        assert (row.state, row.pause_code) == ("paused", "error")
        assert "3 tries in a row failed" in row.pause_reason and "plan broke" in row.pause_reason
        await steps(h, still, 4)
        assert state(h, second) == "counted" and statuses(h, second) == {"a": "done", "b": "done"}
        assert lab.get_row(h.engine, first).pause_code == "error"
        await h.rt.stop()

    run(main())


def test_an_experiment_whose_finish_always_fails_is_paused_and_the_next_one_runs(tmp_path, monkeypatch, still):
    async def main():
        broken = install(monkeypatch, Broken())
        h = make(tmp_path, loops=())
        first, second = approved(h.engine, budget_usd=10), approved(h.engine, budget_usd=10)
        broken.finish_fails = {first}
        await h.rt.start()
        await steps(h, still, 14)
        row = lab.get_row(h.engine, first)
        assert (row.state, row.pause_code) == ("paused", "error") and "finish broke" in row.pause_reason
        assert statuses(h, first) == {"a": "done", "b": "done"}  # the work was done: only the ending failed
        assert state(h, second) == "counted"
        await h.rt.stop()

    run(main())


def test_an_error_is_not_tried_again_before_the_retry_time(tmp_path, monkeypatch, still):
    async def main():
        broken = install(monkeypatch, Broken())
        h = make(tmp_path, loops=())
        first = approved(h.engine, budget_usd=10)
        broken.plan_fails = {first}
        await h.rt.start()
        await lab_loop.step(h.rt)
        await lab_loop.step(h.rt)
        still.now += lab_loop.RETRY_S - 1
        await lab_loop.step(h.rt)
        assert broken.plan_calls == [first]
        still.now += 2
        await lab_loop.step(h.rt)
        assert broken.plan_calls == [first, first]
        await h.rt.stop()

    run(main())


def test_two_failures_and_then_success_never_pause(tmp_path, monkeypatch, still):
    async def main():
        broken = install(monkeypatch, Broken())
        h = make(tmp_path, loops=())
        first = approved(h.engine, budget_usd=10)
        broken.plan_fails = {first}
        await h.rt.start()
        await steps(h, still, 2)
        broken.broken = False  # a git or disk error that went away by itself
        await steps(h, still, 4)
        row = lab.get_row(h.engine, first)
        assert (row.state, row.pause_code) == ("counted", "")
        assert set(broken.states_seen) == {"running"}  # it was never paused on the way
        assert h.rt.lab_errors == {}
        await h.rt.stop()

    run(main())


def test_a_paused_experiment_is_tried_every_five_minutes_and_goes_on_when_the_error_is_gone(tmp_path, monkeypatch, still):
    async def main():
        broken = install(monkeypatch, Broken())
        h = make(tmp_path, loops=())
        first = approved(h.engine, budget_usd=10)
        broken.plan_fails = {first}
        await h.rt.start()
        await steps(h, still, 3)
        assert lab.get_row(h.engine, first).pause_code == "error"
        tried = len(broken.plan_calls)
        still.now += lab_loop.PAUSED_RETRY_S - 1  # too early: nothing is tried
        await lab_loop.step(h.rt)
        assert len(broken.plan_calls) == tried
        broken.broken = False
        still.now += 2
        await steps(h, still, 4)
        row = lab.get_row(h.engine, first)
        assert (row.state, row.pause_code, row.pause_reason) == ("counted", "", "")
        await h.rt.stop()

    run(main())


# -- the runner may resize a job that was given back, or drop it (#1464) ------------------------------------------------------


class Resizing(FakeRunner):
    def __init__(self, answers: list[tuple[float | None, object]]) -> None:
        super().__init__(keys=("a",), max_usd=2.0)
        self.answers, self.asked = answers, []

    def resize(self, rt, row, job):
        self.asked.append((job.key, job.max_usd))
        return self.answers.pop(0)


def test_a_runner_that_resizes_gives_the_job_the_money_that_is_left(tmp_path, monkeypatch):
    async def main():
        runner = install(monkeypatch, Resizing([(1.25, None)]))
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the experiment counts")
        await h.rt.stop()
        assert runner.asked[0] == ("a", 2.0) and [j.max_usd for j in lab_budget.jobs_of(h.engine, i)] == [1.25]
        assert rows(h) == [("booked", 1.0)]

    run(main())


def test_a_runner_that_drops_the_job_ends_the_experiment_with_its_result_and_no_money_is_held(tmp_path, monkeypatch):
    async def main():
        runner = install(monkeypatch, Resizing([(None, {"dropped": True})]))
        runner.verdict = "clear"
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10)
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the experiment counts")
        await h.rt.stop()
        job = lab_budget.jobs_of(h.engine, i)[0]
        assert (job.status, job.cost_usd, job.result_json) == ("done", 0.0, '{"dropped": true}')
        assert runner.calls == {} and rows(h) == [] and runner.finished_with == [i]  # the job never ran, and nothing was held

    run(main())
