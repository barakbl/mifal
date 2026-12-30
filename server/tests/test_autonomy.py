"""Issue #622: the autonomy dial: storage, API, triage, the Planner's brief, normalize_planner and the engine."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from api_helpers import R, ctx_of
from engine_stubs import Harness
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import seed

from mifal import autonomy, autonomy_plan, ticket_questions, triage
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
        assert "mifal would pick: SSE, because" in md and "(recommended)" not in md  # #1474: the pick comes last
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


# ---- #1474: a decision that becomes a question is written in the shape of a question ----------------------------


def asked(**kw: Any) -> dict[str, Any]:
    return {
        "where_we_are": "The page shows a list.", "what": "The list can be empty. The ticket does not say what to show.",
        "why_matters": "Owners see this page every day.", "question": "What should the page show for an empty list?",
        "options": [
            {"id": "empty", "label": "An empty state", "you_get": "a calm page.", "catch": "a mistake is not pointed out."},
            {"id": "error", "label": "An error", "you_get": "a clear sign.", "catch": "an empty list is not always wrong."},
        ],
        "recommended": "empty", "recommended_why": "it is the least surprising.", "reversible": False, "change_note": "the page is public.",
        **kw,
    }


def test_a_decision_with_ask_becomes_that_question_and_never_its_title():
    d = dec("d2", kind="product", ask=PlannerQuestion.model_validate(asked()))
    q = autonomy_plan.question_for(d)
    assert q.id == "d2" and q.question == "What should the page show for an empty list?" and q.about == "Title d2"
    assert q.where_we_are and q.options[0].you_get and q.recommended == "empty" and q.reversible is True  # the decision's own value
    bare = autonomy_plan.question_for(dec("d3", kind="product", ask=PlannerQuestion(question="Title d3")))
    assert bare.question == 'Which choice should the plan make for "Title d3"?' and bare.question != "Title d3"
    assert autonomy_plan.question_for(dec("d4")).question == 'Which choice should the plan make for "Title d4"?'


@pytest.mark.parametrize("level", [1, 2])
def test_normalize_planner_asks_the_written_question_at_levels_1_and_2(level):
    decisions = [dec("d1", kind="product", ask=PlannerQuestion.model_validate(asked())), dec("d2", kind="product")]
    fixed, _ = normalize_planner(plan(decisions=decisions), ["code", "ask"], 3, autonomy=level)
    assert fixed.next == "ask" and [q.id for q in fixed.questions] == ["d1", "d2"]
    assert fixed.questions[0].question == "What should the page show for an empty list?"
    assert fixed.questions[1].question == 'Which choice should the plan make for "Title d2"?'
    assert all(q.question != d.title for q, d in zip(fixed.questions, decisions))


@pytest.mark.parametrize("level", [1, 2])
def test_next_ask_with_no_questions_asks_the_decisions_written_in_ask(level):
    """A Planner that follows the rules (`next=ask`, the questions only in each decision's `ask`) is still asked."""
    decisions = [dec("d1", kind="product", ask=PlannerQuestion.model_validate(asked())), dec("d2", kind="product"), dec("d3", risk="low")]
    out = plan(next="ask", questions=[], decisions=decisions)
    fixed, note = normalize_planner(out, ["code", "ask"], 3, autonomy=level)
    assert fixed.next == "ask" and note is not None and "go to the owner" in note
    expected = ["d1", "d2"] if level == 2 else ["d1", "d2", "d3"]
    assert [q.id for q in fixed.questions] == expected
    assert fixed.questions[0].question == "What should the page show for an empty list?"
    done, _ = normalize_planner(out, ["code", "ask"], 3, autonomy=level, answered=frozenset({"d1", "d2", "d3"}))
    assert done.next == "code" and done.questions == []  # nothing pending: the old downgrade stays
    later, _ = normalize_planner(out, ["code", "ask"], 3, autonomy=level, asked_before=True)
    assert later.next == "code" and later.questions == []
    no_ask, _ = normalize_planner(out, ["code"], 3, autonomy=level)
    assert no_ask.next == "code"


@pytest.mark.parametrize("nxt", ["ask", "code"])
@pytest.mark.parametrize("level", [1, 2])
def test_ticket_questions_do_not_hide_the_decision_questions(level, nxt):
    """The brief puts the ticket's open question in `questions`; the decisions' questions are asked next to it, once."""
    open_q = ticket_questions.TicketQuestion("tq1", "Which format?", "open")
    mine = PlannerQuestion(id="tq1", question="Which format should the export have?")
    decisions = [
        dec("d1", kind="product", ask=PlannerQuestion.model_validate(asked())), dec("d2", kind="product"),
        dec("d3", kind="product", question="Which format?"),  # the ticket's question again: not asked twice
    ]
    out = plan(next=nxt, questions=[mine] if nxt == "ask" else [], decisions=decisions)
    fixed, _ = normalize_planner(out, ["code", "ask"], 3, autonomy=level, ticket_open=[open_q])
    assert fixed.next == "ask" and [q.id for q in fixed.questions] == ["tq1", "d1", "d2"]
    assert fixed.questions[0].question == ("Which format should the export have?" if nxt == "ask" else "Which format?")
    assert fixed.questions[1].question == "What should the page show for an empty list?"
    later, _ = normalize_planner(out, ["code", "ask"], 3, autonomy=level, asked_before=True, ticket_open=[open_q])
    assert [q.id for q in later.questions] == ["tq1"]  # the ticket's own question is still asked


@pytest.mark.parametrize("level", [1, 2])
def test_a_free_question_of_the_planner_keeps_company_with_the_decisions_that_wrote_an_ask(level):
    own = PlannerQuestion(id="q1", question="Which transport?")
    decisions = [dec("d1", kind="product", ask=PlannerQuestion.model_validate(asked())), dec("d2", kind="product")]
    fixed, _ = normalize_planner(plan(next="ask", questions=[own], decisions=decisions), ["code", "ask"], 3, autonomy=level)
    assert fixed.next == "ask" and [q.id for q in fixed.questions] == ["q1", "d1"]  # d2 wrote no ask: as before


def test_a_question_at_level_3_keeps_its_reason_in_the_decision():
    out = plan(next="ask", questions=[PlannerQuestion.model_validate({**asked(), "id": "q1"})], decisions=[])
    fixed, _ = normalize_planner(out, ["code", "ask"], 3, autonomy=3)
    assert fixed.questions == [] and fixed.decisions[0].reason == "it is the least surprising." and fixed.decisions[0].reversible is False


@pytest.mark.parametrize("level", [1, 2])
def test_a_run_at_level_1_and_2_asks_the_full_shape_and_does_not_store_ask(tmp_path, level):
    from mifal import question_shape

    async def main():
        h = Harness(tmp_path, autonomy=level)
        await h.rt.start()
        n = h.issue("Do a small thing")  # the fake Planner writes the question of d1 and d2
        await h.run_to_idle()
        step = questions_step(h, n)
        assert step is not None
        items = step.review.question_items
        assert [q.id for q in items] == (["d2"] if level == 2 else ["d1", "d2"])
        for q in items:
            assert question_shape.problems(q) == [] and q.question.endswith("?") and q.about
            assert q.question not in (q.about, "Behaviour when the input is empty")
        planner = next(s for s in h.record(n).steps if s.role == "planner")
        folder = h.paths.step_dir(str(n), 1, planner.id)
        assert all("ask" not in d for d in __import__("json").loads((folder / "decisions.json").read_text()))
        assert all("ask" not in d for d in __import__("json").loads((folder / "planner.json").read_text())["decisions"])
        assert not any(resumed for resumed, _ in h.agents.limits_seen)  # a full question needs no repair
        await h.rt.stop()

    run(main())


def test_the_planner_schema_takes_ask_on_a_decision_only_when_it_can_ask():
    def has_ask(options: list[str]) -> bool:
        return "ask" in planner_schema(options, 3)["properties"]["decisions"]["items"]["properties"]

    assert has_ask(["code", "ask"]) and not has_ask(["code"])
    ask = planner_schema(["code", "ask"], 3)["properties"]["decisions"]["items"]["properties"]["ask"]["properties"]
    assert "id" not in ask and "reversible" not in ask and "you_get" in ask["options"]["items"]["properties"]


# ---- #1580: the shape of #1472: decisions without a title, `next: ask`, no free questions ------------------------


def ask_decision(i: str, question: str, **kw: Any) -> dict[str, Any]:
    return {
        "id": i, "choice": "The first option", "alternatives": ["The second"], "reason": "Because.", "risk": "medium",
        "reversible": True, "kind": "product",
        "ask": {"question": question, "recommended": "a", "options": [
            {"id": "a", "label": "The first option", "you_get": "It is simple", "catch": "It is slow"},
            {"id": "b", "label": "The second", "you_get": "It is fast", "catch": "It is hard"}]},
        **kw,
    }


def planner_ask(decisions: list[dict[str, Any]]) -> dict[str, Any]:
    from test_phase5_runtime import planner_rule

    return planner_rule(next="ask", questions=[], decisions=decisions)


def test_decisions_without_titles_still_reach_the_owner_at_level_2(tmp_path):
    async def main():
        decisions = [ask_decision("d1", "Which transport should it use?"), ask_decision("d2", "Where does the cache live?")]
        h = Harness(tmp_path, autonomy=2, responses=[planner_ask(decisions)])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        assert h.record(n).status == "waiting"
        step = questions_step(h, n)
        assert step is not None and [q.question for q in step.review.question_items] == [
            "Which transport should it use?", "Where does the cache live?",
        ]
        assert not [e for e in h.events(n) if "were dropped" in e["message"] or "without questions" in e["message"]]
        await h.rt.stop()

    run(main())


def test_a_dropped_decision_and_an_ask_without_questions_are_warnings(tmp_path):
    async def main():
        stub = {"id": "d1", "choice": "placeholder", "reason": "x"}
        h = Harness(tmp_path, autonomy=2, responses=[planner_ask([stub])])
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        warnings = [e["message"] for e in h.events(n) if e["type"] == "warning"]
        assert any("1 decision(s) of the plan were dropped" in m for m in warnings), warnings
        assert any("asked the person without questions" in m for m in warnings), warnings
        await h.rt.stop()

    run(main())
