"""Idle repos poll less often (#259): the idle rule, the wake-up causes, the pace of both loops and the status."""

from __future__ import annotations

import asyncio

import pytest
from engine_stubs import Harness
from sqlmodel import Session, select

from mifal.db import RunRow
from mifal.settings import load_settings


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def run(coro):
    return asyncio.run(coro)


def _harness(tmp_path) -> tuple[Harness, Clock]:
    h = Harness(tmp_path)
    clock = Clock()
    h.rt.idle_clock = clock
    h.rt._last_change_at = clock()
    return h, clock


def _row(h, status="succeeded", pr_state=None, ticket="1") -> None:
    with Session(h.engine) as s:
        s.add(RunRow(ticket=ticket, seq=1, kind="issue", status=status, pr_state=pr_state))
        s.commit()


def test_idle_after_ten_quiet_minutes_and_not_before(tmp_path):
    h, clock = _harness(tmp_path)
    clock.now += 600
    assert not h.rt.is_idle()
    clock.now += 1
    assert h.rt.is_idle()


@pytest.mark.parametrize("status", ["queued", "running", "waiting"])
def test_a_run_that_is_queued_running_or_waiting_is_never_idle(tmp_path, status):
    h, clock = _harness(tmp_path)
    clock.now += 10_000
    _row(h, status)
    assert not h.rt.is_idle()


def test_a_running_merge_stage_is_never_idle(tmp_path):
    h, clock = _harness(tmp_path)
    clock.now += 10_000
    h.rt._stages[5] = None
    assert not h.rt.is_idle()
    del h.rt._stages[5]
    assert h.rt.is_idle()


def test_an_open_pr_is_never_idle_until_it_is_merged(tmp_path):
    h, clock = _harness(tmp_path)
    clock.now += 10_000
    _row(h, "succeeded", pr_state="open")
    assert not h.rt.is_idle()
    with Session(h.engine) as s:
        row = s.exec(select(RunRow)).one()
        row.pr_state = "merged"
        s.add(row)
        s.commit()
    assert h.rt.is_idle()


def test_the_pace_is_the_idle_one_only_while_idle(tmp_path):
    h, clock = _harness(tmp_path)
    s = load_settings(h.project)
    assert (s.poll_interval_s, s.idle_poll_interval_s) == (30, 180)
    assert h.rt.poll_delay() == 30 and h.rt.merge_delay() == h.rt.merge_tick_s
    clock.now += 601
    assert h.rt.poll_delay() == 180 and h.rt.merge_delay() == 180
    h.rt.note_activity("test")
    assert h.rt.poll_delay() == 30 and h.rt.merge_delay() == h.rt.merge_tick_s


def test_equal_intervals_turn_the_feature_off(tmp_path, monkeypatch):
    h, clock = _harness(tmp_path)
    monkeypatch.setenv("MIFAL_POLL_INTERVAL_S", "7")
    s = load_settings(h.project)
    assert s.poll_interval_s == 7 and s.idle_poll_interval_s == 7  # the override wins over both
    clock.now += 10_000
    assert h.rt.is_idle()
    assert h.rt.poll_delay() == 7
    assert h.rt.merge_delay() == h.rt.merge_tick_s  # today's pace


def test_an_idle_value_below_the_normal_one_is_not_faster(tmp_path, monkeypatch):
    h, clock = _harness(tmp_path)
    monkeypatch.setenv("MIFAL_POLL_INTERVAL_S", "90")
    clock.now += 10_000
    assert h.rt.poll_delay() == 90


def test_a_new_run_and_a_run_start_wake_the_repo(tmp_path):
    async def main():
        h, clock = _harness(tmp_path)
        clock.now += 700
        assert h.rt.is_idle()
        n = h.issue()
        record = h.rt.create_run("issue", str(n), h.gh.get_issue(n), workflow_id="default")
        assert h.rt._last_change_at == clock() and h.rt._sync_kick.is_set()
        clock.now += 700
        h.rt._sync_kick.clear()
        h.rt._launch(record)
        assert h.rt._last_change_at == clock() and h.rt._sync_kick.is_set()

    run(main())


def test_sync_now_by_hand_wakes_the_repo_but_a_polled_pass_does_not(tmp_path):
    async def main():
        h, clock = _harness(tmp_path)
        await h.rt.start()
        clock.now += 700
        h.rt._last_change_at = clock() - 700
        await h.rt.sync_now(polled=True)
        assert h.rt._last_change_at == clock() - 700  # a quiet polled pass is not activity
        await h.rt.sync_now()
        assert h.rt._last_change_at == clock()
        await h.rt.stop()

    run(main())


def test_a_pass_that_sees_a_change_wakes_the_repo(tmp_path):
    async def main():
        h, clock = _harness(tmp_path)
        await h.rt.start()
        await h.rt.sync_now(polled=True)
        clock.now += 700
        h.rt._last_change_at = clock() - 700
        h.issue()  # a new issue on GitHub
        await h.rt.sync_now(polled=True)
        assert h.rt._last_change_at == clock()
        await h.rt.stop()

    run(main())


def test_a_kick_cuts_a_long_nap_short_and_it_re_evaluates_the_delay(tmp_path):
    async def main():
        h, clock = _harness(tmp_path)
        delay = {"v": 180.0}
        kick = asyncio.Event()
        task = asyncio.create_task(h.rt._nap(clock(), lambda: delay["v"], kick))
        await asyncio.sleep(0.05)
        assert not task.done()
        delay["v"] = 0.0  # the repo is back to a pace that is already due
        kick.set()
        await asyncio.wait_for(task, 1)

    run(main())


def test_note_activity_from_another_thread_kicks_the_loop(tmp_path):
    async def main():
        h, clock = _harness(tmp_path)
        h.rt._loop = asyncio.get_running_loop()  # not started: no loop consumes the kicks
        await asyncio.to_thread(h.rt.note_activity, "thread")
        await asyncio.sleep(0.05)
        assert h.rt._sync_kick.is_set() and h.rt._merge_kick.is_set()

    run(main())


def test_the_status_says_idle_and_the_pace(tmp_path):
    async def main():
        h, clock = _harness(tmp_path)
        await h.rt.start()
        st = h.rt.status()
        assert (st.idle, st.poll_every_s) == (False, 30)
        clock.now += 601
        st = h.rt.status()
        assert (st.idle, st.poll_every_s) == (True, 180)
        await h.rt.stop()
        st = h.rt.status()
        assert (st.idle, st.poll_every_s) == (False, None)

    run(main())
