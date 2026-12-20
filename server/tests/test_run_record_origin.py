"""#1206: a finished run's files say why the Planner ran again, who started and who cancelled it, and the turn limit
each step got. Engine tests through the harness; every field is optional, an old `run.json` still loads."""

from __future__ import annotations

import asyncio
import re
from typing import Any

from engine_stubs import Harness, wait_for
from test_issue_changes import PAD, Spy, criteria_changer, make as make_changes

from mifal.runtime import origin
from mifal.schemas import AnswerReviewRequest, RunActor, RunRecord, StepRerun


HANGING_CODER = [{"match": {"role": "coder"}, "edits": [{"path": "f.txt", "content": "x\n"}], "delay_s": 60}]


async def coder_running(h: Harness, n: int) -> None:
    await wait_for(lambda: any(s.role == "coder" and s.status == "running" for s in h.record(n).steps))


def run(coro):
    return asyncio.run(coro)


def test_the_replanned_planner_step_says_why_and_by_which_edge(tmp_path):
    async def main():
        holder: dict[str, Any] = {}
        h, spy, n = make_changes(tmp_path, criteria_changer(holder))
        holder.update(h=h, n=n)
        await h.rt.start()
        await h.run_to_idle()
        assert h.record(n).status == "waiting"
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["replan"]))
        await wait_for(lambda: h.record(n).status == "succeeded")
        planners = [s for s in h.record(n).steps if s.role == "planner"]
        assert len(planners) == 2
        assert planners[0].rerun is None
        again = planners[1].rerun
        assert again is not None and again.reason == "ticket_changed"
        assert again.via_edge == planners[1].via_edge  # an answered review is no edge: both are empty
        assert "it is fast" in again.note and len(again.note) <= 300
        await h.rt.stop()

    run(main())


def test_who_started_a_run_comes_from_the_entry_point(tmp_path):
    async def main():
        h = Harness(tmp_path)
        n = h.issue("one")
        await h.rt.start()
        await h.run_to_idle()
        first = h.record(n)
        assert first.status == "succeeded"
        assert first.started_by == RunActor(kind="sync", actor="sync", action="ready")  # the label started it
        assert first.cancelled_by is None and first.replan_of is None
        await h.rt.stop()

    run(main())


def test_an_unset_context_leaves_started_by_empty(tmp_path):
    async def main():
        h = Harness(tmp_path)
        n = h.issue("one", labels=())
        issue = h.gh.get_issue(n)
        await h.rt.start()
        record = h.rt.create_run("issue", str(n), issue, workflow_id="default")
        assert record.started_by is None
        await h.rt.stop()

    run(main())


def test_a_cancelled_queued_run_names_who_cancelled_it_and_a_retry_who_retried(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=HANGING_CODER)
        a = h.issue("a")
        await h.rt.start()
        await h.rt.sync_now()
        await coder_running(h, a)
        with origin.acting("owner", "alice@example.com"):
            await h.rt.cancel_issue(a)
        cancelled = h.record(a)
        assert cancelled.status == "cancelled"
        assert cancelled.cancelled_by == RunActor(kind="owner", actor="alice@example.com", action="cancel")
        with origin.acting("manager", "manager"):
            await h.rt.retry_issue(a, "scratch", ask_replace=False)
        retried = h.record(a)
        assert retried.seq == cancelled.seq + 1
        assert retried.started_by == RunActor(kind="manager", actor="manager", action="retry")
        await h.rt.stop()

    run(main())


def test_a_resume_is_recorded_as_a_resume(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=HANGING_CODER)
        a = h.issue("a")
        await h.rt.start()
        await h.rt.sync_now()
        await coder_running(h, a)
        with origin.acting("owner", "owner"):
            await h.rt.cancel_issue(a)
        with origin.acting("owner", "owner"):
            await h.rt.retry_issue(a, "resume")
        assert h.record(a).started_by == RunActor(kind="owner", actor="owner", action="resume")
        await h.rt.stop()

    run(main())


def test_a_request_file_carries_the_origin_to_the_engine_that_takes_it():
    with origin.acting("owner", "bob"):
        payload = origin.with_origin({"from_seq": 2})
    assert payload == {"from_seq": 2, "origin": {"kind": "owner", "actor": "bob"}}
    assert origin.with_origin({"x": 1}) == {"x": 1}  # nothing set: unchanged
    with origin.acting_from_payload(payload):
        assert origin.actor_for("retry") == RunActor(kind="owner", actor="bob", action="retry")
    assert origin.ORIGIN.get() is None
    with origin.acting_from_payload({"origin": {"kind": "nobody", "actor": "x"}}):  # unknown kind: ignored
        assert origin.ORIGIN.get() is None


def test_each_agent_step_records_the_turn_limit_it_got(tmp_path):
    async def main():
        h = Harness(tmp_path)
        n = h.issue("one", labels=())
        path = h.project.agents_dir / "agent-coder.md"
        text = path.read_text(encoding="utf-8")
        body = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)
        front = re.match(r"\A---\n(.*?)\n---\n", text, flags=re.S)
        lines = [x for x in (front.group(1).splitlines() if front else []) if not x.startswith("max_turns:")]
        path.write_text("---\n" + "\n".join([*lines, "max_turns: 7"]) + "\n---\n" + body, encoding="utf-8")
        h.gh.add_labels(n, ["mifal:ready"])
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded"
        coder = next(s for s in rec.steps if s.role == "coder")
        planner = next(s for s in rec.steps if s.role == "planner")
        assert coder.max_turns == 7
        assert planner.max_turns == rec.limits.agent_max_turns
        assert all(s.max_turns is None for s in rec.steps if s.node_type == "check")
        await h.rt.stop()

    run(main())


def test_a_run_json_from_before_the_fields_still_loads():
    old = {
        "ticket": "5", "seq": 1, "kind": "issue", "created_at": "2026-01-01T00:00:00Z",
        "steps": [{"id": "01-planner", "index": 1, "node_id": "n", "node_type": "agent", "node_name": "Planner"}],
    }
    record = RunRecord.model_validate(old)
    assert record.started_by is None and record.cancelled_by is None and record.replan_of is None
    assert record.steps[0].max_turns is None and record.steps[0].rerun is None
    assert StepRerun(reason="other").note == ""
