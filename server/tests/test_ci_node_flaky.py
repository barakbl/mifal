"""#1006: a flake seen in a run's own CI step feeds the whole flaky machinery, like the merge stage. Fake GitHub, fake clock."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from engine_stubs import Harness

from mifal import flaky, flaky_guard, flaky_tickets, merge_ci
from mifal.runtime import ci_node
from mifal.schemas import StepRecord

T0 = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
TEXT = "E   assert 1 == 2"


EVENTS: list[tuple[str, str]] = []  # the events of the last `green` call


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def clock(monkeypatch):
    """A fake clock: every module of the flaky machinery reads `now[0]`."""
    now = [T0]
    for mod in (flaky, flaky_guard):
        monkeypatch.setattr(mod, "_now", lambda: now[0])
    return now


def ids(n: int) -> list[str]:
    return [f"tests/test_x.py::test_{i}" for i in range(n)]


def reading(test_ids, *, text=TEXT, both=False, error="") -> merge_ci.ReportRead:
    scan = merge_ci.CiScan()
    scan.run_url = "https://github.com/acme/widgets/actions/runs/77"
    return merge_ci.ReportRead(
        scan, flakes=[(i, "retry", both) for i in test_ids], excerpts={i: text for i in test_ids} if text else {}, error=error)


async def green(h: Harness, monkeypatch, head: str, read: merge_ci.ReportRead, seq: int = 1) -> StepRecord:
    async def fake_read(ex, head_, prior):
        return read

    monkeypatch.setattr(ci_node, "_read", fake_read)
    monkeypatch.setattr(ci_node, "_write", lambda ex, step, result: None)
    events: list[tuple[str, str]] = []
    record = SimpleNamespace(ticket="5", seq=seq, ci_reruns={}, ci_open=[], ci_signatures={})
    ex = SimpleNamespace(record=record, env=h.rt._exec_env(), _event=lambda kind, msg, step=None: events.append((kind, msg)),
                         events=events)
    step = StepRecord(id="08-github-ci", node_id="ci", index=8, node_type="check", node_name="GitHub CI")
    assert await ci_node._green(ex, step, 12, head, head, {}) == "pass"
    EVENTS[:] = events
    return step


def fix_tickets(h: Harness):
    return [i for i in h.gh.state.issues if "Fix flaky test" in i.title]


def test_a_ci_step_flake_keeps_its_failure_text_and_both_attempts(tmp_path, monkeypatch, clock):
    async def main():
        h = Harness(tmp_path)
        await green(h, monkeypatch, "h1" * 20, reading(["tests/test_a.py::test_x"], both=True))
        occ = flaky.occurrences(flaky.get(h.engine, "tests/test_a.py::test_x"))
        assert [o["source"] for o in occ] == ["pr"]
        assert TEXT in occ[0]["excerpt"] and occ[0]["both_attempts_failed"] is True and occ[0]["step"] == "08-github-ci"

    run(main())


def test_two_ci_step_runs_open_one_fix_ticket_and_a_third_comments(tmp_path, monkeypatch, clock):
    async def main():
        h = Harness(tmp_path)
        tid = "tests/test_a.py::test_x"
        await green(h, monkeypatch, "h1" * 20, reading([tid]), seq=1)
        assert fix_tickets(h) == []
        clock[0] += timedelta(days=1)
        await green(h, monkeypatch, "h2" * 20, reading([tid]), seq=2)
        assert len(fix_tickets(h)) == 1
        number = fix_tickets(h)[0].number
        clock[0] += timedelta(days=1)
        await green(h, monkeypatch, "h3" * 20, reading([tid]), seq=3)
        assert len(fix_tickets(h)) == 1
        comments = next(i for i in h.gh.state.issues if i.number == number).comments
        assert any("flaked again (PR run) on PR #12, `h3h3h3h`" in c.body for c in comments)

    run(main())


def test_a_ticket_held_by_the_burst_limit_opens_on_the_next_ci_step_flake_after_the_hour(tmp_path, monkeypatch, clock):
    async def main():
        h = Harness(tmp_path)
        tests = ids(flaky.MAX_TICKETS_PER_HOUR + 1)
        for n, head in enumerate(("h1" * 20, "h2" * 20)):
            await green(h, monkeypatch, head, reading(tests), seq=n + 1)
            clock[0] += timedelta(minutes=1)
        held = tests[-1]
        assert len(fix_tickets(h)) == flaky.MAX_TICKETS_PER_HOUR  # the fourth is due but held
        assert not flaky.get(h.engine, held).fix_ticket
        clock[0] += timedelta(hours=1)
        await green(h, monkeypatch, "h3" * 20, reading([held]), seq=3)
        assert len(fix_tickets(h)) == flaky.MAX_TICKETS_PER_HOUR + 1

    run(main())


def test_a_mass_flake_from_one_ci_step_is_stopped_by_the_guard(tmp_path, monkeypatch, clock):
    async def main():
        h = Harness(tmp_path)
        many = ids(flaky.OVERLOAD_RETRIES + 1)
        step = await green(h, monkeypatch, "h1" * 20, reading(many))
        assert all(flaky.get(h.engine, t) is None for t in many)
        assert step.ci_flaky == [] and flaky_guard.current_notice(h.engine) is not None
        assert len([e for e in EVENTS if e[0] == "warning"]) == 1

    run(main())


def test_a_full_disk_in_the_log_stops_the_guard_too(tmp_path, monkeypatch, clock):
    async def main():
        h = Harness(tmp_path)
        await green(h, monkeypatch, "h1" * 20, reading(["tests/test_a.py::test_x"], error="OSError: No space left on device"))
        assert flaky.get(h.engine, "tests/test_a.py::test_x") is None

    run(main())


def test_a_green_ci_step_still_passes_when_the_registry_raises(tmp_path, monkeypatch, clock):
    async def main():
        h = Harness(tmp_path)

        def boom(*a, **k):
            raise RuntimeError("registry down")

        monkeypatch.setattr(flaky, "record_flake", boom)
        step = await green(h, monkeypatch, "h1" * 20, reading(["tests/test_a.py::test_x"]))
        assert step.outcome in (None, "pass") or step.summary.startswith("CI passed")
        monkeypatch.setattr(flaky_guard, "admit", boom)
        await green(h, monkeypatch, "h2" * 20, reading(["tests/test_a.py::test_x"]))

    run(main())


def test_two_both_attempts_flakes_from_ci_steps_quarantine_the_test(tmp_path, monkeypatch, clock):
    async def main():
        h = Harness(tmp_path)
        opened: list[str] = []

        async def fake_pr(rt, git, hub, test_id):
            opened.append(test_id)
            return 99

        monkeypatch.setattr(merge_ci, "open_quarantine_pr", fake_pr)
        tid = "tests/test_a.py::test_x"
        await green(h, monkeypatch, "h1" * 20, reading([tid], both=True), seq=1)
        clock[0] += timedelta(days=1)
        await green(h, monkeypatch, "h2" * 20, reading([tid], both=True), seq=2)
        assert opened == [tid] and flaky.get(h.engine, tid).state == "quarantined"

    run(main())
