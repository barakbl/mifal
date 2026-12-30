"""Phase 5 runtime: planner routing, research swarm, User review (docs/research-review.md). Fakes only."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from engine_stubs import Harness, wait_for

from mifal.schemas import AnswerReviewRequest, CloseReviewRequest, FeedbackRef



PAD = "\n\n" + "Detail of the plan. " * 20  # plans under 300 chars are stubs

def run(coro):
    return asyncio.run(coro)


def planner_rule(**structured: Any) -> dict[str, Any]:
    base = {"plan_md": "## Plan\n\nDo it." + PAD, "risk": {"level": "low", "note": ""}, "next": "code"}
    return {"match": {"role": "planner"}, "structured": {**base, **structured}}


def steps(rec, name):
    return [s for s in rec.steps if s.node_name == name]


def research_then_code() -> list[dict[str, Any]]:
    """Planner asks for research in its first round only (the findings are in the brief afterwards)."""
    return [
        {"match": {"role": "planner", "attempt": 1}, "structured": {
            "plan_md": "## First plan" + PAD, "risk": {"level": "medium", "note": "unknown API"}, "next": "research",
            "research_questions": ["What is X?", "What is Y?", "What is Z?"]}},
        planner_rule(plan_md="## Final plan" + PAD, risk={"level": "low", "note": ""}),
    ]


def test_planner_routes_to_research_and_back(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=research_then_code())
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        planners = steps(rec, "Planner")
        assert [p.outcome for p in planners] == ["research", "done"]
        assert planners[0].risk.level == "medium" and planners[1].risk.level == "low" and rec.risk.level == "low"
        d = h.paths.step_dir(str(n), 1, planners[0].id)
        assert json.loads((d / "planner.json").read_text())["next"] == "research"
        assert (d / "output.md").read_text().startswith("## First plan") and planners[0].files.planner == "planner.json"
        research = steps(rec, "Research")[0]
        assert research.status == "succeeded" and research.role == "researcher" and research.effort == "high"
        assert research.summary.startswith("3 of 3 answered")
        assert [a.status for a in research.agents] == ["succeeded"] * 3 and research.agents[0].dir == "agents/01"
        rdir = h.paths.step_dir(str(n), 1, research.id)
        for i in (1, 2, 3):
            assert (rdir / "agents" / f"{i:02d}" / "prompt.md").is_file()
            assert (rdir / "agents" / f"{i:02d}" / "trace.jsonl").is_file()
            assert (rdir / "agents" / f"{i:02d}" / "output.md").is_file()
        items = json.loads((rdir / "research.json").read_text())
        assert [i["question"] for i in items] == ["What is X?", "What is Y?", "What is Z?"]
        assert abs(research.cost_usd - sum(a.cost_usd for a in research.agents)) < 1e-9 and research.cost_usd > 0
        # the findings reached the second planner
        prompt = (h.paths.step_dir(str(n), 1, planners[1].id) / "prompt.md").read_text()
        assert "What is X?" in prompt
        # risk labels stay on the issue after the run, only the latest one
        assert "mifal:risk:low" in h.gh.labels_of(n) and "mifal:risk:medium" not in h.gh.labels_of(n)
        await h.rt.stop()

    run(main())


def test_research_partial_failure_and_all_fail(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[
            {"match": {"node": "Research #2"}, "error": "boom"},
            *research_then_code(),
        ])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        research = steps(rec, "Research")[0]
        assert [a.status for a in research.agents] == ["succeeded", "failed", "succeeded"]
        assert research.agents[1].error == "boom" and research.summary.startswith("2 of 3 answered")
        items = json.loads((h.paths.step_dir(str(n), 1, research.id) / "research.json").read_text())
        assert items[1]["finding"] is None and items[0]["finding"]["answer_md"]
        await h.rt.stop()

        h2 = Harness(tmp_path / "b", responses=[
            {"match": {"role": "researcher"}, "error": "boom"},
            *research_then_code(),
        ])
        await h2.rt.start()
        n = h2.issue()
        await h2.run_to_idle()
        rec = h2.record(n)
        assert rec.status == "failed" and rec.error.reason == "step_error"
        assert rec.error.message == "All research agents failed"
        assert steps(rec, "Research")[0].status == "failed"
        await h2.rt.stop()

    run(main())


def test_max_rounds_exhaustion_removes_research_option(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[
            {"match": {"role": "planner"}, "structured": {
                "plan_md": "## Plan" + PAD, "risk": {"level": "low", "note": ""}, "next": "research",
                "research_questions": ["Only one?"]}},
        ])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        # max_rounds = 2: two research rounds, then the third planner may only code (research downgraded to code)
        assert len(steps(rec, "Research")) == 2
        planners = steps(rec, "Planner")
        assert [p.outcome for p in planners] == ["research", "research", "done"]
        assert any("research" in e["message"].lower() and e["type"] == "info" for e in h.events(n))
        await h.rt.stop()

    run(main())


def test_effort_and_denied_tools_reach_the_agent(tmp_path):
    async def main():
        h = Harness(tmp_path, runtime_settings={"default_effort": "low"})
        seen: list[Any] = []
        inner = h.agents

        class Spy:
            async def run(self, req, on_trace):
                seen.append(req)
                return await inner.run(req, on_trace)

        h.ports.agents = Spy()  # type: ignore[assignment]
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        planner = next(r for r in seen if r.role == "planner")
        assert planner.effort == "low" and planner.disallowed_tools is not None
        assert steps(rec, "Planner")[0].effort == "low"
        await h.rt.stop()

        h2 = Harness(tmp_path / "b", responses=research_then_code())
        seen2: list[Any] = []
        inner2 = h2.agents

        class Spy2:
            async def run(self, req, on_trace):
                seen2.append(req)
                return await inner2.run(req, on_trace)

        h2.ports.agents = Spy2()  # type: ignore[assignment]
        await h2.rt.start()
        n = h2.issue()
        await h2.run_to_idle()
        researchers = [r for r in seen2 if r.role == "researcher"]
        assert len(researchers) == 3
        assert all(r.effort == "high" and r.output_schema and "WebSearch" in r.tools for r in researchers)
        assert all("WebSearch" not in (r.disallowed_tools or []) for r in researchers)
        assert {r.node_name for r in researchers} == {"Research #1", "Research #2", "Research #3"}
        assert all("agents" in str(r.step_dir) for r in researchers)
        await h2.rt.stop()

    run(main())


def ask_rules() -> list[dict[str, Any]]:
    return [
        {"match": {"role": "planner", "attempt": 1}, "structured": {
            "plan_md": "## Need input" + PAD, "risk": {"level": "high", "note": "unclear"}, "next": "ask",
            "questions": ["Which date format?", "Which timezone?"]}},
        planner_rule(plan_md="## Plan with answers" + PAD),
    ]


def test_ask_waits_frees_slot_and_answer_continues(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[
            {**planner_rule(), "match": {"role": "planner", "ticket": "2"}}, *ask_rules()
        ], runtime_settings={"max_concurrent": 1}, autonomy=2)
        await h.rt.start()
        n = h.issue("Pick a format")
        await h.rt.sync_now()
        rec = await wait_for(lambda: (r := h.record(n)).status == "waiting" and r)
        assert rec.waiting_step and rec.risk.level == "high"
        step = next(s for s in rec.steps if s.status == "waiting")
        assert step.node_name == "Planner questions" and step.review.kind == "questions"
        assert step.review.questions == ["Which date format?", "Which timezone?"] and step.review.comment_id
        d = h.paths.step_dir(str(n), 1, step.id)
        assert "Which date format?" in (d / "output.md").read_text() and (d / "review.json").is_file()
        assert "mifal:needs-input" in h.labels(n)
        comments = h.gh.comment_bodies(n)
        assert any(f"<!-- mifal:review {n}/1/{step.id} -->" in c for c in comments)
        assert rec.finished_at is None and not any(e["type"] == "run.finished" for e in h.events(n))
        assert "run.waiting" in [e["type"] for e in h.events(n)]
        # waiting runs hold no slot: a second issue (max_concurrent 1) runs to completion meanwhile
        assert h.rt.index.active() == [] and h.rt.status().running == 0
        m = h.issue("Another one")
        await h.rt.sync_now()
        await wait_for(lambda: h.paths.list_seqs(str(m)) and h.record(m).status == "succeeded", timeout=30)
        await wait_for(lambda: h.record(m).status == "succeeded", timeout=30)
        assert h.record(n).status == "waiting"
        # empty answers are refused, a wrong issue is not waiting
        try:
            await h.rt.answer_review(n, AnswerReviewRequest(answers=["", " "], note=" "))
            raise AssertionError("expected ValueError")
        except ValueError:
            pass
        from mifal.runtime.engine import NotWaiting
        try:
            await h.rt.answer_review(m, AnswerReviewRequest(note="x"))
            raise AssertionError("expected NotWaiting")
        except NotWaiting:
            pass
        summary = await h.rt.answer_review(n, AnswerReviewRequest(answers=["ISO 8601", "UTC"]))
        assert summary.status == "queued"
        await wait_for(lambda: h.record(n).status == "succeeded", timeout=30)
        rec = h.record(n)
        waited = next(s for s in rec.steps if s.node_name == "Planner questions")
        assert waited.status == "succeeded" and waited.outcome == "answered" and waited.summary == "Answered in mifal"
        assert waited.review.answers == ["ISO 8601", "UTC"] and rec.waiting_step is None
        assert [p.outcome for p in steps(rec, "Planner")] == ["ask", "done"]
        assert "ISO 8601" in (h.paths.step_dir(str(n), 1, steps(rec, "Planner")[1].id) / "prompt.md").read_text()
        assert "mifal:needs-input" not in h.labels(n) and rec.pr
        types = [e["type"] for e in h.events(n)]
        assert "review.answered" in types and "run.continued" in types and types.count("run.started") == 1
        await h.rt.stop()

    run(main())


def test_github_reply_answers(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=ask_rules(), autonomy=2)
        await h.rt.start()
        n = h.issue("Pick a format")
        await h.rt.sync_now()
        await wait_for(lambda: h.record(n).status == "waiting")
        await h.rt.sync_now()  # nothing new: still waiting
        assert h.record(n).status == "waiting"
        h.gh.add_comment(n, "<!-- mifal:other -->ignored", author="octocat")
        h.gh.add_comment(n, "Use ISO dates please.", author="alice")
        h.gh.add_comment(n, "And UTC.", author="bob")
        await h.rt.sync_now()
        await wait_for(lambda: h.record(n).status == "succeeded", timeout=30)
        rec = h.record(n)
        review = next(s for s in rec.steps if s.node_name == "Planner questions").review
        assert review.answer_source == "github" and review.answered_by == "alice"
        assert review.note == "Use ISO dates please.\n\nAnd UTC."
        assert next(s for s in rec.steps if s.node_name == "Planner questions").summary == "Answered by @alice"
        await h.rt.stop()

    run(main())


def test_close_nothing_to_do(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=ask_rules(), autonomy=2)
        await h.rt.start()
        n = h.issue("Pick a format")
        await h.rt.sync_now()
        await wait_for(lambda: h.record(n).status == "waiting")
        summary = await h.rt.close_review(n, CloseReviewRequest(note="Already done upstream"))
        assert summary.status == "succeeded"
        rec = h.record(n)
        step = next(s for s in rec.steps if s.node_name == "Planner questions")
        assert step.status == "succeeded" and step.outcome is None and step.summary == "Closed: nothing to do"
        assert step.review.closed and rec.pr is None and rec.waiting_step is None and rec.finished_at
        issue = h.gh.get_issue(n)
        assert issue.state == "closed" and any("Already done upstream" in c.body for c in issue.comments)
        assert "mifal:needs-input" not in h.labels(n) and "mifal:done" in h.labels(n)
        assert not [x for x in h.gh.labels_of(n) if x.startswith("mifal:wf:")]
        assert "run.finished" in [e["type"] for e in h.events(n)]
        await h.rt.sync_now()
        assert h.record(n).status == "succeeded" and len(h.paths.list_seqs(str(n))) == 1
        await h.rt.stop()

    run(main())


def test_return_to_backlog_cancels_waiting_run(tmp_path):
    async def main():
        from mifal.schemas import MoveIssueRequest

        h = Harness(tmp_path, responses=ask_rules(), autonomy=2)
        await h.rt.start()
        n = h.issue("Pick a format")
        await h.rt.sync_now()
        await wait_for(lambda: h.record(n).status == "waiting")
        await h.rt.move_issue(n, MoveIssueRequest(to="backlog"))
        rec = h.record(n)
        assert rec.status == "cancelled"
        assert next(s for s in rec.steps if s.node_name == "Planner questions").status == "cancelled"
        labels = h.labels(n)
        assert "mifal:needs-input" not in labels and "mifal:failed" not in labels and "mifal:ready" not in labels
        # a cancelled waiting run resumes at the review
        again = await h.rt.retry_issue(n, "resume")
        assert again.status == "queued"
        await wait_for(lambda: h.record(n).status == "waiting")
        rec2 = h.record(n)
        assert rec2.resume_of and rec2.resume_of.from_step.endswith("Planner questions".lower().replace(" ", "-"))
        await h.rt.stop()

    run(main())


def test_issue_closed_on_github_cancels_waiting_run(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=ask_rules(), autonomy=2)
        await h.rt.start()
        n = h.issue("Pick a format")
        await h.rt.sync_now()
        await wait_for(lambda: h.record(n).status == "waiting")
        h.gh.close_issue(n)
        await h.rt.sync_now()
        assert h.record(n).status == "cancelled"
        assert "mifal:needs-input" not in h.gh.labels_of(n)
        await h.rt.stop()

    run(main())


def _queued(h, n, kind="feedback", fb_kind="review", pr=1):
    """A queued run nothing picks up: the runtime is marked started (so sync passes run) but has no scheduler loop."""
    h.rt._started = True
    feedback = FeedbackRef(kind=fb_kind, pr_number=pr, review_id=1, reviewer="r", submitted_at="t") if kind == "feedback" else None
    return h.rt.create_run(kind, str(n), h.gh.get_issue(n), workflow_id="default", feedback=feedback)


def _cancelled_message(h, n, seq):
    return next(e["message"] for e in h.events(n, seq) if e["type"] == "run.finished")


def test_queued_feedback_run_is_dropped_when_pr_merges_and_issue_closes(tmp_path):
    async def main():
        h = Harness(tmp_path)
        n = h.issue("Merged", labels=("mifal:done",))
        pr = h.gh.create_pr(f"mifal/issue-{n}", "main", "t", "b")
        rec = _queued(h, n, pr=pr.number)
        h.gh.merge_pr(pr.number)
        h.gh.close_issue(n)
        before = h.gh.labels_of(n)
        await h.rt.sync_now()
        after = h.record(n, rec.seq)
        assert after.status == "cancelled" and after.error.reason == "cancelled"
        assert "closed on GitHub" in _cancelled_message(h, n, rec.seq)
        assert h.gh.labels_of(n) == before  # the labels of the closed ticket are unchanged

    run(main())


def test_queued_run_is_dropped_when_issue_closes_without_merge(tmp_path):
    async def main():
        h = Harness(tmp_path)
        n = h.issue("Closed", labels=("mifal:done",))
        rec = _queued(h, n, kind="issue")
        h.gh.close_issue(n)
        before = h.gh.labels_of(n)
        await h.rt.sync_now()
        assert h.record(n, rec.seq).status == "cancelled"
        assert h.gh.labels_of(n) == before

    run(main())


def test_queued_feedback_run_is_dropped_when_pr_merged_and_issue_still_open(tmp_path):
    async def main():
        h = Harness(tmp_path)
        n = h.issue("Merged, issue open", labels=("mifal:done",))
        pr = h.gh.create_pr(f"mifal/issue-{n}", "main", "t", "b")
        rec = _queued(h, n, pr=pr.number)
        await h.rt.sync_now()
        assert h.record(n, rec.seq).status == "queued"  # PR still open
        h.gh.merge_pr(pr.number)
        await h.rt.sync_now()
        after = h.record(n, rec.seq)
        assert after.status == "cancelled"
        assert f"PR #{pr.number} was merged" in _cancelled_message(h, n, rec.seq)

    run(main())


def test_queued_verify_runs_and_running_runs_are_not_dropped(tmp_path):
    async def main():
        h = Harness(tmp_path)
        n = h.issue("Closed", labels=("mifal:done",))
        pr = h.gh.create_pr(f"mifal/issue-{n}", "main", "t", "b")
        fix = _queued(h, n, fb_kind="verify", pr=pr.number)  # a verify fix run exists because the PR merged
        h.gh.merge_pr(pr.number)
        h.gh.close_issue(n)
        await h.rt.sync_now()
        assert h.record(n, fix.seq).status == "queued"
        from mifal.schemas import VerifyInfo
        verify = h.rt.create_run("verify", str(n), h.gh.get_issue(n), workflow_id="default", verify=VerifyInfo(sha="abc"))
        await h.rt.sync_now()
        assert h.record(n, verify.seq).status == "queued"
        # a running run is not touched
        fix.status = "running"
        fix.started_at = "2026-12-01T00:00:00Z"
        from mifal.runtime.runindex import save_record

        save_record(h.paths, fix)
        h.rt.index.upsert(fix)
        await h.rt.sync_now()
        assert h.record(n, fix.seq).status == "running"

    run(main())


def test_coder_no_changes_goes_to_verify_then_start_again(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[
            {"match": {"role": "coder", "node": "Coder"}, "edits": [], "text": "Nothing to change; already done."},
            planner_rule(),
        ])
        await h.rt.start()
        n = h.issue("Already fixed")
        await h.rt.sync_now()
        rec = await wait_for(lambda: (r := h.record(n)).status == "waiting" and r)
        verify = next(s for s in rec.steps if s.status == "waiting")
        coder = steps(rec, "Coder")[0]
        assert coder.outcome == "no_changes" and coder.commit is None
        assert verify.node_name == "Verify task" and verify.review.kind == "verify"
        assert verify.review.source_step == coder.id and verify.review.questions == []
        assert "Nothing to change" in (h.paths.step_dir(str(n), 1, verify.id) / "output.md").read_text()
        await h.rt.answer_review(n, AnswerReviewRequest(note="It is fine, please re-plan with a test"))
        # the Coder now keeps changing nothing in this script; stop after the second Verify task
        await wait_for(lambda: len(steps(h.record(n), "Verify task")) == 2, timeout=30)
        rec = h.record(n)
        assert [s.node_name for s in rec.steps if s.node_name in ("Start", "Planner")] == [
            "Start", "Planner", "Start", "Planner"
        ]
        assert steps(rec, "Verify task")[0].outcome == "answered"
        await h.rt.stop()

    run(main())


def test_drain_keeps_waiting_runs_and_restart_keeps_waiting(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=ask_rules(), autonomy=2)
        await h.rt.start()
        n = h.issue("Pick a format")
        await h.rt.sync_now()
        await wait_for(lambda: h.record(n).status == "waiting")
        # restart: the run stays waiting and is still answerable
        await h.rt.stop()
        rt2 = h.make_runtime()
        h.rt = rt2
        await rt2.start()
        assert h.record(n).status == "waiting" and rt2.index.active() == []
        # drain (deactivate the workflow): the waiting run and its claim stay
        await rt2.set_active_version("default", None)
        assert h.record(n).status == "waiting"
        assert any(x.startswith("mifal:wf:") for x in h.gh.labels_of(n))
        await rt2.sync_now()
        assert h.record(n).status == "waiting"
        await rt2.answer_review(n, AnswerReviewRequest(note="go on"))
        try:
            await wait_for(lambda: h.record(n).status in ("succeeded", "failed"), timeout=30)
        except TimeoutError:
            raise AssertionError((h.record(n).status, [(s.node_name, s.status) for s in h.record(n).steps], rt2._run_tasks, rt2.status()))
        assert h.record(n).status == "succeeded", h.record(n).error
        await rt2.stop()

    run(main())


def test_observer_forwards_answer_and_close(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=ask_rules(), autonomy=2)
        await h.rt.start()
        n = h.issue("Pick a format")
        await h.rt.sync_now()
        await wait_for(lambda: h.record(n).status == "waiting")
        obs = h.make_runtime("headless")
        obs._external = object()  # type: ignore[assignment]  # behave as an observer without taking a lock
        obs._started = True
        out = await obs.answer_review(n, AnswerReviewRequest(answers=["a", "b"]))
        assert out.status == "queued"
        # the runtime's own scheduler may take the request first: the explicit call then finds nothing to do
        await h.rt._consume_requests()
        await wait_for(lambda: h.record(n).status == "succeeded", timeout=30)

        m = h.issue("Second", labels=("mifal:ready",))
        await h.rt.sync_now()
        await wait_for(lambda: h.paths.list_seqs(str(m)) and h.record(m).status == "waiting")
        out = await obs.close_review(m, CloseReviewRequest())
        assert out.status == "succeeded"
        await h.rt._consume_requests()
        await wait_for(lambda: h.record(m).status == "succeeded")
        assert h.gh.get_issue(m).state == "closed"
        obs._started = False
        obs._external = None
        await h.rt.stop()

    run(main())


# ---- QA additions ---------------------------------------------------------------------------


def test_cancel_during_research_cancels_every_agent(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[{"match": {"role": "researcher"}, "delay_s": 20}, *research_then_code()])
        await h.rt.start()
        n = h.issue()
        await h.rt.sync_now()
        await wait_for(lambda: (s := steps(h.record(n), "Research")) and all(a.status == "running" for a in s[0].agents)
                       and len(s[0].agents) == 3, timeout=20)
        await h.rt.cancel_issue(n)
        rec = h.record(n)
        assert rec.status == "cancelled"
        research = steps(rec, "Research")[0]
        assert research.status == "cancelled" and [a.status for a in research.agents] == ["cancelled"] * 3
        assert all(a.finished_at for a in research.agents) and h.rt.status().running == 0
        await h.rt.stop()

    run(main())


def test_research_trace_events_name_the_agent(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=research_then_code())
        events: list[dict[str, Any]] = []
        original = h.bus.publish

        def spy(event):
            events.append(event)
            return original(event)

        h.bus.publish = spy  # type: ignore[method-assign]
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        research = steps(h.record(n), "Research")[0]
        traces = [e for e in events if e.get("type") == "trace" and e.get("step") == research.id]
        assert {e.get("agent") for e in traces} == {1, 2, 3}
        planner = steps(h.record(n), "Planner")[0]
        assert all("agent" not in e for e in events if e.get("type") == "trace" and e.get("step") == planner.id)
        await h.rt.stop()

    run(main())


def test_planner_without_structured_output_falls_back_to_code(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[
            {"match": {"role": "planner"}, "structured": {"bogus": True}, "text": "## Plan from text\n\nJust do it." + PAD},
        ])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        planner = steps(rec, "Planner")[0]
        assert planner.outcome == "done" and planner.risk.level == "medium"
        assert planner.risk.note == "The planner did not return a risk rank" and rec.risk.level == "medium"
        d = h.paths.step_dir(str(n), 1, planner.id)
        assert (d / "output.md").read_text().startswith("## Plan from text")
        assert json.loads((d / "planner.json").read_text())["next"] == "code"
        messages = [e["message"] for e in h.events(n) if e["type"] == "info"]
        assert any("retrying once" in m for m in messages) and any("using its text as the plan" in m for m in messages)
        assert "mifal:risk:medium" in h.gh.labels_of(n)
        await h.rt.stop()

    run(main())


def test_planner_ask_without_questions_codes(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[planner_rule(next="ask", questions=[])])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded" and steps(rec, "Planner")[0].outcome == "done"
        assert not steps(rec, "Planner questions")
        assert any("without questions" in e["message"] for e in h.events(n) if e["type"] == "warning")  # #1580
        await h.rt.stop()

    run(main())


def test_planner_brief_lists_every_research_round_newest_first(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[
            {"match": {"role": "researcher", "question": "round one"}, "structured": {
                "answer_md": "ANSWER ONE", "sources": [], "confidence": "low"}},
            {"match": {"role": "researcher"}, "structured": {
                "answer_md": "ANSWER TWO", "sources": [{"title": "t", "url": "https://example.invalid/2"}],
                "confidence": "high"}},
            {"match": {"role": "planner", "attempt": 1}, "structured": {
                "plan_md": "## P1" + PAD, "risk": {"level": "low", "note": ""}, "next": "research",
                "research_questions": ["round one?"]}},
            {"match": {"role": "planner", "attempt": 2}, "structured": {
                "plan_md": "## P2" + PAD, "risk": {"level": "low", "note": ""}, "next": "research",
                "research_questions": ["round two?"]}},
            planner_rule(plan_md="## P3" + PAD),
        ])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        third = steps(rec, "Planner")[2]
        prompt = (h.paths.step_dir(str(n), 1, third.id) / "prompt.md").read_text()
        section = prompt[prompt.index("## Research findings"):]
        assert section.index("ANSWER TWO") < section.index("ANSWER ONE")
        assert "(latest)" in section and "(earlier)" in section
        assert prompt.count("## Research findings") == 1
        await h.rt.stop()

    run(main())


def test_github_reply_ordering_uses_comment_ids(tmp_path):
    """A reply stamped before mifal's comment (clock skew) still answers; a comment before the question does not."""
    async def main():
        h = Harness(tmp_path, responses=ask_rules(), autonomy=2)
        await h.rt.start()
        n = h.issue("Pick a format")
        h.gh.add_comment(n, "An old remark from before the question.", author="alice")
        await h.rt.sync_now()
        await wait_for(lambda: h.record(n).status == "waiting")
        await h.rt.sync_now()
        assert h.record(n).status == "waiting"  # the earlier comment is not an answer
        cid = h.gh.add_comment(n, "ISO, and UTC.", author="bob")
        with h.gh._mutate() as s:  # GitHub's clock is behind ours: the reply looks older than the question
            for issue in s.issues:
                for c in issue.comments:
                    if c.id == cid:
                        c.created_at = "2000-01-01T00:00:00Z"
        await h.rt.sync_now()
        await wait_for(lambda: h.record(n).status == "succeeded", timeout=30)
        review = next(s for s in h.record(n).steps if s.node_name == "Planner questions").review
        assert review.answered_by == "bob" and review.note == "ISO, and UTC."
        await h.rt.stop()

    run(main())


def test_issue_closed_while_the_answer_waits_to_continue(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=ask_rules(), autonomy=2)
        await h.rt.start()
        n = h.issue("Pick a format")
        await h.rt.sync_now()
        await wait_for(lambda: h.record(n).status == "waiting")
        await h.rt.pause()  # the answered run stays queued (a continuation) instead of launching
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["a", "b"]))
        assert h.record(n).status == "queued" and h.record(n).started_at
        h.gh.close_issue(n)
        await h.rt.sync_now()
        rec = h.record(n)
        assert rec.status == "cancelled" and "mifal:needs-input" not in h.gh.labels_of(n)
        await h.rt.resume()
        await asyncio.sleep(0.3)
        assert h.record(n).status == "cancelled" and len(h.paths.list_seqs(str(n))) == 1
        await h.rt.stop()

    run(main())


def test_answering_twice_is_refused(tmp_path):
    async def main():
        from mifal.runtime.engine import NotWaiting

        h = Harness(tmp_path, responses=ask_rules(), autonomy=2)
        await h.rt.start()
        n = h.issue("Pick a format")
        await h.rt.sync_now()
        await wait_for(lambda: h.record(n).status == "waiting")
        await h.rt.pause()
        await h.rt.answer_review(n, AnswerReviewRequest(note="first"))
        try:
            await h.rt.answer_review(n, AnswerReviewRequest(note="second"))
            raise AssertionError("expected NotWaiting")
        except NotWaiting:
            pass
        try:
            await h.rt.close_review(n, CloseReviewRequest())
            raise AssertionError("expected NotWaiting")
        except NotWaiting:
            pass
        await h.rt.resume()
        await wait_for(lambda: h.record(n).status == "succeeded", timeout=30)
        review = next(s for s in h.record(n).steps if s.node_name == "Planner questions").review
        assert review.note == "first"
        await h.rt.stop()

    run(main())


def test_cancel_while_the_run_parks_is_not_lost(tmp_path):
    """The run is saved as waiting before the status comment is flushed; a return to the backlog in that window
    still cancels it (the executor's walk is already over, so the engine ends the parked run itself)."""
    async def main():
        import time as _time

        from mifal.schemas import MoveIssueRequest

        h = Harness(tmp_path, responses=ask_rules(), autonomy=2)
        slow = {"on": False}
        original = h.gh.update_comment

        def update_comment(comment_id, body):
            if slow["on"] and "waiting" in body:
                _time.sleep(1.0)  # GitHub is slow right when the run parks
            return original(comment_id, body)

        h.gh.update_comment = update_comment  # type: ignore[method-assign]
        slow["on"] = True
        await h.rt.start()
        n = h.issue("Pick a format")
        await h.rt.sync_now()
        await wait_for(lambda: h.record(n).status == "waiting")
        assert h.rt._run_tasks  # the parked executor is still flushing its comment
        await h.rt.move_issue(n, MoveIssueRequest(to="backlog"))
        await wait_for(lambda: not h.rt._run_tasks, timeout=30)
        rec = h.record(n)
        assert rec.status == "cancelled" and rec.waiting_step is None
        assert next(s for s in rec.steps if s.node_name == "Planner questions").status == "cancelled"
        assert "mifal:needs-input" not in h.labels(n)
        await h.rt.stop()

    run(main())


def test_github_reply_from_mifals_own_login_counts(tmp_path):
    """mifal often runs under the user's own `gh` login: their reply must answer (only markers mark mifal)."""
    async def main():
        h = Harness(tmp_path, responses=ask_rules(), autonomy=2)
        await h.rt.start()
        n = h.issue("Pick a format")
        await h.rt.sync_now()
        await wait_for(lambda: h.record(n).status == "waiting")
        viewer = h.gh.repo().viewer_login
        h.gh.add_comment(n, "ISO dates.", author=viewer)
        await h.rt.sync_now()
        await wait_for(lambda: h.record(n).status == "succeeded", timeout=30)
        review = next(s for s in h.record(n).steps if s.node_name == "Planner questions").review
        assert review.answer_source == "github" and review.answered_by == viewer and review.note == "ISO dates."
        await h.rt.stop()

    run(main())


def test_waiting_time_is_excluded_from_duration(tmp_path):
    from datetime import datetime, timedelta, timezone

    from mifal.runtime.runindex import run_duration_ms, save_record

    async def main():
        h = Harness(tmp_path, responses=ask_rules(), autonomy=2)
        await h.rt.start()
        n = h.issue("Pick a format")
        await h.rt.sync_now()
        await wait_for(lambda: h.record(n).status == "waiting")
        rec = h.record(n)
        assert rec.waiting_since is not None and rec.waited_ms == 0
        # pretend the run has been waiting for an hour
        hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
        rec.waiting_since = hour_ago.isoformat()
        rec.started_at = (hour_ago - timedelta(seconds=5)).isoformat()
        save_record(h.paths, rec)
        h.rt.index.upsert(rec)
        live = run_duration_ms(h.record(n))
        assert live is not None and live < 60_000  # ≈5 s of work, not an hour
        await h.rt.answer_review(n, AnswerReviewRequest(note="ISO"))
        rec = h.record(n)
        assert rec.waiting_since is None and rec.waited_ms >= 3_600_000
        await wait_for(lambda: h.record(n).status == "succeeded", timeout=30)
        rec = h.record(n)
        assert rec.duration_ms is not None and rec.duration_ms < 120_000 and rec.waited_ms >= 3_600_000
        await h.rt.stop()

    run(main())


def test_schema_enforcement_failed_is_retried_once_then_fails_clearly(tmp_path):
    """#1349: Claude 5.6 may end a structured answer with the stop reason `schema_enforcement_failed`."""
    async def main():
        h = Harness(tmp_path, responses=[{"match": {"role": "reviewer"}, "stop_reason": "schema_enforcement_failed"}])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        rv = next(s for s in rec.steps if s.role == "reviewer" and s.status == "failed")
        assert rv.error.reason == "invalid_output"
        assert "schema_enforcement_failed" in rv.error.message
        assert any("retrying once" in e["message"] for e in h.events(n) if e["type"] == "info")
        await h.rt.stop()

    run(main())


def test_a_run_keeps_the_default_model_it_started_with(tmp_path):
    """#1349: the repo default changes (or the service restarts) while a run is going: its steps keep the model it began with."""
    from mifal.runtime.executor import RunExecutor

    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.default_model == "claude-sonnet-5-6"
        rec.default_model = "claude-sonnet-5-5"  # the run began before the default moved to 5.6
        env = h.rt._exec_env()
        assert env.settings.default_model == "claude-sonnet-5-6"
        assert RunExecutor(env, rec, None).env.settings.default_model == "claude-sonnet-5-5"
        rec.default_model = None  # an older record has none: the current default
        assert RunExecutor(env, rec, None).env.settings.default_model == "claude-sonnet-5-6"
        await h.rt.stop()

    run(main())
