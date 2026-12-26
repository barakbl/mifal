"""Issue #1473: the Dashboard blocks "Are the recommendations good?" and "Are the questions clear?" with made-up questions."""

from __future__ import annotations

import random

from test_blind_pick import NOW, q

from mifal import blind_pick, dashboard_questions as dq
from mifal.schemas import StepReview


def done(opt: str, *, rec: str = "a", not_sure: str | None | bool = False, assistant: str | None = None, final: str | None = None,
         text: str | None = None, measured: bool = True, shaped: bool = True, late: bool = False):
    item = q("q1", rec=rec)
    if not shaped:
        item = item.model_copy(update={"where_we_are": "", "what": "", "why_matters": "", "options": [o.model_copy(update={"you_get": "", "catch": ""}) for o in item.options]})
    r = StepReview(kind="questions", questions=["Which one?"], question_items=[item], answered_at=NOW)
    r.picks = blind_pick.start_round(r, NOW, random.Random(1))
    if assistant:
        blind_pick.lock_assistant(r, 1, [{"question": "q1", "option": assistant, "why": "w"}], False, NOW)
    if not_sure is not False:
        blind_pick.reveal(r, 1, "q1", not_sure if isinstance(not_sure, str) else None, NOW)
    state = blind_pick.put_first(r, 1, [("q1", None if text else opt, text)], NOW)
    if state == "compare":
        blind_pick.put_final(r, 1, [("q1", final, None)] if final else [], NOW)
    r.picks.measured = measured
    return ("o/r", "1", 1, r)


def many(n: int, **kw):
    return [done(**kw) for _ in range(n)]


def test_no_data_is_too_early_and_empty():
    out = dq.compute([])
    assert out["recommendations"]["too_early"] and out["recommendations"]["measured"] == 0
    assert out["recommendations"]["random_share"] is None and out["clarity"]["sentence"] == "too early to say"


def test_under_20_says_too_early_over_20_counts_agreement_next_to_chance():
    few = dq.compute(many(5, opt="a"))["recommendations"]
    assert few["too_early"] and few["same_as_mifal"]["count"] == 5
    rows = many(15, opt="a") + many(10, opt="b")
    r = dq.compute(rows)["recommendations"]
    assert not r["too_early"] and r["measured"] == 25 and r["same_as_mifal"]["count"] == 15
    assert abs(r["random_share"] - 1 / 3) < 0.01
    assert len(r["same_as_mifal"]["items"]) == 15 and r["same_as_mifal"]["items"][0]["question_id"] == "q1"


def test_who_changed_whose_mind_and_who_differed():
    rows = [
        done("b", final="a"),                       # mifal changed the mind
        done("b", assistant="c", final="c"),        # the assistant changed it
        done("b", assistant="a"),                   # kept a different pick; mifal and assistant agree: only the owner differs
        done("a", assistant="c", final="c"),        # only the assistant differs; the owner switched to it
        done("a", assistant="b"),                   # only the assistant differs; kept
        done("b", assistant="c"),                   # all three differ
    ]
    r = dq.compute(rows)["recommendations"]
    assert r["mifal_changed_mind"]["count"] == 1 and r["assistant_changed_mind"]["count"] == 2
    assert r["kept_different"]["count"] == 3
    w = r["who_differed"]
    assert (w["only_owner"]["count"], w["only_assistant"]["count"], w["all"]["count"], w["only_mifal"]["count"]) == (1, 2, 2, 0)


def test_not_sure_is_never_agreed_or_different_and_own_words_are_their_own_group():
    rows = [done("a", not_sure=True), done("b", not_sure="unclear"), done("x", text="my own way")]
    out = dq.compute(rows)
    r = out["recommendations"]
    assert r["measured"] == 1 and r["same_as_mifal"]["count"] == 0  # only the own-words question counts; not the two not-sure ones
    c = out["clarity"]
    assert c["not_sure"]["count"] == 2 and c["own_words"]["count"] == 1
    assert c["reasons"]["unclear"]["count"] == 1 and c["reasons"]["not_given"]["count"] == 1
    assert c["reasons"]["unclear"]["items"][0]["answers"] == ["Label a", "Label b", "Label c"]


def test_each_reason_gives_its_sentence_under_20_nothing():
    for reason, words in (("unclear", "clearer words"), ("cant_choose", "do not show the difference"), ("dont_care", "decide such things alone")):
        rows = many(21, opt="a", not_sure=reason)
        c = dq.compute(rows)["clarity"]
        assert not c["too_early"] and words in c["sentence"], reason
        assert dq.compute(rows[:3])["clarity"]["sentence"] == "too early to say"
    c = dq.compute(many(21, opt="a", not_sure=True))["clarity"]
    assert c["sentence"] == "No reason was given yet." and c["reasons"]["not_given"]["count"] == 21


def test_old_and_new_format_are_counted_apart():
    c = dq.compute(many(2, opt="a", shaped=False) + many(3, opt="a", shaped=True, not_sure=True))["clarity"]
    assert c["by_shape"]["old"]["questions"]["count"] == 2
    assert {k: v["count"] for k, v in c["by_shape"]["new"].items()} == {"questions": 3, "not_sure": 3, "own_words": 0}
    assert len(c["by_shape"]["new"]["not_sure"]["items"]) == 3 and c["not_sure"]["per_week"][0]["count"] == 3 and len(c["not_sure"]["per_week"][0]["items"]) == 3


def test_not_measured_and_not_counted_rounds_are_left_out_of_both_blocks():
    one_step = done("b", measured=False)
    marked = done("b")
    marked[3].picks.questions[0].not_counted = "not_in_question"
    r = StepReview(kind="questions", questions=["Which one?"], question_items=[q("q1")], answered_at=NOW)
    r.picks = blind_pick.start_round(r, NOW, random.Random(1))
    blind_pick.put_first(r, 1, [("q1", "b", None)], NOW)
    blind_pick.ask_again(r, 1, "q1", "A new fact.", NOW)
    blind_pick.put_first(r, 2, [("q1", "a", None)], NOW)
    asked_again = ("o/r", "1", 1, r)
    out = dq.compute([one_step, marked, asked_again])
    assert out["recommendations"]["measured"] == 0 and out["clarity"]["asked"] == 1  # the new round of the question asked again is asked, anchored by what the owner saw
    assert out["recommendations"]["not_counted"]["count"] == 2  # the marked one and the earlier round of the one asked again; the one-step answer is simply not measured
    assert {i["why"] for i in out["recommendations"]["not_counted"]["items"]} == {"not_in_question", "missing_fact"}


def test_the_old_answers_are_the_marked_before_group():
    item = q("q1", rec="a")
    old = StepReview(kind="questions", questions=["x"], question_items=[item], answers=["a"], answered_at=NOW)
    old2 = StepReview(kind="questions", questions=["x"], question_items=[item], answers=["Label b"], answered_at=NOW)
    words = StepReview(kind="questions", questions=["x"], question_items=[item], answers=["something else"], answered_at=NOW)
    out = dq.compute([("o/r", "1", 1, x) for x in (old, old2, words)])
    assert out["recommendations"]["before"]["count"] == 1 and out["recommendations"]["before"]["total"] == 3
    assert out["recommendations"]["measured"] == 0 and out["clarity"]["own_words"]["count"] == 1


def test_an_open_round_moves_no_number_and_shows_no_first_pick():
    for state_of in ("first", "compare"):
        r = done("b")[3]
        r.picks.state = state_of
        r.picks.questions[0].not_counted = "not_in_question"
        r.picks.earlier.append(r.picks.questions[0].model_copy(update={"not_counted": "missing_fact"}))
        out = dq.compute([("o/r", "1", 1, r)])
        assert out["recommendations"]["measured"] == 0 and out["clarity"]["asked"] == 0
        assert out["recommendations"]["not_counted"]["count"] == 0, state_of


def test_the_managers_answers_are_not_in_the_before_group():
    item = q("q1", rec="a")
    mine = StepReview(kind="questions", questions=["x"], question_items=[item], answers=["a"], answered_at=NOW, answer_source="ui")
    auto = StepReview(kind="questions", questions=["x"], question_items=[item], answers=["a"], answered_at=NOW, answer_source="manager")
    out = dq.compute([("o/r", "1", 1, x) for x in (mine, auto)])
    assert out["recommendations"]["before"]["total"] == 1


def test_an_assistant_pick_made_after_mifals_pick_was_shown_is_not_counted():
    r = StepReview(kind="questions", questions=["x"], question_items=[q("q1", rec="a")], answered_at=NOW)
    r.picks = blind_pick.start_round(r, NOW, random.Random(1))
    blind_pick.reveal(r, 1, "q1", None, NOW)
    blind_pick.lock_assistant(r, 1, [{"question": "q1", "option": "c", "why": "w"}], False, NOW)
    assert r.picks.questions[0].seen_assistant == "mifal_pick"
