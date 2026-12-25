"""Issue #1474: a question with a missing or too long part gets one repair; a bad second answer never fails the step."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from engine_stubs import Harness

from mifal import question_shape as qs
from mifal.schemas import PlannerQuestion

PLAN = "## Goal\n\n" + "Make the questions clear for the owner. " * 12 + "\n\n## Steps\n\n1. Do it.\n"
RISK = {"level": "low", "note": "Small."}


def bad_question() -> dict[str, Any]:
    return {"id": "q1", "question": "Which transport", "options": [{"id": "sse", "label": "SSE"}, {"id": "ws", "label": "WebSocket"}], "recommended": "sse"}


def good_question() -> dict[str, Any]:
    return {
        "id": "q1", "where_we_are": "The page gets live updates.", "what": "Today it reloads. The transport has to be chosen.",
        "why_matters": "A wrong choice means rework.", "question": "Which transport should the page use?",
        "options": [
            {"id": "sse", "label": "SSE", "you_get": "a simple one-way stream.", "catch": "the page cannot talk back."},
            {"id": "ws", "label": "WebSocket", "you_get": "a two-way line.", "catch": "more to keep running."},
        ],
        "recommended": "sse", "recommended_why": "the page only listens.", "reversible": True, "change_note": "only this page uses it.",
    }


def rules(repair: dict[str, Any] | None = None, first: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """The first Planner call asks one question; a resumed call is the repair; after an answer the Planner goes on to code."""
    out: list[dict[str, Any]] = []
    if repair is not None:
        out.append({"match": {"role": "planner", "resumed": True}, **repair})
    out.append({"match": {"role": "planner", "prompt_has": "Answer:"}, "structured": {"plan_md": PLAN, "risk": RISK, "next": "code"}})
    out.append({"match": {"role": "planner"}, "structured": {
        "plan_md": PLAN, "risk": RISK, "next": "ask", "questions": [bad_question()],
        "decisions": [{"id": "d1", "title": "Transport", "choice": "SSE", "alternatives": ["WebSocket"], "reason": "Simple."}],
        **(first or {}),
    }})
    return out


def repairs(h: Harness) -> int:
    return sum(1 for resumed, _ in h.agents.limits_seen if resumed == "fake-session")


async def waiting(h: Harness, text: str = "Pick a transport"):
    await h.rt.start()
    n = h.issue(text)
    await h.run_to_idle()
    rec = h.record(n)
    step = next(s for s in rec.steps if s.review is not None and s.review.kind == "questions")
    return n, rec, step


def run(coro):
    return asyncio.run(coro)


def test_a_bad_question_is_repaired_once_and_the_good_version_is_shown(tmp_path):
    async def main():
        h = Harness(tmp_path, autonomy=2, responses=rules({"structured": {"questions": [good_question()]}}))
        n, rec, step = await waiting(h)
        assert rec.status == "waiting" and repairs(h) == 1
        q = step.review.question_items[0]
        assert qs.problems(q) == [] and q.where_we_are == "The page gets live updates."
        assert step.review.questions == ["Which transport should the page use?"]
        planner = next(s for s in rec.steps if s.role == "planner")
        assert planner.status == "succeeded"
        assert (h.paths.step_dir(str(n), rec.seq, planner.id) / "prompt-questions.md").is_file()
        await h.rt.stop()

    run(main())


def test_the_repair_changes_neither_the_plan_nor_its_decisions(tmp_path):
    async def main():
        h = Harness(tmp_path, autonomy=2, responses=rules({"structured": {"questions": [good_question()], "plan_md": "x" * 400, "decisions": []}}))
        n, rec, _ = await waiting(h)
        planner = next(s for s in rec.steps if s.role == "planner")
        folder = h.paths.step_dir(str(n), rec.seq, planner.id)
        assert (folder / "output.md").read_text().strip() == PLAN.strip()
        decisions = json.loads((folder / "decisions.json").read_text())
        assert [d["id"] for d in decisions] == ["d1"] and decisions[0]["choice"] == "SSE"
        assert "ask" not in decisions[0] and "ask" not in json.loads((folder / "planner.json").read_text())["decisions"][0]
        await h.rt.stop()

    run(main())


def test_a_second_bad_answer_leaves_the_run_waiting_with_the_first_questions(tmp_path):
    async def main():
        still_bad = {**bad_question(), "question": "Which transport please"}
        h = Harness(tmp_path, autonomy=2, responses=rules({"structured": {"questions": [still_bad]}}))
        _, rec, step = await waiting(h)
        assert rec.status == "waiting" and repairs(h) == 1  # one chance, no second repair
        assert [s.status for s in rec.steps if s.role == "planner"] == ["succeeded"]
        assert step.review.question_items[0].question == "Which transport"  # shown as it is
        await h.rt.stop()

    run(main())


def test_an_agent_error_in_the_repair_leaves_the_run_waiting(tmp_path):
    async def main():
        h = Harness(tmp_path, autonomy=2, responses=rules({"error": "the repair failed"}))
        _, rec, step = await waiting(h)
        assert rec.status == "waiting" and repairs(h) == 1
        assert [s.status for s in rec.steps if s.role == "planner"] == ["succeeded"]
        assert step.review.question_items[0].question == "Which transport"
        await h.rt.stop()

    run(main())


def test_an_answer_that_is_not_json_of_questions_leaves_the_run_waiting(tmp_path):
    async def main():
        h = Harness(tmp_path, autonomy=2, responses=rules({"structured": {"questions": "none"}}))
        _, rec, step = await waiting(h)
        assert rec.status == "waiting" and repairs(h) == 1  # no second ask of its own
        assert [s.status for s in rec.steps if s.role == "planner"] == ["succeeded"]
        assert step.review.question_items[0].question == "Which transport"
        await h.rt.stop()

    run(main())


def test_a_full_question_needs_no_repair(tmp_path):
    async def main():
        h = Harness(tmp_path, autonomy=2, responses=rules(first={"questions": [good_question()]}))
        _, rec, step = await waiting(h)
        assert rec.status == "waiting" and repairs(h) == 0
        assert qs.problems(step.review.question_items[0]) == []
        await h.rt.stop()

    run(main())


def test_at_level_3_nothing_is_asked_so_nothing_is_repaired(tmp_path):
    async def main():
        h = Harness(tmp_path, autonomy=3, responses=rules({"structured": {"questions": [good_question()]}}))
        await h.rt.start()
        n = h.issue("Pick a transport")
        await h.run_to_idle()
        assert h.record(n).status == "succeeded" and repairs(h) == 0
        await h.rt.stop()

    run(main())


def test_a_decision_without_its_question_is_asked_in_plain_words_and_repaired_once(tmp_path):
    async def main():
        first = {"next": "code", "questions": [], "decisions": [{
            "id": "d1", "title": "Behaviour when the input is empty", "choice": "Show an empty state", "alternatives": ["Return an error"],
            "reason": "Least surprising.", "kind": "product",
        }]}
        h = Harness(tmp_path, autonomy=2, responses=rules({"structured": {"questions": []}}, first=first))
        _, rec, step = await waiting(h)
        q = step.review.question_items[0]
        assert q.question == 'Which choice should the plan make for "Behaviour when the input is empty"?'
        assert q.about == "Behaviour when the input is empty" and repairs(h) == 1
        await h.rt.stop()

    run(main())


def test_the_check_is_a_function_of_the_questions_only():
    assert qs.bad([PlannerQuestion.model_validate(good_question())]) == {}
    assert "q1" in qs.bad([PlannerQuestion.model_validate(bad_question())])
