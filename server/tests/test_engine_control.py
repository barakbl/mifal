from __future__ import annotations

import asyncio

import pytest
from engine_stubs import Harness, ScriptedChecks, slow, wait_for
from sqlmodel import Session

from mifal.db import IssueRow
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.schemas import MoveIssueRequest


def run(coro):
    return asyncio.run(coro)


def safe_record(h: Harness, n: int):
    try:
        return h.record(n)
    except (FileNotFoundError, IndexError):
        return None


def step_running(h: Harness, n: int, name: str):
    def pred():
        try:
            rec = h.record(n)
        except (FileNotFoundError, IndexError):
            return None
        return next((s for s in rec.steps if s.node_name == name and s.status == "running"), None)

    return pred


def test_cancel_mid_step(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 5)])
        await h.rt.start()
        n = h.issue()
        await h.rt.sync_now()
        await wait_for(step_running(h, n, "Coder"))
        summary = await h.rt.cancel_issue(n)
        assert summary.status == "cancelled" and summary.error.reason == "cancelled"
        rec = h.record(n)
        assert rec.status == "cancelled" and rec.error.reason == "cancelled" and rec.error.step == "04-coder"
        assert rec.steps[-1].status == "cancelled" and rec.active == []
        assert set(h.labels(n)) == {"mifal:failed"}
        assert "cancelled" in h.gh.comment_bodies(n)[0]
        await h.rt.run_until_idle(5)
        with pytest.raises(LookupError):
            await h.rt.cancel_issue(n)
        await h.rt.stop()

    run(main())


def test_cancel_via_flag_file(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 5)])
        await h.rt.start()
        n = h.issue()
        await h.rt.sync_now()
        await wait_for(step_running(h, n, "Coder"))
        h.paths.cancel_flag(str(n), 1).write_text("x")
        await h.rt.run_until_idle(10)
        assert h.record(n).status == "cancelled"
        await h.rt.stop()

    run(main())


def test_pause_blocks_start_and_parks_at_step_boundary(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Planner", 0.4)])
        await h.rt.start()
        await h.rt.pause()
        assert h.rt.status().state == "paused"
        n = h.issue()
        await h.rt.sync_now()
        await wait_for(lambda: safe_record(h, n) is not None and h.rt.status().queued == 1)
        assert h.record(n).status == "queued" and h.rt.status().queued == 1
        await h.rt.resume()
        await wait_for(step_running(h, n, "Planner"))
        await h.rt.pause()

        def parked():  # planner finished; the run waits at the boundary
            rec = safe_record(h, n)
            if rec is None or rec.status != "running" or len(rec.steps) != 2:
                return None
            return rec.steps[1].status == "succeeded" and rec.frontier and rec.frontier[0].node_id == "n_net_first"

        def describe():
            rec = safe_record(h, n)
            return "no record" if rec is None else f"{rec.status} {[(s.node_name, s.status) for s in rec.steps]} {rec.frontier}"

        await wait_for(parked, describe=describe)
        rec = h.record(n)
        assert rec.status == "running" and [s.node_name for s in rec.steps] == ["Start", "Planner"]
        assert rec.steps[1].status == "succeeded" and rec.frontier and rec.frontier[0].node_id == "n_net_first"
        await h.rt.resume()
        await h.rt.run_until_idle(20)
        assert h.record(n).status == "succeeded"
        assert h.rt.status().state == "running"
        await h.rt.stop()

    run(main())


def test_concurrency_cap(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Planner", 0.3)], runtime_settings={"max_concurrent": 2})
        await h.rt.start()
        nums = [h.issue(f"issue {i}") for i in range(4)]
        await h.rt.sync_now()
        peak = 0
        while h.rt.index.active() or h.rt._run_tasks:
            peak = max(peak, len(h.rt._run_tasks), h.rt.index.counts()[0])
            await asyncio.sleep(0.01)
        assert peak == 2
        assert [h.record(n).error for n in nums] == [None] * 4
        await h.rt.stop()

    run(main())


def test_ready_order_by_queue_pos(tmp_path):
    async def main():
        h = Harness(tmp_path, runtime_settings={"max_concurrent": 1})
        await h.rt.start()
        await h.rt.pause()
        a, b, c = h.issue("a"), h.issue("b"), h.issue("c")
        await h.rt.sync_now()
        with Session(h.engine) as s:
            for number, pos in ((c, 1.0), (a, 2.0), (b, 3.0)):
                row = s.get(IssueRow, number)
                row.queue_pos = pos
                s.add(row)
            s.commit()
        await h.rt.resume()
        await h.rt.run_until_idle(60)
        started = sorted((h.record(n).started_at, n) for n in (a, b, c))
        assert [n for _, n in started] == [c, a, b]
        await h.rt.stop()

    run(main())


def test_move_issue_ready_orders_and_queues(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        await h.rt.pause()
        a, b, c = (h.issue(t, labels=()) for t in "abc")
        await h.rt.sync_now()
        await h.rt.move_issue(a, MoveIssueRequest(to="ready", workflow="default"))
        await h.rt.move_issue(b, MoveIssueRequest(to="ready", workflow="default"))
        await h.rt.move_issue(c, MoveIssueRequest(to="ready", workflow="default", before=a))
        assert "mifal:ready" in h.labels(c)
        assert h.record(c).status == "queued"
        with Session(h.engine) as s:
            pos = {n: s.get(IssueRow, n).queue_pos for n in (a, b, c)}
        assert pos[c] < pos[a] < pos[b]
        await h.rt.resume()
        await h.rt.run_until_idle(60)
        assert all(h.record(n).status == "succeeded" for n in (a, b, c))
        await h.rt.stop()

    run(main())


def test_move_issue_backlog_cancels_run(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 5)])
        await h.rt.start()
        n = h.issue()
        await h.rt.sync_now()
        await wait_for(step_running(h, n, "Coder"))
        await h.rt.move_issue(n, MoveIssueRequest(to="backlog"))
        assert h.record(n).status == "cancelled"
        assert h.labels(n) == []
        with Session(h.engine) as s:
            row = s.get(IssueRow, n)
            assert row.queue_pos is None and row.ready_since is None and "mifal:failed" not in row.labels_json
        await h.rt.stop()

    run(main())


def test_crash_recovery_resumes_interrupted_step(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 5)])
        await h.rt.start()
        n = h.issue()
        await h.rt.sync_now()
        await wait_for(step_running(h, n, "Coder"))
        await h.rt.stop()  # graceful stop: the run is marked interrupted and resumes on the next start
        rec = h.record(n)
        assert rec.status == "interrupted" and rec.steps[-1].status == "interrupted"
        assert rec.frontier[0].node_id == rec.steps[-1].node_id and rec.steps[-1].duration_ms is not None
        assert h.rt.index.list(ticket=str(n))[0].status == "interrupted"

        h.ports.agents = FakeAgentRunner(None)  # the restarted process is fast
        rt2 = h.make_runtime()
        await rt2.start()
        await rt2.run_until_idle(30)
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        coders = [s for s in rec.steps if s.node_name == "Coder"]
        assert [c.status for c in coders] == ["interrupted", "succeeded"] and coders[1].attempt == 1
        assert any(e["type"] == "run.resumed" for e in h.events(n))
        assert len(h.gh.state.prs) == 1
        await rt2.stop()

    run(main())


def test_retry_from_scratch(tmp_path):
    async def main():
        h = Harness(tmp_path, checks=ScriptedChecks({"run-tests.sh": ["fail"]}))
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "failed"
        h.checks.results = {}
        summary = await h.rt.retry_issue(n, "scratch")
        assert summary.seq == 2 and summary.status == "queued"
        await h.rt.run_until_idle(30)
        rec = h.record(n)
        assert rec.seq == 2 and rec.status == "succeeded" and rec.resume_of is None
        assert rec.steps[0].node_name == "Start" and len(h.gh.state.prs) == 1
        assert set(h.labels(n)) == {"mifal:done"}
        with pytest.raises(ValueError):
            await h.rt.retry_issue(n, "scratch")  # latest run succeeded
        with pytest.raises(LookupError):
            await h.rt.retry_issue(9999, "scratch")
        await h.rt.stop()

    run(main())


def test_retry_resume_copies_finished_steps(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[{"match": {"node": "UX review"}, "error": "boom"}])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        old = h.record(n)
        assert old.status == "failed" and old.error.reason == "step_error"
        failed_id = old.error.step
        assert failed_id.endswith("ux-review")

        h.ports.agents = FakeAgentRunner(None)
        summary = await h.rt.retry_issue(n, "resume")
        assert summary.seq == 2
        await h.rt.run_until_idle(30)
        new = h.record(n)
        assert new.status == "succeeded", new.error
        assert new.resume_of.seq == 1 and new.resume_of.from_step == failed_id
        assert [s.node_name for s in new.steps[:6]] == ["Start", "Planner", "Net first", "Coder", "Lint", "Typecheck"]
        assert [s.commit for s in new.steps[:4]] == [s.commit for s in old.steps[:4]]
        assert (h.paths.step_dir(str(n), 2, new.steps[1].id) / "output.md").is_file()
        assert len([s for s in new.steps if s.node_name == "Planner"]) == 1  # not re-run
        assert len([s for s in new.steps if s.node_type == "join"]) == 1
        assert len(h.gh.state.prs) == 1
        # tokens add up like cost: the copied steps are carried over, then the new steps are added
        assert new.tokens.input == sum(s.tokens.input for s in new.steps) > 0
        assert new.tokens.output == sum(s.tokens.output for s in new.steps)
        assert new.cost_usd == pytest.approx(sum(s.cost_usd for s in new.steps))
        await h.rt.stop()

    run(main())


def test_retry_can_resume_an_earlier_run(tmp_path):
    """A messy latest run (the old resume fan-out) can be skipped: resume a clean earlier one instead."""

    async def main():
        h = Harness(tmp_path, responses=[{"match": {"node": "UX review"}, "error": "boom"}])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        await h.rt.retry_issue(n, "resume")
        await h.rt.run_until_idle(30)
        assert h.record(n).seq == 2 and h.record(n).status == "failed"

        with pytest.raises(ValueError, match="Only a resume"):
            await h.rt.retry_issue(n, "scratch", from_seq=1)
        with pytest.raises(LookupError, match="no run 9"):
            await h.rt.retry_issue(n, "resume", from_seq=9)

        h.ports.agents = FakeAgentRunner(None)
        summary = await h.rt.retry_issue(n, "resume", from_seq=1)
        assert summary.seq == 3
        await h.rt.run_until_idle(30)
        new = h.record(n)
        assert new.status == "succeeded", new.error
        assert new.resume_of.seq == 1
        assert len([s for s in new.steps if s.node_name == "Planner"]) == 1  # copied from run 1, not re-run
        await h.rt.stop()

    run(main())


def test_cancel_queued_run_while_paused(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        await h.rt.pause()
        n = h.issue()
        await h.rt.sync_now()
        assert h.record(n).status == "queued"
        summary = await h.rt.cancel_issue(n)
        assert summary.status == "cancelled" and summary.error.reason == "cancelled"
        assert set(h.labels(n)) == {"mifal:failed"}
        await h.rt.sync_now()
        assert h.paths.list_seqs(str(n)) == [1]  # not requeued: the trigger label was removed
        await h.rt.stop()

    run(main())


def test_cancel_queued_run_is_not_requeued_by_a_sync_during_the_relabel(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        await h.rt.pause()
        n = h.issue()
        await h.rt.sync_now()
        assert h.record(n).status == "queued"
        loop = asyncio.get_running_loop()
        real = h.gh.remove_labels

        def remove_labels(number, labels):
            # a sync pass runs on the loop while the trigger label is still on the issue
            asyncio.run_coroutine_threadsafe(h.rt.sync_now(), loop).result(timeout=30)
            real(number, labels)

        h.gh.remove_labels = remove_labels
        await h.rt.cancel_issue(n)
        h.gh.remove_labels = real
        await h.rt.sync_now()
        assert h.paths.list_seqs(str(n)) == [1]
        assert set(h.labels(n)) == {"mifal:failed"}
        await h.rt.stop()

    run(main())


def test_scratch_retry_marks_reset_and_check_timeout_is_limit(tmp_path):
    from mifal.schemas import CheckRunResult

    class TimingOut(ScriptedChecks):
        async def run(self, req):
            result = await super().run(req)
            if req.script.name == "run-tests.sh":
                return CheckRunResult(status="fail", summary="timed out after 5s", error="timeout after 5s")
            return result

    async def main():
        h = Harness(tmp_path, checks=TimingOut())
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        t = next(s for s in rec.steps if s.node_name == "Run tests")
        assert t.outcome == "fail" and t.error.reason == "limit:check_timeout"
        assert any(e["type"] == "limit.hit" for e in h.events(n))
        await h.rt.retry_issue(n, "scratch")
        created = [e for e in h.events(n, 2) if e["type"] == "run.created"][0]
        assert created["data"]["reset"] is True
        await h.rt.stop()

    run(main())


def test_status_shows_github_numbers(tmp_path):
    h = Harness(tmp_path)
    assert h.rt.status().github_calls_1h is None  # the fake GitHub does not measure

    class Stats:
        def transport_stats(self):
            return {"calls_1h": 8, "not_modified_1h": 6, "remaining": 4900, "limit": 5000, "reset": None}

    h.rt.ports.github = Stats()
    st = h.rt.status()
    assert (st.github_calls_1h, st.github_not_modified_pct, st.github_remaining) == (8, 75, 4900)
