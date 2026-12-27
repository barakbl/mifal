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


def _merge_fix_pr(tmp_path, proven: bool | None) -> str:
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        flaky.record_flake(h.engine, "tests/t.py::t", pr=1, head="x", run_url="", source="retry")
        flaky.set_fix_ticket(h.engine, "tests/t.py::t", n)
        if proven is not None:
            flaky.set_fix_proof(h.engine, ["tests/t.py::t"], proven)
        h.gh.merge_pr(h.record(n).pr.number)  # the fix ticket's PR is merged
        for _ in range(10):  # the PR listing is refreshed every 10 minutes: force it until it lands
            h.rt._syncer._last_cleanup = float("-inf")
            await h.rt.sync_now()
            if flaky.get(h.engine, "tests/t.py::t").state != "active":
                break
        state = flaky.get(h.engine, "tests/t.py::t").state
        await h.rt.stop()
        return state

    return run(main())


def test_a_merged_fix_ticket_pr_marks_a_proven_test_fixed(tmp_path):
    assert _merge_fix_pr(tmp_path, True) == "fixed"


def test_a_merged_fix_ticket_pr_without_a_proof_leaves_the_test_unproven(tmp_path):
    assert _merge_fix_pr(tmp_path, None) == "unproven"


# ---- local flakes (#243) ----------------------------------------------------------------------------------------


def _local_harness(tmp_path, plan, **kw):
    from test_phase6_runtime import harness

    return harness(tmp_path, plan, **kw)


def _seed_flaky(h, *ids, source="rerun"):
    for tid in ids:
        flaky.record_flake(h.engine, tid, pr=1, head="abc", run_url="", source=source)


def test_a_check_that_fails_only_on_known_flaky_tests_is_rerun_without_a_repair_step(tmp_path):
    from test_phase6_runtime import failing, steps

    async def main():
        h = _local_harness(tmp_path, {"run-tests.sh": [failing("t.py::a", "t.py::b"), "pass"]})
        _seed_flaky(h, "t.py::a", "t.py::b")
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        first, rerun = steps(rec, "Run tests")[0], steps(rec, "Run tests (rerun after flake)")
        assert first.outcome == "fail" and first.flaky_known == ["t.py::a", "t.py::b"]
        assert len(rerun) == 1 and rerun[0].outcome == "pass" and rerun[0].parents == [first.id]
        assert rec.flake_reruns == {first.node_id: first.id} and rec.repairs == {}
        assert not any(x.node_type in ("repair", "review") for x in rec.steps)
        assert len(steps(rec, "Coder")) == 1
        assert any("Rerunning 2 known flaky tests" in e.get("message", "") for e in h.events(n))
        for tid in ("t.py::a", "t.py::b"):
            occ = [o for o in flaky.occurrences(flaky.get(h.engine, tid)) if o["source"] == "check"]
            assert len(occ) == 1 and occ[0]["run"] == f"{n}/1" and occ[0]["step"] == rerun[0].id and occ[0]["head"]
        await h.rt.stop()

    run(main())


def test_one_unknown_failing_test_takes_the_normal_path(tmp_path):
    from test_phase6_runtime import failing, steps

    async def main():
        h = _local_harness(tmp_path, {"run-tests.sh": [failing("t.py::a", "t.py::new"), "pass"]})
        _seed_flaky(h, "t.py::a")
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.flake_reruns == {} and steps(rec, "Run tests (rerun after flake)") == []
        assert len(steps(rec, "Coder")) == 2  # the fail edge went to the Coder
        assert not any("known flaky" in e.get("message", "") for e in h.events(n))
        await h.rt.stop()

    run(main())


def test_a_known_flaky_test_that_failed_long_ago_does_not_count(tmp_path):
    from test_phase6_runtime import failing, steps

    async def main():
        h = _local_harness(tmp_path, {"run-tests.sh": [failing("t.py::a"), "pass"]})
        flaky.record_flake(h.engine, "t.py::a", pr=1, head="abc", run_url="", source="retry",
                           now=datetime.now(timezone.utc) - timedelta(days=8))
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert steps(h.record(n), "Run tests (rerun after flake)") == []
        await h.rt.stop()

    run(main())


def test_a_rerun_that_fails_again_is_not_rerun_a_second_time(tmp_path):
    from test_phase6_runtime import failing, steps

    async def main():
        h = _local_harness(tmp_path, {"run-tests.sh": [failing("t.py::a"), failing("t.py::a"), "pass"]})
        _seed_flaky(h, "t.py::a")
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert len(steps(rec, "Run tests (rerun after flake)")) == 1  # one rerun per check per run
        assert steps(rec, "Run tests (rerun after flake)")[0].outcome == "fail"
        assert len(steps(rec, "Coder")) == 2  # today's path after the failed rerun
        assert [o["source"] for o in flaky.occurrences(flaky.get(h.engine, "t.py::a"))] == ["rerun"]
        await h.rt.stop()

    run(main())


def test_the_narrowed_rerun_command_does_not_leak_into_later_runs_of_the_check(tmp_path):
    from test_phase6_runtime import failing, steps

    async def main():
        h = _local_harness(tmp_path, {"run-tests.sh": [failing("t.py::a"), failing("t.py::a"), "pass"]})
        _seed_flaky(h, "t.py::a")
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert len(steps(rec, "Run tests (rerun after flake)")) == 1 and len(steps(rec, "Coder")) == 2
        calls = [c for c in h.checks.calls if c.script.name == "run-tests.sh"]
        assert len(calls) >= 3
        assert all("MIFAL_TEST_CMD" not in c.env for c in calls[2:])  # the check after the Coder runs the whole suite
        await h.rt.stop()

    run(main())


def test_the_question_after_a_failed_known_flaky_rerun_names_the_tests(tmp_path):
    from test_phase6_runtime import failing, make_result, steps

    async def main():
        h = _local_harness(tmp_path, {"run-tests.sh": [failing("t.py::a"), "env", "env"]})
        _seed_flaky(h, "t.py::a")
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        review = steps(rec, "Environment problem")
        assert review and "Known flaky tests" in review[0].review.diagnosis_md
        assert "`t.py::a`" in review[0].review.diagnosis_md
        await h.rt.stop()

    run(main())


def test_a_repair_flake_verdict_records_the_failing_tests(tmp_path):
    from test_phase6_runtime import make_result, steps
    from test_repair_flake_rerun import FLAKE

    async def main():
        env = make_result("env")
        env.failed_tests = ["t.py::slow"]
        h = _local_harness(tmp_path, {"run-tests.sh": [env, "pass"]}, responses=[FLAKE])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        occ = flaky.occurrences(flaky.get(h.engine, "t.py::slow"))
        assert sorted(o["source"] for o in occ) == ["check", "repair"]
        repair = steps(rec, "Repair Run tests")[0]
        assert next(o for o in occ if o["source"] == "repair")["step"] == repair.id
        await h.rt.stop()

    run(main())


def test_a_retry_in_the_junit_file_records_a_check_flake(tmp_path):
    from test_phase6_runtime import make_result, steps

    xml = ('<testsuite><testcase classname="tests.test_x" name="test_a"><failure message="x"/></testcase>'
           '<testcase classname="tests.test_x" name="test_a"/><testcase classname="tests.test_x" name="test_b"/></testsuite>')

    async def main():
        h = _local_harness(tmp_path, {"run-tests.sh": ["pass"]})
        original = h.checks.run

        async def run_and_report(req):
            (req.step_dir / "junit.xml").write_text(xml)
            return await original(req)

        h.checks.run = run_and_report  # type: ignore[method-assign]
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        assert [r.test_id for r in flaky.list_all(h.engine)] == ["tests/test_x.py::test_a"]
        occ = flaky.occurrences(flaky.get(h.engine, "tests/test_x.py::test_a"))
        assert occ[0]["source"] == "check" and occ[0]["run"] == f"{n}/1"
        await h.rt.stop()

    run(main())


def test_a_check_with_more_than_the_overload_limit_of_retries_records_no_flake_and_warns_once(tmp_path):
    """#2419: the guard reads the current step's JUnit file only; with more than `OVERLOAD_RETRIES` retried tests it is an
    environment problem, not 21 flakes."""
    n_tests = flaky.OVERLOAD_RETRIES + 11
    xml = "<testsuite>" + "".join(
        f'<testcase classname="tests.test_x" name="test_{i}"><failure message="x"/></testcase>'
        f'<testcase classname="tests.test_x" name="test_{i}"/>' for i in range(n_tests)) + "</testsuite>"

    async def main():
        h = _local_harness(tmp_path, {"run-tests.sh": ["pass"]})
        original = h.checks.run

        async def run_and_report(req):
            (req.step_dir / "junit.xml").write_text(xml)
            return await original(req)

        h.checks.run = run_and_report  # type: ignore[method-assign]
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        assert flaky.list_all(h.engine) == []
        said = [e for e in h.events(n) if e["type"] == "warning" and e["message"].startswith("Ignored")]
        assert len(said) == 1 and f"Ignored {n_tests} flaky tests" in said[0]["message"]
        await h.rt.stop()

    run(main())


def test_a_quarantined_test_is_not_a_known_flaky_test(tmp_path):
    from test_phase6_runtime import failing, steps

    async def main():
        h = _local_harness(tmp_path, {"run-tests.sh": [failing("t.py::a"), "pass"]})
        _seed_flaky(h, "t.py::a")
        flaky.quarantine(h.engine, "t.py::a")
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert steps(h.record(n), "Run tests (rerun after flake)") == []
        await h.rt.stop()

    run(main())


# ---- a really red base, once (#383) -----------------------------------------------------------------------------


def test_runs_on_a_really_red_base_pass_as_preexisting_and_open_one_ticket(tmp_path):
    from test_phase6_runtime import EIFO, StubBaseline, failing, steps

    from mifal import base_red

    class RedBase(StubBaseline):
        def red_ids(self, sha):
            return ["t.py::a"]

    async def main():
        # the base result carries words of an environment problem in its output; the named failing test wins
        base = failing("t.py::a")
        base.details["output_tail"] += "\n" + EIFO
        h = _local_harness(tmp_path, {"run-tests.sh": [failing("t.py::a")]}, baseline=RedBase(base))
        await h.rt.start()
        numbers = [h.issue(f"Fix {i}") for i in range(5)]
        await h.run_to_idle()
        for n in numbers:
            rec = h.record(n)
            assert rec.status == "succeeded", (n, rec.error)
            (tests,) = steps(rec, "Run tests")
            assert tests.outcome == "pass" and tests.failure_category == "preexisting" and tests.base_failed_tests == ["t.py::a"]
            assert not any(x.node_type in ("repair", "review") and x.failure_category == "environment" for x in rec.steps)
            assert not any(x.node_type == "repair" for x in rec.steps)
        titles = [i.title for i in h.gh.list_open_issues() if i.title.startswith("main is red")]
        assert len(titles) == 1 and "a" in titles[0]
        assert base_red.ticket_for(h.engine, ["t.py::a"])
        await h.rt.stop()

    run(main())


def test_a_red_base_shows_one_attention_item(tmp_path):
    from types import SimpleNamespace

    from mifal import attention, base_red
    from mifal.db import create_tables, make_engine

    engine = make_engine(tmp_path / "a.sqlite")
    create_tables(engine)
    ctx = SimpleNamespace(id="r", engine=engine)
    assert attention._base_red_items(ctx, "r") == []
    assert base_red.store(engine, "abc1234", ["t.py::a"])
    (item,) = attention._base_red_items(ctx, "r")
    assert item.kind == "base_red" and "abc1234" in item.summary
    assert item.title == "Fix for red main" and "main is red" not in item.title  # not the paused row's title
    assert base_red.store(engine, "abc1234", []) and attention._base_red_items(ctx, "r") == []


def test_a_red_base_whose_ticket_was_closed_is_no_longer_current(tmp_path):
    """#425: the fix merged and the ticket closed; the stored commit must not keep the inbox item (or tell the board
    manager that main is red) until five newer red commits push it out."""
    from types import SimpleNamespace

    from sqlmodel import Session

    from mifal import attention, base_red
    from mifal.db import IssueRow, create_tables, make_engine

    engine = make_engine(tmp_path / "c.sqlite")
    create_tables(engine)
    ids = ["t.py::a"]
    base_red.store(engine, "abc1234", ids)
    data = base_red._load(engine)
    data["tickets"][base_red.key_of(ids)] = 425
    base_red._save(engine, data)
    with Session(engine) as s:
        s.add(IssueRow(number=425, state="open"))
        s.commit()
    assert base_red.current(engine) == ("abc1234", ids)
    with Session(engine) as s:
        row = s.get(IssueRow, 425)
        row.state = "closed"
        s.add(row)
        s.commit()
    assert base_red.current(engine) is None
    assert attention._base_red_items(SimpleNamespace(id="r", engine=engine), "r") == []


def test_a_red_base_ticket_is_opened_again_when_it_was_closed(tmp_path):
    from types import SimpleNamespace

    from mifal import base_red
    from mifal.db import create_tables, make_engine

    engine = make_engine(tmp_path / "db.sqlite")
    create_tables(engine)
    opened = []

    class Hub:
        open = []

        def list_open_issues(self):
            return list(self.open)

        def create_issue(self, title, body, labels):
            issue = SimpleNamespace(number=len(opened) + 10, title=title, body=body)
            opened.append(issue)
            self.open.append(issue)
            return issue

    hub = Hub()
    ids = ["t.py::a"]
    assert run(base_red.report(engine, hub, None, "abc1234", ids)) == 10
    assert run(base_red.report(engine, hub, None, "abc1234", ids)) == 10 and len(opened) == 1  # still open: reused
    hub.open.clear()  # a person closed it, and the same tests fail on a newer commit
    assert run(base_red.report(engine, hub, None, "def5678", ids)) == 11 and len(opened) == 2


def test_the_baseline_callbacks_start_their_side_jobs(tmp_path, monkeypatch):
    """The baseline service calls `_base_red` and `_base_flakes` when a base run ends. Their side jobs (the "main is
    red" report, the flake fix tickets) once crashed with a TypeError because `Runtime` had two `_spawn` methods."""
    from mifal import base_red

    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        reported: list[tuple[str, list[str]]] = []
        flaked: list[list[str]] = []

        async def report(engine, hub, runtime, sha, ids):
            reported.append((sha, ids))

        async def open_flake_tickets(ids):
            flaked.append(ids)

        monkeypatch.setattr(base_red, "report", report)
        monkeypatch.setattr(h.rt, "open_flake_tickets", open_flake_tickets)
        h.rt._base_red("abc1234", ["t.py::a"])
        h.rt._base_flakes("abc1234", ["t.py::b"])
        await asyncio.gather(*list(h.rt._background))
        assert reported == [("abc1234", ["t.py::a"])]
        assert flaked == [["t.py::b"]]
        assert base_red.ids_for(h.engine, "abc1234") == ["t.py::a"]
        await h.rt.stop()

    run(main())


def test_a_trigger_label_taken_off_by_the_run_start_does_not_cancel_the_run(tmp_path):
    """#516: `_apply_labels(on_start)` drops `mifal:ready` on GitHub before the run is marked started; a sync pass in
    that window saw the label gone and cancelled the run as a request to unqueue."""

    async def main():
        h = Harness(tmp_path)
        n = h.issue()
        record = h.rt.create_run("issue", str(n), h.gh.get_issue(n), workflow_id="default")
        key = (record.ticket, record.seq)
        reconciler = h.rt._syncer._labels
        # a run that has a task is starting: the removed label is its own doing
        h.rt._run_tasks[key] = asyncio.get_running_loop().create_future()  # type: ignore[assignment]
        try:
            assert await reconciler._trigger_removed(n) is False
        finally:
            del h.rt._run_tasks[key]
        assert h.record(n).status == "queued"
        # a queued run that nothing launched is still unqueued by a person taking the label off
        assert await reconciler._trigger_removed(n) is True
        assert h.record(n).status == "cancelled"

    run(main())


# ---- the registry cleanup and the dormant sweep (#614) ----------------------------------------------------------


def test_the_tick_cleans_the_registry_once_and_retires_dormant_tests_once_a_day(tmp_path):
    from mifal.runtime.engine import FLAKY_CLEANED
    from mifal.settings import get_setting

    async def main():
        h = Harness(tmp_path)
        incident = flaky.INCIDENT_START + timedelta(hours=2)
        flaky.record_flake(h.engine, "t.py::false", pr=None, head="b1", run_url="", source="base", now=incident)
        flaky.record_flake(h.engine, "t.py::np", pr=None, head="r1", run_url="", source="retry", now=incident)
        n = h.issue("dropped")
        h.gh.close_issue(n, None, "not_planned")
        flaky.set_fix_ticket(h.engine, "t.py::np", n)
        flaky.record_flake(h.engine, "t.py::quiet", pr=None, head="r1", run_url="", source="retry",
                           now=datetime.now(timezone.utc) - timedelta(days=9))

        await h.rt.flaky_tick()
        assert flaky.get(h.engine, "t.py::false") is None
        assert flaky.get(h.engine, "t.py::np").fix_ticket is None
        assert flaky.get(h.engine, "t.py::quiet").state == "dormant"
        assert get_setting(h.engine, FLAKY_CLEANED)

        # a later flake of the dormant test wakes it; the same-day tick leaves it alone, the cleanup does not run again
        flaky.record_flake(h.engine, "t.py::quiet", pr=None, head="r2", run_url="", source="retry",
                           now=datetime.now(timezone.utc) - timedelta(days=8))
        flaky.record_flake(h.engine, "t.py::false2", pr=None, head="b1", run_url="", source="base", now=incident)
        await h.rt.flaky_tick()
        assert flaky.get(h.engine, "t.py::quiet").state == "active"  # the sweep ran less than a day ago
        assert flaky.get(h.engine, "t.py::false2") is not None  # the cleanup ran once only

    run(main())


def test_the_726_cleanup_removes_the_leftover_base_burst_once(tmp_path):
    from mifal.runtime.engine import FLAKY_CLEANED_726
    from mifal.settings import get_setting

    async def main():
        h = Harness(tmp_path)
        burst = datetime(2026, 12, 7, 16, 0, tzinfo=timezone.utc)  # before the #614 window, no failure text
        for i in range(30):
            flaky.record_flake(h.engine, f"t.py::b{i}", pr=None, head="b1", run_url="", source="base", now=burst)
        flaky.record_flake(h.engine, "t.py::real", pr=None, head="r1", run_url="", source="retry", now=burst, excerpt="E boom")
        flaky.record_flake(h.engine, "t.py::real", pr=None, head="b1", run_url="", source="base", now=burst)

        await h.rt.flaky_tick()
        assert get_setting(h.engine, FLAKY_CLEANED_726)
        assert [r.test_id for r in flaky.list_all(h.engine)] == ["t.py::real"]
        real = flaky.get(h.engine, "t.py::real")
        assert len(flaky.occurrences(real)) == 1 and real.count == 1
        before = [(r.test_id, r.count, r.occurrences_json) for r in flaky.list_all(h.engine)]
        again = await asyncio.to_thread(
            flaky.cleanup_base_incident, h.engine, lambda _n: False,
            windows=((flaky.INCIDENT_726_START, flaky.INCIDENT_726_END),), recompute=True)
        assert again["occurrences_removed"] == 0 and again["rows_deleted"] == 0
        assert [(r.test_id, r.count, r.occurrences_json) for r in flaky.list_all(h.engine)] == before

    run(main())


def test_a_timeout_flake_is_tagged_load_when_three_runs_execute_checks(tmp_path):
    xml = ('<testsuite><testcase classname="tests.test_x" name="test_a"><failure message="TimeoutError: did not become idle"/>'
           '</testcase><testcase classname="tests.test_x" name="test_a"/></testsuite>')

    async def one(sub, others):
        h = _local_harness(tmp_path / sub, {"run-tests.sh": ["pass"]})
        original = h.checks.run

        async def run_and_report(req):
            (req.step_dir / "junit.xml").write_text(xml)
            return await original(req)

        h.checks.run = run_and_report  # type: ignore[method-assign]
        h.rt.checking_runs = lambda: set(others)  # type: ignore[method-assign]
        await h.rt.start()
        h.issue()
        await h.run_to_idle()
        occ = flaky.occurrences(flaky.get(h.engine, "tests/test_x.py::test_a"))
        row = flaky.get(h.engine, "tests/test_x.py::test_a")
        await h.rt.stop()
        return occ, row

    occ, row = run(one("busy", {"90/1", "91/1"}))  # two others + this run = 3
    assert len(occ) == 1 and occ[0]["load"] is True and "TimeoutError" in occ[0]["excerpt"]
    assert row.count == 0 and not flaky.fix_ticket_due(row)
    occ, row = run(one("quiet", {"90/1"}))
    assert len(occ) == 1 and not occ[0].get("load") and row.count == 1


def test_the_red_base_item_names_its_ticket_and_links_to_it(tmp_path):
    from types import SimpleNamespace

    from mifal import attention, base_red
    from mifal.db import create_tables, make_engine

    engine = make_engine(tmp_path / "b.sqlite")
    create_tables(engine)
    assert base_red.store(engine, "abc1234", ["t.py::a"])
    data = base_red._load(engine)
    data["tickets"][base_red.key_of(["t.py::a"])] = 42
    base_red._save(engine, data)
    (item,) = attention._base_red_items(SimpleNamespace(id="r", engine=engine), "r")
    assert item.issue_number == 42 and item.title == "Fix ticket #42 for red main" and item.link == "/r/r?issue=42"
    assert "Ticket #42 is open" in item.summary and "runs go on" not in item.summary
