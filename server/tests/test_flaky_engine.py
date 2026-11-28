"""Engine side of flaky tests: the `checks` feedback run, the low-priority queue and the quarantine deadline tick."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from engine_stubs import Harness
from sqlmodel import Session

from mifal import flaky
from mifal.db import IssueRow


def run(coro):
    return asyncio.run(coro)


def test_a_checks_feedback_run_gives_the_coder_the_failing_tests(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        pr = h.gh.state.prs[0]
        sent: list[tuple[int, str]] = []
        original = h.gh.create_comment
        h.gh.create_comment = lambda num, body: (sent.append((num, body)), original(num, body))[1]  # type: ignore[method-assign]

        text = "Failing tests:\n- `tests/test_a.py::test_x`\n\n```\nE   assert 1 == 2\n```"
        assert await h.rt.start_checks_feedback_run(n, pr.number, text) is True
        await h.run_to_idle()

        rec = h.record(n)
        assert rec.seq == 2 and rec.kind == "feedback" and rec.feedback.kind == "checks"
        assert rec.status == "succeeded", rec.error
        prompt = (h.paths.step_dir(str(n), 2, rec.steps[0].id) / "prompt.md").read_text()
        assert "## CI tests failed" in prompt and "tests/test_a.py::test_x" in prompt and "assert 1 == 2" in prompt
        assert any("fixed the failing CI tests" in b for num, b in sent if num == pr.number)
        assert len(h.gh.state.prs) == 1  # the same PR
        await h.rt.stop()

    run(main())


def test_a_checks_feedback_run_needs_a_finished_run(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        assert await h.rt.start_checks_feedback_run(999, 1, "x") is False
        await h.rt.stop()

    run(main())


def test_a_low_priority_task_runs_after_every_other_ready_task(tmp_path):
    async def main():
        h = Harness(tmp_path)
        a, low, b = h.issue(), h.issue(), h.issue()  # `low` is created before `b` and would be second
        _seed(h, a, b)
        _seed(h, low, low_priority=True)
        rows = {r.number: r for r in _rows(h)}
        records = {n: h.rt.create_run("issue", str(n), h.gh.get_issue(n), workflow_id="default") for n in (a, low, b)}
        order = sorted(records, key=lambda n: h.rt._priority(records[n], rows))
        assert order[-1] == low and set(order[:2]) == {a, b}
        # a person's task is ahead even when the fix ticket was placed first in the queue
        with Session(h.engine) as s:
            s.get(IssueRow, low).queue_pos = 0.5
            s.commit()
        rows = {r.number: r for r in _rows(h)}
        assert sorted(records, key=lambda n: h.rt._priority(records[n], rows))[-1] == low

    run(main())


def _seed(h, *numbers: int, **fields) -> None:
    with Session(h.engine) as s:
        for n in numbers:
            s.add(IssueRow(number=n, title=f"t{n}", **fields))
        s.commit()


def _rows(h) -> list[IssueRow]:
    from sqlmodel import select

    with Session(h.engine, expire_on_commit=False) as s:
        return list(s.exec(select(IssueRow)).all())


def test_the_tick_moves_the_fix_ticket_of_an_overdue_quarantine_to_the_top(tmp_path):
    async def main():
        h = Harness(tmp_path)
        a, fix = h.issue(), h.issue()
        week_ago = datetime.now(timezone.utc) - timedelta(days=8)
        _seed(h, a, queue_pos=1.0)
        _seed(h, fix, queue_pos=2.0, low_priority=True)
        flaky.record_flake(h.engine, "tests/t.py::t", pr=1, head="x", run_url="", source="rerun")
        flaky.set_fix_ticket(h.engine, "tests/t.py::t", fix)
        flaky.quarantine(h.engine, "tests/t.py::t", week_ago)
        assert flaky.overdue_count(h.engine) == 1

        assert await h.rt.flaky_tick() == [fix]
        assert await h.rt.flaky_tick() == []

        rows = {r.number: r for r in _rows(h)}
        assert not rows[fix].low_priority and rows[fix].queue_pos < rows[a].queue_pos

    run(main())


def test_a_merged_fix_ticket_pr_marks_the_test_fixed(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        flaky.record_flake(h.engine, "tests/t.py::t", pr=1, head="x", run_url="", source="retry")
        flaky.set_fix_ticket(h.engine, "tests/t.py::t", n)
        h.gh.merge_pr(h.record(n).pr.number)  # the fix ticket's PR is merged
        for _ in range(10):  # the PR listing is refreshed every 10 minutes: force it until it lands
            h.rt._syncer._last_cleanup = float("-inf")
            await h.rt.sync_now()
            if flaky.get(h.engine, "tests/t.py::t").state == "fixed":
                break
        assert flaky.get(h.engine, "tests/t.py::t").state == "fixed"
        await h.rt.stop()

    run(main())
