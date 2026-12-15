"""One guard for every source of a flake and the fix-ticket burst limit (#615). A fake clock (`now=`), fake runners, no sleeps."""

from __future__ import annotations

import asyncio
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from engine_stubs import Harness

from mifal import attention, flake_hunt, flaky, flaky_guard, flaky_tickets
from mifal.db import create_tables, make_engine
from mifal.github.fake import FakeGitHub
from mifal.runtime.executor import RunExecutor
from mifal.runtime.ports import GhWorkflowRun
from mifal.settings import get_setting

T0 = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
SHA = "a" * 40
TEXT = "E   assert 1 == 2"
MANY = flaky.OVERLOAD_RETRIES + 1


def ids(n: int) -> list[str]:
    return [f"tests/test_x.py::test_{i}" for i in range(n)]


def run(coro):
    return asyncio.run(coro)


def notice_text(engine, now=None) -> str:
    note = flaky_guard.current_notice(engine, now)
    assert note is not None
    return note["text"]


@pytest.fixture
def engine(tmp_path):
    e = make_engine(tmp_path / "db.sqlite")
    create_tables(e)
    return e


def test_a_base_run_with_more_than_the_limit_records_nothing_and_raises_one_notice(tmp_path):
    async def main():
        h = Harness(tmp_path)
        pushed: list[int] = []
        h.rt.bus.attention = lambda: pushed.append(1)  # type: ignore[method-assign]
        many = ids(MANY)
        h.rt._base_flakes(SHA, many, {t: TEXT for t in many})
        await h.run_to_idle()
        assert flaky.list_all(h.engine) == []
        assert not [i for i in h.gh.list_open_issues() if i.title.startswith("Fix flaky test")]
        assert pushed == [1]
        text = notice_text(h.engine)
        assert f"base run on {SHA[:7]} had {MANY} tests fail and then pass" in text and "open files, disk, load" in text

    run(main())


def test_a_base_run_under_the_limit_records_as_before(tmp_path):
    async def main():
        h = Harness(tmp_path)
        few = ids(flaky.OVERLOAD_RETRIES)
        h.rt._base_flakes(SHA, few, {t: TEXT for t in few})
        assert len(flaky.list_all(h.engine)) == len(few)
        row = flaky.get(h.engine, few[0])
        assert flaky.occurrences(row)[0]["source"] == "base" and flaky.occurrences(row)[0]["excerpt"] == TEXT
        assert flaky_guard.current_notice(h.engine) is None

    run(main())


def test_mass_failures_without_failure_text_count_as_an_environment_problem(engine):
    few = ids(flaky.EMPTY_TEXT_SUSPECT + 1)
    assert flaky_guard.admit(engine, "base", SHA, few, excerpts={}, now=T0) == []
    other = ids(flaky.EMPTY_TEXT_SUSPECT)
    assert flaky_guard.admit(engine, "base", SHA, other, excerpts={}, now=T0) == other  # a few without text: a person's call
    assert flaky_guard.admit(engine, "base", SHA, few, excerpts={t: TEXT for t in few}, now=T0) == few


def test_a_full_disk_error_trips_the_guard_and_the_event_names_count_source_commit_and_error(engine):
    events: list[tuple[str, str]] = []
    got = flaky_guard.admit(engine, "check", SHA, ids(2), error="OSError: ENOSPC", now=T0,
                            event=lambda kind, msg: events.append((kind, msg)))
    assert got == [] and len(events) == 1
    kind, msg = events[0]
    assert kind == "warning" and "2" in msg and "Tests step" in msg and SHA[:7] in msg and "ENOSPC" in msg


def test_the_nightly_hunt_is_guarded_too(tmp_path):
    async def main():
        h = Harness(tmp_path)
        cases = "".join(f'<testcase classname="tests.test_x" name="test_{i}"><failure message="boom">boom</failure></testcase>'
                        for i in range(MANY))
        h.gh.set_workflow_runs(flake_hunt.WORKFLOW, [GhWorkflowRun(id=5, head_sha=SHA, url="https://x/runs/5", conclusion="failure")])
        h.gh.set_run_report(5, flake_hunt.artifact("plain"), f"<testsuite>{cases}</testsuite>")
        await flake_hunt.ingest(h.rt)
        assert flaky.list_all(h.engine) == []
        assert "nightly hunt" in notice_text(h.engine)

    run(main())


def test_the_tests_step_and_repair_are_guarded_too(engine):
    events: list[tuple[str, str]] = []
    pushed: list[int] = []
    me = SimpleNamespace(
        record=SimpleNamespace(base_sha=SHA, ticket="9", seq=1, pr=None), env=SimpleNamespace(
            engine=engine, flake_tickets=None, bus=SimpleNamespace(attention=lambda: pushed.append(1))),
        _event=lambda kind, msg, **kw: events.append((kind, msg)))

    async def head():
        return SHA

    me._head_sha = head
    me._flake_excerpts = lambda steps, found: {}
    me._under_load = lambda text: False
    step = SimpleNamespace(id="05-run-tests")
    run(RunExecutor._record_local_flakes(me, step, ids(MANY), "check"))  # type: ignore[arg-type]
    assert flaky.list_all(engine) == [] and len(events) == 1 and pushed == [1]
    me.record.seq = 2  # another run: the tripped one's burst does not carry over to it
    run(RunExecutor._record_local_flakes(me, step, ids(2), "repair"))  # type: ignore[arg-type]
    assert len(flaky.list_all(engine)) == 2


def test_a_second_trip_within_an_hour_updates_the_notice_and_a_later_one_starts_a_new_one(engine):
    first = flaky_guard.notice(engine, "one", T0)
    again = flaky_guard.notice(engine, "two", T0 + timedelta(minutes=59))
    assert again["id"] == first["id"] and again["text"] == "two" and again["count"] == 2
    later = flaky_guard.notice(engine, "three", T0 + timedelta(minutes=59 + 61))
    assert later["id"] != first["id"]
    assert flaky_guard.current_notice(engine, T0 + timedelta(days=2)) is None  # shown for a few hours only
    assert flaky_guard.current_notice(engine, T0 + timedelta(hours=9)) is None
    assert flaky_guard.current_notice(engine, T0 + timedelta(hours=4)) is not None


def test_the_notice_is_one_attention_item_of_the_repo(engine):
    flaky_guard.admit(engine, "base", SHA, ids(MANY), now=datetime.now(timezone.utc))
    ctx = SimpleNamespace(engine=engine, id="repo1")
    items = attention._flaky_env_items(ctx, "repo")  # type: ignore[arg-type]
    assert len(items) == 1 and items[0].kind == "environment" and "treated as an environment problem" in items[0].summary
    item = items[0]
    assert item.title == "Tests failed in bulk: check the machine" and item.action == "check_machine"
    assert item.since is not None and item.link == "/r/repo1/settings"


def seed_due(engine, test: str) -> None:
    for i in range(flaky.FLAKES_FOR_TICKET):
        flaky.record_flake(engine, test, pr=None, head=f"h{i}", run_url="", source="retry", now=T0, excerpt=TEXT)


def test_an_occurrence_with_no_failure_text_does_not_open_a_ticket(engine):
    for i in range(flaky.FLAKES_FOR_TICKET):
        flaky.record_flake(engine, "t::a", pr=None, head=f"h{i}", run_url="", source="base", now=T0)
    assert not flaky.fix_ticket_due(flaky.get(engine, "t::a"), T0)
    flaky.record_flake(engine, "t::a", pr=None, head="h9", run_url="", source="retry", now=T0, excerpt=TEXT)
    assert flaky.fix_ticket_due(flaky.get(engine, "t::a"), T0)  # one occurrence with text is enough


def test_the_burst_limit_holds_the_fourth_ticket_for_an_hour_and_then_releases_it(engine):
    tests = [f"t::{i}" for i in range(flaky.MAX_TICKETS_PER_HOUR + 1)]
    for t in tests:
        seed_due(engine, t)
    hub = FakeGitHub()

    async def open_all(now):
        opened = []
        for t in tests:
            if flaky_tickets.claim_due(engine, None, t, now):
                if await flaky_tickets.open_fix_ticket(engine, hub, None, t, now=now):
                    opened.append(t)
        return opened

    first = asyncio.run(open_all(T0))
    assert first == tests[:3] and flaky.get(engine, tests[3]).fix_ticket is None
    assert "held" in notice_text(engine, T0)
    assert flaky_guard.burst_full(engine, T0 + timedelta(minutes=30))
    assert not flaky_guard.burst_full(engine, T0 + timedelta(minutes=61))
    assert flaky_tickets.claim_due(engine, None, tests[3], T0 + timedelta(minutes=61))


# ---- bursts per run and per window (#726) ------------------------------------------------------------------------


def test_twelve_tests_from_one_run_in_three_calls_trip_the_guard(engine):
    pushed: list[int] = []
    events: list[str] = []
    allowed = []
    for k in range(3):
        allowed.append(flaky_guard.admit(
            engine, "check", SHA, ids(12)[k * 4:(k + 1) * 4], run="9/1", now=T0 + timedelta(minutes=k * 5),
            on_change=lambda: pushed.append(1), event=lambda kind, msg: events.append(msg)))
    assert allowed[:2] == [ids(12)[:4], ids(12)[4:8]] and allowed[2] == []  # the third call crosses 10
    assert len(events) == 1 and "run 9/1" in events[0] and pushed == [1]
    assert "environment problem" in notice_text(engine, T0 + timedelta(minutes=10))


def test_twelve_tests_from_twelve_runs_in_a_day_do_not_trip(engine):
    for i, tid in enumerate(ids(12)):
        assert flaky_guard.admit(engine, "check", SHA, [tid], run=f"{i}/1", now=T0 + timedelta(hours=i * 2)) == [tid]
    assert flaky_guard.current_notice(engine, T0 + timedelta(days=1)) is None


def test_more_than_twenty_tests_from_all_local_runs_in_a_window_trip_the_guard(engine):
    many = ids(22)
    got = [flaky_guard.admit(engine, "check", SHA, many[i * 4:(i + 1) * 4], run=f"{i}/1", now=T0 + timedelta(minutes=i))
           for i in range(6)]
    assert got[:5] == [many[i * 4:(i + 1) * 4] for i in range(5)] and got[5] == []
    assert "30 minutes" in notice_text(engine, T0 + timedelta(minutes=6))


def test_entries_older_than_the_window_do_not_count(engine):
    assert flaky_guard.admit(engine, "check", SHA, ids(8), run="9/1", now=T0) == ids(8)
    later = T0 + flaky.BURST_WINDOW + timedelta(minutes=1)
    assert flaky_guard.admit(engine, "check", SHA, ids(8)[:0] + [f"t::other{i}" for i in range(8)], run="9/1", now=later)


def test_ci_sources_are_not_in_the_local_window(engine):
    for i in range(3):
        assert flaky_guard.admit(engine, "retry", SHA, ids(8), run="", now=T0 + timedelta(minutes=i), retried=8)


def test_a_hold_keeps_the_mass_flake_text_and_counts_the_held_tickets(engine):
    flaky_guard.notice(engine, f"A Tests step on aaaaaaa had {MANY} tests fail and then pass.", T0, MANY)
    flaky_guard.hold(engine, "t::a", T0 + timedelta(minutes=5))
    flaky_guard.hold(engine, "t::b", T0 + timedelta(minutes=6))
    flaky_guard.hold(engine, "t::b", T0 + timedelta(minutes=7))  # the same test again: not counted twice
    text = notice_text(engine, T0 + timedelta(minutes=7))
    assert f"had {MANY} tests fail and then pass" in text
    assert text.count(flaky_guard.HELD_MARK) == 1 and f"{flaky_guard.HELD_MARK}2 " in text


def test_a_hold_alone_says_how_many_are_held_and_pushes_the_attention_bus(engine):
    tests = [f"t::{i}" for i in range(flaky.MAX_TICKETS_PER_HOUR + 2)]
    for t in tests:
        seed_due(engine, t)
    for _ in range(flaky.MAX_TICKETS_PER_HOUR):
        flaky_guard.ticket_opened(engine, T0)
    pushed: list[int] = []
    for t in tests[-2:]:
        assert not flaky_tickets.claim_due(engine, None, t, T0, lambda: pushed.append(1))
    assert pushed == [1, 1]
    assert f"{flaky_guard.HELD_MARK}2 " in notice_text(engine, T0)


def test_open_due_passes_on_change_to_the_hold(engine):
    # open_due reads the real clock, so the flakes are recorded at the real now, not at T0 (they age out of the window)
    for i in range(flaky.FLAKES_FOR_TICKET):
        flaky.record_flake(engine, "t::x", pr=None, head=f"h{i}", run_url="", source="retry",
                           now=datetime.now(timezone.utc), excerpt=TEXT)
    for _ in range(flaky.MAX_TICKETS_PER_HOUR):
        flaky_guard.ticket_opened(engine)
    pushed: list[int] = []
    assert run(flaky_tickets.open_due(engine, FakeGitHub(), None, ["t::x"], lambda: pushed.append(1))) == []
    assert pushed == [1]


# ---- race safety and the claim count (#880) ----------------------------------------------------------------------


def _threads(n: int, target) -> None:
    barrier = threading.Barrier(n)
    errors: list[BaseException] = []

    def work(i: int) -> None:
        try:
            barrier.wait(timeout=10)
            target(i)
        except BaseException as exc:  # noqa: BLE001 - re-raised below
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(i,), name=f"test-worker-{i}") for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not errors and not any(t.is_alive() for t in threads)


def test_threaded_admits_keep_every_entry_of_the_burst_log(engine, monkeypatch):
    monkeypatch.setattr(flaky, "RUN_BURST", 1000)
    monkeypatch.setattr(flaky, "WINDOW_BURST", 1000)
    n = 8
    _threads(n, lambda i: flaky_guard.admit(engine, "check", SHA, [f"t::{i}-{k}" for k in range(3)], run=f"{i}/1", now=T0))
    log = get_setting(engine, flaky_guard.BURST_LOG_KEY, [])
    assert len(log) == n * 3 and len({e["id"] for e in log}) == n * 3


def test_parallel_claims_do_not_exceed_the_ticket_limit(engine):
    tests = [f"t::{i}" for i in range(8)]
    for t in tests:
        seed_due(engine, t)
    won: list[bool] = []
    _threads(len(tests), lambda i: won.append(flaky_tickets.claim_due(engine, None, tests[i], T0)))
    assert sum(won) == flaky.MAX_TICKETS_PER_HOUR
    assert len(get_setting(engine, flaky_guard.BURST_KEY, [])) == flaky.MAX_TICKETS_PER_HOUR
    assert flaky_guard.burst_full(engine, T0)
    claimed = [t for t in tests if flaky.get(engine, t).fix_ticket == 0]
    assert len(claimed) == flaky.MAX_TICKETS_PER_HOUR  # a held test gave its row back


def test_a_ticket_that_fails_to_open_frees_its_slot(engine):
    for t in ("t::a", "t::b"):
        seed_due(engine, t)
    for _ in range(flaky.MAX_TICKETS_PER_HOUR - 1):
        flaky_guard.ticket_opened(engine, T0)

    class Broken(FakeGitHub):
        def create_issue(self, *a, **k):
            raise RuntimeError("boom")

    assert flaky_tickets.claim_due(engine, None, "t::a", T0)
    assert flaky_guard.burst_full(engine, T0)
    assert not run(flaky_tickets.open_fix_ticket(engine, Broken(), None, "t::a", now=T0))
    assert not flaky_guard.burst_full(engine, T0) and flaky.get(engine, "t::a").fix_ticket is None
    assert flaky_tickets.claim_due(engine, None, "t::b", T0)


def test_a_ci_scan_with_a_full_disk_in_the_job_log_records_no_flakes_and_raises_the_notice(engine):
    from mifal import merge_ci
    from mifal.runtime.ports import GhCheck

    hub = FakeGitHub()
    hub.set_checks(SHA, [GhCheck(name="test", state="failure", url="https://github.com/o/r/actions/runs/77/job/1")])
    hub.set_run_report(77, merge_ci.TEST_REPORT, (Path(__file__).parent / "data" / "junit_green_retry.xml").read_text())
    hub.set_run_log(77, "collecting...\nOSError: [Errno 28] No space left on device\n")
    stage = SimpleNamespace(engine=engine, hub=hub, req=SimpleNamespace(number=5, pr=5), rt=None)
    recovery = merge_ci.CiRecovery(stage)  # type: ignore[arg-type]
    scan = run(recovery.scan(SHA))
    assert scan.run_id == 77 and scan.flaked == [] and flaky.list_all(engine) == []
    assert "environment problem" in notice_text(engine)
