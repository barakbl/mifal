"""Issue #1128 in a run: a ticket's open questions are the owner's at every autonomy level, and every decision records
how it was made. The harness, the fake agent and the fake GitHub; no sleeps."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from engine_stubs import Harness

from mifal.schemas import AnswerReviewRequest, PlannerOutput

BODY = """Make search fast.

## Open questions
- Which cache?
- How fast must it be?
- Which format?

## Answers
- Which cache? → Redis
- How fast must it be? → Coder decides: keep it under 200 ms
"""


def run(coro):
    return asyncio.run(coro)


def ticket(h: Harness, body: str = BODY) -> int:
    return h.gh.add_issue("Make search fast", body=body, labels=("mifal:ready",)).number


def questions_steps(h: Harness, n: int):
    return [s for s in h.record(n).steps if s.review is not None and s.review.kind == "questions"]


def decisions(h: Harness, n: int) -> dict[str, dict[str, Any]]:
    """The decisions of the latest plan, by the ticket's question text or their id."""
    rec = h.record(n)
    step = [s for s in rec.steps if s.role == "planner" and s.status == "succeeded"][-1]
    data = json.loads((h.paths.step_dir(str(n), rec.seq, step.id) / "decisions.json").read_text())
    return {d.get("question") or d["id"]: d for d in data}


def test_level_3_asks_only_the_open_question_and_does_not_ask_it_again(tmp_path):
    async def main():
        h = Harness(tmp_path)  # level 3: the fake Planner returns next=code and no questions
        await h.rt.start()
        n = ticket(h)
        await h.run_to_idle()
        assert h.record(n).status == "waiting"
        (step,) = questions_steps(h, n)
        assert [(q.id, q.question, q.options) for q in step.review.question_items] == [("tq3", "Which format?", [])]
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["JSON"]))
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded" and len(questions_steps(h, n)) == 1  # not asked again on the re-plan
        got = decisions(h, n)
        assert all(got[q]["source"] == "ticket" for q in ("Which cache?", "How fast must it be?", "Which format?"))
        cache, speed, fmt = got["Which cache?"], got["How fast must it be?"], got["Which format?"]
        assert (cache["settled_by"], cache["settled_where"], cache["choice"]) == ("owner", "ticket", "Redis")
        assert (speed["settled_by"], speed["constraint"]) == ("coder_decides", "keep it under 200 ms")
        assert (fmt["settled_by"], fmt["settled_where"], fmt["choice"]) == ("owner", "mifal", "JSON")
        assert got["d1"]["source"] == "plan" and got["d1"]["settled_by"] == "planner"
        planner_prompt = [s for s in rec.steps if s.role == "planner"][0]
        prompt = (h.paths.step_dir(str(n), rec.seq, planner_prompt.id) / "prompt.md").read_text()
        assert "## Open questions in the ticket" in prompt and "keep it under 200 ms" in prompt
        coder = next(s for s in rec.steps if s.role == "coder")
        coder_prompt = (h.paths.step_dir(str(n), rec.seq, coder.id) / "prompt.md").read_text()
        assert "You answered in the ticket; from the ticket" in coder_prompt
        assert "The Coder decided (you handed it over): keep it under 200 ms" in coder_prompt
        await h.rt.stop()

    run(main())


def test_a_github_reply_records_the_login(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = ticket(h)
        await h.run_to_idle()
        assert h.record(n).status == "waiting"
        h.gh.add_comment(n, "YAML please", author="alice")
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        fmt = decisions(h, n)["Which format?"]
        assert (fmt["settled_by"], fmt["settled_where"], fmt["settled_by_login"], fmt["choice"]) == (
            "owner", "github", "alice", "YAML please",
        )
        await h.rt.stop()

    run(main())


def test_an_empty_answer_is_skipped_and_keeps_the_planners_choice(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = ticket(h)
        await h.run_to_idle()
        await h.rt.answer_review(n, AnswerReviewRequest(answers=[""]))
        await h.run_to_idle()
        assert h.record(n).status == "succeeded" and len(questions_steps(h, n)) == 1
        fmt = decisions(h, n)["Which format?"]
        assert fmt["settled_by"] == "skipped" and fmt["settled_where"] is None and fmt["choice"]
        await h.rt.stop()

    run(main())


@pytest.mark.parametrize("level, asked", [(2, ["tq3", "d2"]), (1, ["tq3", "d1", "d2"])])
def test_levels_2_and_1_ask_the_ticket_questions_and_follow_todays_rules_for_the_planners_own(level, asked, tmp_path):
    async def main():
        h = Harness(tmp_path, autonomy=level)
        await h.rt.start()
        n = ticket(h)
        await h.run_to_idle()
        (step,) = questions_steps(h, n)
        assert [q.id for q in step.review.question_items] == asked
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["JSON", *["Return an error"] * (len(asked) - 1)]))
        await h.run_to_idle()
        assert h.record(n).status == "succeeded" and len(questions_steps(h, n)) == 1
        got = decisions(h, n)
        assert got["Which format?"]["settled_by"] == "owner" and got["Which format?"]["source"] == "ticket"
        assert got["d2"]["settled_by"] == "owner" and got["d2"]["source"] == "plan"
        assert got["d1"]["source"] == "plan"
        assert got["d1"]["settled_by"] == ("owner" if level == 1 else "planner")
        await h.rt.stop()

    run(main())


def test_a_workflow_that_cannot_ask_goes_on_and_records_the_planner_with_the_note(tmp_path):
    async def main():
        h = Harness(tmp_path)
        from mifal.workflows import WorkflowStore

        store = WorkflowStore(h.project)
        graph = store.latest("default").graph.model_copy(deep=True)
        graph.edges = [e for e in graph.edges if e.outcome != "ask"]
        store.publish("default", graph)
        store.set_active("default", store.latest("default").version)
        await h.rt.start()
        n = ticket(h)
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded" and questions_steps(h, n) == []
        fmt = decisions(h, n)["Which format?"]
        assert (fmt["settled_by"], fmt["note"], fmt["source"]) == ("planner", "this workflow cannot ask", "ticket")
        assert any("cannot ask" in e["message"] for e in h.events(n))
        await h.rt.stop()

    run(main())


def test_a_ticket_without_the_section_runs_as_before(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = ticket(h, "Please fix.")
        await h.run_to_idle()
        assert h.record(n).status == "succeeded" and questions_steps(h, n) == []
        got = decisions(h, n)
        assert {d["source"] for d in got.values()} == {"plan"} and {d["settled_by"] for d in got.values()} == {"planner"}
        await h.rt.stop()

    run(main())


def test_an_old_planner_json_loads_with_no_label():
    old = {"risk": {"level": "low", "note": ""}, "decisions": [{"id": "d1", "title": "T", "choice": "C"}]}
    d = PlannerOutput.model_validate(old).decisions[0]
    assert d.source is None and d.settled_by is None
