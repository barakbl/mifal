"""The Lab's gate (#1386, docs/lab.md "The gate"): one test for each reason it says no, and for what does not count."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from engine_stubs import Harness
from lab_helpers import REPO, FakeRunner, approved, install

from mifal import features, lab, lab_budget
from mifal.lab_runner import JobSpec
from mifal.home import Home, home_dir, load_global_settings, save_global_settings
from mifal.runtime import lab_loop
from mifal.schemas import LabSettings
from mifal.runtime.engine import RUNTIME_PAUSED
from mifal.runtime.first_sync import FirstSyncGate
from mifal.runtime.runindex import save_record
from mifal.runtime.usage_limit import UsageLimit
from mifal.settings import set_setting

NOON = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def lab_on():
    features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")


@pytest.fixture
def runner(monkeypatch) -> FakeRunner:
    return install(monkeypatch)


def make(tmp_path, name="a") -> Harness:
    h = Harness(tmp_path / name, loops=(), defaults={})
    h.rt.lab_clock = lambda: NOON
    return h


def gate(h: Harness, i: int, max_usd: float = 2.0) -> lab_loop.Gate:
    return lab_loop.may_start(h.rt, lab.get_row(h.engine, i), max_usd)


def set_status(h: Harness, n: int, status: str, **kw) -> None:
    rec = h.record(n)
    rec.status = status
    for k, v in kw.items():
        setattr(rec, k, v)
    save_record(h.paths, rec)
    h.rt.index.upsert(rec)


def hours(spec: str) -> None:
    home = Home(home_dir())
    save_global_settings(home, load_global_settings(home).model_copy(update={"lab": LabSettings(hours=spec)}))


def run(coro):
    return asyncio.run(coro)


def test_a_free_lab_says_yes(tmp_path, runner):
    h = make(tmp_path)
    i = approved(h.engine, budget_usd=10)
    assert gate(h, i) == lab_loop.YES


# -- a ticket -------------------------------------------------------------------------------------------------------


def test_a_ticket_that_is_running_says_no_in_plain_words(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10)
        n = h.issue()
        await h.rt.start()
        await h.rt.sync_now()
        set_status(h, n, "running", started_at="2026-12-24T11:00:00+00:00")
        g = gate(h, i)
        assert (g.ok, g.code, g.reason) == (False, "ticket", f"ticket #{n} is running")
        await h.rt.stop()

    run(main())


def test_a_ticket_that_is_queued_and_could_start_now_says_no(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10)
        n = h.issue()
        await h.rt.start()
        await h.rt.sync_now()
        g = gate(h, i)
        assert (g.ok, g.code, g.reason) == (False, "ticket", f"ticket #{n} is queued and can start now")
        await h.rt.stop()

    run(main())


def test_a_queued_ticket_that_waits_for_a_blocker_does_not_stop_the_lab(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10)
        blocker = h.issue("blocker", labels=())
        blocked = h.issue("blocked")
        h.gh.set_blockers(blocked, [blocker])
        await h.rt.start()
        await h.rt.sync_now()
        assert h.record(blocked).status == "queued"
        assert h.rt.claude_need() is None and gate(h, i).ok
        h.gh.close_issue(blocker)  # the blocker is done: the ticket could start now, so it stops the Lab
        await h.rt.sync_now()
        assert gate(h, i).code == "ticket"
        await h.rt.stop()

    run(main())


def test_a_merge_stage_whose_coder_is_working_stops_the_lab_but_one_that_waits_does_not(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10)
        await h.rt.start()
        await h.rt.sync_now()
        assert gate(h, i).ok
        with h.rt.merge_agent(7):  # the stage's Coder resolves conflicts or fixes tests: it uses Claude
            with h.rt.merge_agent(7):  # two calls at once: still one ticket
                g = gate(h, i)
            assert (g.ok, g.code, g.reason) == (False, "ticket", "ticket #7 is being fixed for its merge")
            assert gate(h, i).code == "ticket"
        assert h.rt.claude_need() is None and gate(h, i).ok  # the call is over: a stage that waits for CI does not count
        with pytest.raises(RuntimeError):
            with h.rt.merge_agent(7):
                raise RuntimeError("the agent failed")
        assert h.rt.claude_need() is None  # also after an error
        await h.rt.stop()

    run(main())


@pytest.mark.parametrize("status", ["waiting", "succeeded", "failed", "cancelled"])
def test_a_ticket_that_waits_for_the_owner_or_a_merge_or_is_over_does_not_count(tmp_path, runner, status):
    async def main():
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10)
        n = h.issue()
        await h.rt.start()
        await h.rt.sync_now()
        set_status(h, n, status)
        assert h.rt.claude_need() is None and gate(h, i).ok
        await h.rt.stop()

    run(main())


def test_the_queue_of_a_paused_repo_does_not_count(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10)
        h.issue()
        await h.rt.start()
        await h.rt.sync_now()
        assert gate(h, i).code == "ticket"
        set_setting(h.engine, RUNTIME_PAUSED, True)
        assert gate(h, i).ok
        await h.rt.stop()

    run(main())


def test_a_ticket_in_another_repo_stops_the_lab_and_the_reason_names_the_repo(tmp_path, runner):
    async def main():
        a, b = make(tmp_path, "a"), make(tmp_path, "b")
        a.rt.lab_peers = lambda: [a.rt, b.rt]
        i = approved(a.engine, budget_usd=10)
        n = b.issue()
        await a.rt.start()
        await b.rt.start()
        await b.rt.sync_now()
        g = gate(a, i)
        assert g.code == "ticket" and g.reason == f"ticket #{n} is queued and can start now in repo {b.rt.repo_key}"
        await a.rt.stop()
        await b.rt.stop()

    run(main())


def test_with_no_active_run_the_check_of_a_repo_is_one_cheap_read(tmp_path, runner):
    h = make(tmp_path)
    reads = []
    real = h.rt.index.active
    h.rt.index.active = lambda: reads.append(1) or real()  # type: ignore[method-assign]
    assert h.rt.claude_need() is None and reads == [1]


def test_mifal_that_just_started_waits_until_the_first_syncs_are_done(tmp_path, runner):
    h = make(tmp_path)
    i = approved(h.engine, budget_usd=10)
    first = FirstSyncGate()
    first.begin()
    h.rt.first_sync_gate = first
    g = gate(h, i)
    assert (g.code, g.reason) == ("ticket", "mifal just started and is still reading the tickets")
    first.seal()  # nothing left to wait for
    assert gate(h, i).ok


# -- the usage limit ------------------------------------------------------------------------------------------------


def test_the_usage_limit_in_effect_says_no_and_over_but_not_ended_is_still_no(tmp_path, runner):
    h = make(tmp_path)
    i = approved(h.engine, budget_usd=10)
    now = [NOON]
    h.rt.usage_limit = UsageLimit(lambda: now[0])
    h.rt.usage_limit.hit(NOON + timedelta(hours=2))
    g = gate(h, i)
    assert g.code == "usage_limit" and "in effect until" in g.reason
    now[0] = NOON + timedelta(hours=3)  # over, and nobody has ended the window yet (the scheduler does)
    assert gate(h, i).code == "usage_limit" and "have not started again" in gate(h, i).reason
    assert h.rt.usage_limit.end()
    assert gate(h, i).ok


def test_a_run_that_waits_for_the_limit_keeps_the_lab_out_until_it_has_started(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10)
        n = h.issue()
        await h.rt.start()
        await h.rt.sync_now()
        set_status(h, n, "waiting", wait_reason="usage_limit", wait_until=NOON.isoformat())
        g = gate(h, i)
        assert g.code == "usage_limit" and f"ticket #{n}" in g.reason
        set_status(h, n, "waiting", wait_reason=None, wait_until=None)  # an ordinary wait does not count
        assert gate(h, i).ok
        await h.rt.stop()

    run(main())


def test_a_ticket_that_is_being_resumed_after_the_limit_still_counts(tmp_path, runner):
    h = make(tmp_path)
    i = approved(h.engine, budget_usd=10)
    h.rt._limit_resuming.add("7")  # the old run is cancelled, the new one is not made yet
    assert gate(h, i).code == "usage_limit" and "#7" in gate(h, i).reason
    h.rt._limit_resuming.discard("7")
    assert gate(h, i).ok


# -- the hours ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("spec,at,inside", [
    ("", "12:00", True),
    ("09:00-17:00", "08:59", False), ("09:00-17:00", "09:00", True), ("09:00-17:00", "16:59", True), ("09:00-17:00", "17:00", False),
    ("23:00-07:00", "22:59", False), ("23:00-07:00", "23:00", True), ("23:00-07:00", "23:59", True), ("23:00-07:00", "00:00", True),
    ("23:00-07:00", "06:59", True), ("23:00-07:00", "07:00", False), ("23:00-07:00", "12:00", False),
])
def test_hours_include_the_start_exclude_the_end_and_may_go_over_midnight(spec, at, inside):
    h, m = map(int, at.split(":"))
    assert lab_loop.in_hours(spec, datetime(2026, 12, 24, h, m, tzinfo=timezone.utc)) is inside


def test_outside_the_hours_the_gate_says_no_and_the_hours_come_from_the_setting(tmp_path, runner):
    h = make(tmp_path)
    i = approved(h.engine, budget_usd=10)
    assert gate(h, i).ok  # no hours: always
    hours("23:00-07:00")
    g = gate(h, i)
    assert (g.code, g.reason) == ("hours", "it is outside the Lab's hours (23:00-07:00)")
    h.rt.lab_clock = lambda: datetime(2026, 12, 25, 2, 0, tzinfo=timezone.utc)  # after midnight, still inside
    assert gate(h, i).ok


@pytest.mark.parametrize("bad", ["25:00-07:00", "23:00", "23:00-23:00", "9:00-17:00", "23:00-07:00 ", "night"])
def test_hours_that_are_not_a_time_range_are_refused(bad):
    from mifal.schemas import GlobalSettings

    with pytest.raises(ValueError) as e:
        GlobalSettings.model_validate({"lab": {"hours": bad}})
    assert "error: lab.hours" in str(e.value) and "next:" in str(e.value)


# -- another experiment ---------------------------------------------------------------------------------------------


def test_an_experiment_that_runs_a_job_has_the_lab_even_across_repos(tmp_path, runner):
    async def main():
        a, b = make(tmp_path, "a"), make(tmp_path, "b")
        a.rt.lab_peers = lambda: [a.rt, b.rt]
        b.rt.lab_peers = lambda: [a.rt, b.rt]
        await a.rt.start()
        await b.rt.start()
        ea = approved(a.engine, budget_usd=10)
        eb = approved(b.engine, budget_usd=10)
        jobs = lab_budget.add_jobs(b.engine, eb, [JobSpec("x", "x", 1.0)], NOON)
        assert jobs == 1
        (job,) = lab_budget.jobs_of(b.engine, eb)
        assert lab_budget.begin_job(b.engine, job.id, "api", NOON)
        g = gate(a, ea)
        assert g.code == "experiment" and f"experiment {eb} in repo {b.rt.repo_key} is running a job" == g.reason
        await a.rt.stop()
        await b.rt.stop()

    run(main())


def test_of_two_approved_experiments_the_first_goes_first_and_a_paused_one_blocks_nobody(tmp_path, runner):
    async def main():
        a, b = make(tmp_path, "a"), make(tmp_path, "b")
        for h in (a, b):
            h.rt.lab_peers = lambda: [a.rt, b.rt]
        await a.rt.start()
        await b.rt.start()
        first = approved(a.engine, budget_usd=10)
        second = approved(b.engine, budget_usd=10)
        assert gate(a, first).ok  # the one approved first is not held back by the other
        g = gate(b, second)
        assert g.code == "experiment" and f"experiment {first}" in g.reason and "approved first" in g.reason
        lab.pause(a.engine, first, "budget", "no money")  # a paused one does not block the others
        assert gate(b, second).ok
        lab.resume(a.engine, first)
        lab.stop(a.engine, REPO, first, "done", "owner")  # a stopped one neither
        assert gate(b, second).ok
        await a.rt.stop()
        await b.rt.stop()

    run(main())


def test_two_experiments_of_one_repo_do_not_wait_for_each_other_forever(tmp_path, runner):
    h = make(tmp_path)
    first = approved(h.engine, budget_usd=10)
    second = approved(h.engine, budget_usd=10)
    assert gate(h, first).ok and gate(h, second).code == "experiment"


# -- the money ------------------------------------------------------------------------------------------------------


def test_money_that_cannot_cover_the_next_job_says_no_with_the_amounts(tmp_path, runner):
    h = make(tmp_path)
    i = approved(h.engine, budget_usd=5)
    assert gate(h, i, 5.0).ok and gate(h, i, 5.01).code == "budget"
    g = gate(h, i, 6.0)
    assert "$0.00 of $5.00 is used" in g.reason and "$5.00 left" in g.reason and "up to $6.00" in g.reason


def test_the_reasons_come_in_the_order_the_ticket_names(tmp_path, runner):
    h = make(tmp_path)
    i = approved(h.engine, budget_usd=1)
    hours("23:00-07:00")
    h.rt._limit_resuming.add("7")
    assert gate(h, i, 9.0).code == "usage_limit"
    h.rt._limit_resuming.clear()
    assert gate(h, i, 9.0).code == "hours"
    hours("")
    assert gate(h, i, 9.0).code == "budget"


# -- an experiment that does not wait for tickets (#1409) -----------------------------------------------------------


def test_with_a_running_ticket_an_experiment_that_does_not_wait_may_start_and_one_that_waits_may_not(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        waits = approved(h.engine, budget_usd=10)
        i = approved(h.engine, budget_usd=10, no_wait=True)
        n = h.issue()
        await h.rt.start()
        await h.rt.sync_now()
        set_status(h, n, "running", started_at="2026-12-24T11:00:00+00:00")
        assert gate(h, waits).code == "ticket"
        assert gate(h, i).code == "experiment"  # the ticket is skipped; the first approved one has the Lab
        lab.stop(h.engine, REPO, waits, "done", "owner")
        assert gate(h, i) == lab_loop.YES
        lab.set_no_wait(h.engine, REPO, i, False, "owner")
        assert gate(h, i).code == "ticket"
        await h.rt.stop()

    run(main())


def test_an_experiment_that_does_not_wait_also_skips_the_first_sync_reason(tmp_path, runner):
    h = make(tmp_path)
    i = approved(h.engine, budget_usd=10, no_wait=True)
    first = FirstSyncGate()
    first.begin()
    h.rt.first_sync_gate = first
    assert gate(h, i).ok
    lab.set_no_wait(h.engine, REPO, i, False, "owner")
    assert gate(h, i).code == "ticket"


def test_no_wait_still_waits_for_the_usage_limit_in_effect_and_for_the_runs_it_paused(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10, no_wait=True)
        n = h.issue()
        await h.rt.start()
        await h.rt.sync_now()
        now = [NOON]
        h.rt.usage_limit = UsageLimit(lambda: now[0])
        h.rt.usage_limit.hit(NOON + timedelta(hours=2))
        assert gate(h, i).code == "usage_limit"
        now[0] = NOON + timedelta(hours=3)
        assert gate(h, i).code == "usage_limit"  # over, but the window is not ended yet
        assert h.rt.usage_limit.end()
        assert gate(h, i).ok
        set_status(h, n, "waiting", wait_reason="usage_limit", wait_until=NOON.isoformat())
        g = gate(h, i)
        assert g.code == "usage_limit" and f"ticket #{n}" in g.reason
        set_status(h, n, "waiting", wait_reason=None, wait_until=None)
        h.rt._limit_resuming.add("7")
        assert gate(h, i).code == "usage_limit"
        h.rt._limit_resuming.clear()
        assert gate(h, i).ok
        await h.rt.stop()

    run(main())


def test_no_wait_still_waits_for_a_resumed_run_that_is_queued_and_could_start(tmp_path, runner):
    async def main():
        h = make(tmp_path)
        i = approved(h.engine, budget_usd=10, no_wait=True)
        n = h.issue()
        await h.rt.start()
        await h.rt.sync_now()
        assert h.record(n).status == "queued"
        assert gate(h, i).ok  # an ordinary queued ticket does not hold it
        h.rt._limit_queued.add((str(n), h.record(n).seq))
        g = gate(h, i)
        assert (g.code, g.reason) == ("usage_limit", f"ticket #{n} is being resumed after the usage limit")
        set_setting(h.engine, RUNTIME_PAUSED, True)  # a paused repo starts nothing: it does not hold the Lab
        assert gate(h, i).ok
        set_setting(h.engine, RUNTIME_PAUSED, False)
        assert gate(h, i).code == "usage_limit"
        set_status(h, n, "running")  # it has started: the set forgets it
        assert gate(h, i).ok and h.rt._limit_queued == set()
        await h.rt.stop()

    run(main())


def test_no_wait_still_waits_for_the_hours(tmp_path, runner):
    h = make(tmp_path)
    i = approved(h.engine, budget_usd=10, no_wait=True)
    hours("23:00-07:00")
    assert gate(h, i).code == "hours"


def test_no_wait_still_leaves_the_lab_to_the_experiment_approved_first(tmp_path, runner):
    h = make(tmp_path)
    first = approved(h.engine, budget_usd=10)
    second = approved(h.engine, budget_usd=10, no_wait=True)
    g = gate(h, second)
    assert g.code == "experiment" and f"experiment {first}" in g.reason


def test_no_wait_still_stops_at_the_budget(tmp_path, runner):
    h = make(tmp_path)
    i = approved(h.engine, budget_usd=5, no_wait=True)
    assert gate(h, i, 5.0).ok and gate(h, i, 5.01).code == "budget"
