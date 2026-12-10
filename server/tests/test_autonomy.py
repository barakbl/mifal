"""Issue #622: the autonomy dial: storage, API, triage, the Planner's brief, normalize_planner and the engine."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from api_helpers import R, ctx_of
from engine_stubs import Harness
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import seed

from mifal import autonomy, autonomy_plan, triage
from mifal.runtime.roles import normalize_planner, planner_schema, render_review_md
from mifal.schemas import AnswerReviewRequest, Decision, PlannerOutput, PlannerQuestion, Risk, StepReview


def run(coro):
    return asyncio.run(coro)


def dec(i: str, **kw: Any) -> Decision:
    base: dict[str, Any] = {"id": i, "title": f"Title {i}", "choice": f"Choice {i}", "alternatives": ["Other"]}
    return Decision(**{**base, **kw})


def plan(**kw: Any) -> PlannerOutput:
    return PlannerOutput(risk=Risk(level="low", note=""), **kw)


def question(i: str = "q1") -> dict[str, Any]:
    return {"id": i, "question": "Which transport?", "recommended": "ws", "options": [
        {"id": "sse", "label": "SSE"}, {"id": "ws", "label": "WebSocket", "description": "Two-way"}]}


# ---- questions: structured and old strings -------------------------------------------------------------------


def test_an_old_string_question_loads_as_free_text():
    out = plan(questions=["Which date format?"], next="ask")  # type: ignore[arg-type]
    assert out.questions[0].question == "Which date format?" and out.questions[0].options == []
    old = PlannerOutput.model_validate_json('{"risk": {"level": "low", "note": ""}, "questions": ["a", "b"]}')
    assert [q.question for q in old.questions] == ["a", "b"]


def test_a_structured_question_keeps_its_options_and_recommendation():
    out = PlannerOutput.model_validate({"risk": {"level": "low", "note": ""}, "next": "ask", "questions": [question()]})
    q = out.questions[0]
    assert [o.label for o in q.options] == ["SSE", "WebSocket"] and q.recommended == "ws"
    fixed, _ = normalize_planner(out, ["code", "ask"], 3, autonomy=2)
    assert fixed.next == "ask" and fixed.questions[0].recommended == "ws"


def test_the_planner_schema_asks_for_two_to_four_options():
    items = planner_schema(["code", "ask"], 3)["properties"]["questions"]["items"]
    assert items["properties"]["options"]["minItems"] == 2 and items["properties"]["options"]["maxItems"] == 4


def test_a_review_lists_the_options_with_the_recommended_one_marked():
    q = PlannerQuestion.model_validate(question())
    review = StepReview(kind="questions", questions=[q.question], question_items=[q])
    md = render_review_md(review, None)
    assert "1. Which transport?" in md and "**WebSocket**: Two-way (recommended)" in md and "own words" in md
    old = StepReview(kind="questions", questions=["Plain one?"])
    assert render_review_md(old, None).strip().endswith("1. Plain one?")


# ---- normalize_planner per level -----------------------------------------------------------------------------


def test_level_3_never_asks_and_records_the_questions_as_decisions():
    out = plan(next="ask", questions=[question()], decisions=[dec("d1")])  # type: ignore[list-item]
    fixed, note = normalize_planner(out, ["code", "ask"], 3, autonomy=3)
    assert fixed.next == "code" and fixed.questions == [] and "Autonomy 3" in (note or "")
    asked = next(d for d in fixed.decisions if d.id == "q1")
    assert asked.choice == "WebSocket" and asked.alternatives == ["SSE"] and asked.kind == "product"
    assert [d.id for d in fixed.decisions][0] == "d1"


def test_level_3_records_an_old_string_question_too():
    fixed, _ = normalize_planner(plan(next="ask", questions=["Which date format?"]), ["code", "ask"], 3, autonomy=3)  # type: ignore[list-item]
    assert fixed.next == "code" and fixed.decisions[0].title == "Which date format?"


def test_level_2_asks_only_about_product_high_risk_or_irreversible_decisions():
    decisions = [
        dec("d1"), dec("d2", kind="product"), dec("d3", risk="high"), dec("d4", reversible=False), dec("d5", risk="medium"),
    ]
    fixed, note = normalize_planner(plan(decisions=decisions), ["code", "ask"], 3, autonomy=2)
    assert fixed.next == "ask" and [q.id for q in fixed.questions] == ["d2", "d3", "d4"] and "Autonomy 2" in (note or "")
    q = fixed.questions[0]
    assert [o.label for o in q.options] == ["Choice d2", "Other"] and q.recommended == q.options[0].id
    quiet, _ = normalize_planner(plan(decisions=[dec("d1"), dec("d5", risk="medium")]), ["code", "ask"], 3, autonomy=2)
    assert quiet.next == "code" and quiet.questions == []


def test_level_1_asks_every_decision_but_not_the_answered_ones():
    decisions = [dec("d1"), dec("d2"), dec("d3", alternatives=[])]
    fixed, _ = normalize_planner(plan(decisions=decisions), ["code", "ask"], 3, autonomy=1)
    assert fixed.next == "ask" and [q.id for q in fixed.questions] == ["d1", "d2", "d3"]
    assert len(fixed.questions[2].options) == 2  # a lone choice gets a second option
    again, _ = normalize_planner(plan(decisions=decisions), ["code", "ask"], 3, autonomy=1, answered=frozenset({"d1", "d2", "d3"}))
    assert again.next == "code" and again.questions == []
    by_title, _ = normalize_planner(plan(decisions=decisions), ["code", "ask"], 3, autonomy=1, answered=frozenset({"Title d1", "Title d2", "Title d3"}))
    assert by_title.next == "code"  # a re-plan that renumbered its decisions is not asked again
    after, _ = normalize_planner(plan(decisions=decisions), ["code", "ask"], 3, autonomy=1, asked_before=True)
    assert after.next == "code"  # the owner answered a round already: no more questions made from the list
    some, _ = normalize_planner(plan(decisions=decisions), ["code", "ask"], 3, autonomy=1, answered=frozenset({"d1"}))
    assert [q.id for q in some.questions] == ["d2", "d3"]


def test_without_an_ask_option_nothing_is_turned_into_questions():
    fixed, _ = normalize_planner(plan(decisions=[dec("d1", kind="product")]), ["code"], 3, autonomy=1)
    assert fixed.next == "code" and fixed.questions == []


def test_the_planner_that_already_asks_at_level_1_keeps_its_own_questions():
    out = plan(next="ask", questions=[question()], decisions=[dec("d1")])  # type: ignore[list-item]
    fixed, _ = normalize_planner(out, ["code", "ask"], 3, autonomy=1)
    assert fixed.next == "ask" and [q.id for q in fixed.questions] == ["q1"]


# ---- storage and the API -------------------------------------------------------------------------------------


def test_the_board_default_and_the_ticket_override(live):
    engine = ctx_of(live).engine
    assert autonomy.get_default(engine, "default") == 3
    seed(live, 500, "low")
    assert autonomy.effective(engine, 500) == 3  # no ticket value, no board value
    autonomy.set_default(engine, "default", 2)
    assert autonomy.effective(engine, 500) == 2  # the board default
    assert autonomy.set_ticket(engine, 500, 1) and autonomy.effective(engine, 500) == 1
    assert autonomy.set_ticket(engine, 500, None) and autonomy.effective(engine, 500) == 2  # null = the board default
    assert not autonomy.set_ticket(engine, 99999, 1)
    assert autonomy.effective(engine, 99999, "default") == 2  # not in the cache: the board's


def test_the_board_default_api(live):
    assert live.get(f"{R}/workflows/default/autonomy").json() == {"level": 3}
    assert live.put(f"{R}/workflows/default/autonomy", json={"level": 1}).json() == {"level": 1}
    assert live.get(f"{R}/workflows/default/autonomy").json() == {"level": 1}
    assert live.put(f"{R}/workflows/default/autonomy", json={"level": 4}).status_code == 422
    assert live.get(f"{R}/workflows/nope/autonomy").status_code == 404
    assert live.put(f"{R}/workflows/nope/autonomy", json={"level": 2}).status_code == 404


def test_the_ticket_api(live):
    seed(live, 501, "low")
    live.put(f"{R}/workflows/default/autonomy", json={"level": 2})
    assert live.get(f"{R}/issues/501/autonomy").json() == {"level": None, "effective": 2}
    assert live.put(f"{R}/issues/501/autonomy", json={"level": 1}).json() == {"level": 1, "effective": 1}
    assert live.put(f"{R}/issues/501/autonomy", json={"level": None}).json() == {"level": None, "effective": 2}
    assert live.put(f"{R}/issues/501/autonomy", json={"level": 0}).status_code == 422
    assert live.put(f"{R}/issues/9999/autonomy", json={"level": 1}).status_code == 404


def test_a_sync_keeps_the_ticket_level(live):
    seed(live, 502, "low")
    engine = ctx_of(live).engine
    autonomy.set_ticket(engine, 502, 1)
    run(ctx_of(live).runtime.sync_now())
    assert autonomy.get_ticket(engine, 502) == 1


def test_the_create_endpoints_set_the_level(live):
    one = live.post(f"{R}/issues", json={"title": "A ticket", "start": False, "workflow": "default", "autonomy": 1})
    assert one.status_code == 200, one.text
    engine = ctx_of(live).engine
    assert autonomy.get_ticket(engine, one.json()["number"]) == 1
    plain = live.post(f"{R}/issues", json={"title": "Another", "workflow": "default"}).json()["number"]
    assert autonomy.get_ticket(engine, plain) is None  # a machine or plain ticket: the board default
    batch = live.post(f"{R}/issues/batch", json={
        "workflow": "default", "autonomy": 2, "tasks": [
            {"key": "a", "title": "First"}, {"key": "b", "title": "Second", "autonomy": 1}]})
    assert batch.status_code == 200, batch.text
    got = {i["key"]: autonomy.get_ticket(engine, i["number"]) for i in batch.json()["items"]}
    assert got == {"a": 2, "b": 1}
    assert live.post(f"{R}/issues", json={"title": "Bad", "autonomy": 7}).status_code == 422


# ---- triage --------------------------------------------------------------------------------------------------


def test_the_triage_suggestion_carries_a_level_only_when_sure():
    boards = {"default"}
    good = {"board": "default", "reason": "r", "confidence": 0.9, "autonomy": 2, "autonomy_reason": "Vague ticket"}
    s = triage.parse_suggestion(good, boards)
    assert s is not None and s.autonomy == 2 and s.autonomy_reason == "Vague ticket"
    for bad in (None, 7, "2", True, 0):
        s = triage.parse_suggestion({**good, "autonomy": bad}, boards)
        assert s is not None and s.autonomy is None and s.autonomy_reason == ""
    s = triage.parse_suggestion({k: v for k, v in good.items() if not k.startswith("autonomy")}, boards)
    assert s is not None and s.autonomy is None
    assert "autonomy" in triage._output_schema()["properties"]


# ---- the brief ------------------------------------------------------------------------------------------------


def test_each_level_has_a_rule_for_the_brief():
    for level, words in ((3, "decide for me"), (2, "ask when it matters"), (1, "ask me everything")):
        assert words in autonomy_plan.RULES[level]


# ---- the engine, with the fake Planner ------------------------------------------------------------------------


def questions_step(h: Harness, n: int):
    return next((s for s in h.record(n).steps if s.review is not None and s.review.kind == "questions"), None)


def test_level_3_never_asks_in_a_run(tmp_path):
    async def main():
        h = Harness(tmp_path)  # the board default is 3
        await h.rt.start()
        n = h.issue("Pick a transport [fake:ask-options]")
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded" and questions_step(h, n) is None
        step = next(s for s in rec.steps if s.role == "planner")
        data = (h.paths.step_dir(str(n), rec.seq, step.id) / "decisions.json").read_text()
        assert "Which transport" in data and "SSE" in data  # the question became a decision
        await h.rt.stop()

    run(main())


def test_level_2_asks_only_the_product_decision_and_not_again_after_the_answer(tmp_path):
    async def main():
        h = Harness(tmp_path, autonomy=2)
        await h.rt.start()
        n = h.issue("Do a small thing")  # the fake Planner lists d1 (technical) and d2 (product)
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "waiting"
        step = questions_step(h, n)
        assert step is not None and [q.id for q in step.review.question_items] == ["d2"]
        assert step.review.questions == [step.review.question_items[0].question]
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["Return an error"]))
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded" and len([s for s in rec.steps if s.review is not None]) == 1
        await h.rt.stop()

    run(main())


def test_level_1_asks_every_decision(tmp_path):
    async def main():
        h = Harness(tmp_path, autonomy=1)
        await h.rt.start()
        n = h.issue("Do a small thing")
        await h.run_to_idle()
        step = questions_step(h, n)
        assert step is not None and [q.id for q in step.review.question_items] == ["d1", "d2"]
        assert all(len(q.options) >= 2 for q in step.review.question_items)
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["Extend the module in place", "Hide the section"]))
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        await h.rt.stop()

    run(main())


def test_a_ticket_level_wins_over_the_board_default_in_a_run(tmp_path):
    async def main():
        h = Harness(tmp_path, autonomy=1)
        await h.rt.start()
        n = h.issue("Do a small thing")
        await h.rt.sync_now()
        autonomy.set_ticket(h.engine, n, 3)
        await h.run_to_idle()
        assert h.record(n).status == "succeeded" and questions_step(h, n) is None
        await h.rt.stop()

    run(main())


def test_structured_questions_round_trip_with_the_answer(tmp_path):
    async def main():
        h = Harness(tmp_path, autonomy=2)
        await h.rt.start()
        n = h.issue("Pick a transport [fake:ask-options]")
        await h.run_to_idle()
        step = questions_step(h, n)
        assert step is not None
        q = step.review.question_items[0]
        assert q.recommended == "sse" and [o.label for o in q.options] == ["SSE", "WebSocket"]
        md = (h.paths.step_dir(str(n), 1, step.id) / "output.md").read_text()
        assert "(recommended)" in md
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["ws"]))  # an option id
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded"
        planners = [s for s in rec.steps if s.role == "planner"]
        assert len(planners) == 2
        await h.rt.stop()

    run(main())


def test_an_old_string_question_still_waits_for_an_answer(tmp_path):
    async def main():
        h = Harness(tmp_path, autonomy=2)
        await h.rt.start()
        n = h.issue("Pick a format [fake:ask]")
        await h.run_to_idle()
        step = questions_step(h, n)
        assert step is not None and len(step.review.questions) == 2
        assert all(q.options == [] for q in step.review.question_items)
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["ISO", "UTC"]))
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        await h.rt.stop()

    run(main())


@pytest.mark.parametrize("level", [1, 2, 3])
def test_the_brief_names_the_level(tmp_path, level):
    async def main():
        h = Harness(tmp_path, autonomy=level)
        await h.rt.start()
        n = h.issue("Do a small thing")
        await h.run_to_idle()
        rec = h.record(n)
        planner = next(s for s in rec.steps if s.role == "planner")
        prompt = (h.paths.step_dir(str(n), rec.seq, planner.id) / "prompt.md").read_text()
        assert f"Autonomy level {level}." in prompt
        await h.rt.stop()

    run(main())
