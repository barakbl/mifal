"""Issue #1473: answer first, then the picks. The module (`blind_pick`) and the engine's round (`answer_picks`)."""

from __future__ import annotations

import asyncio
import random
from types import SimpleNamespace
from typing import Any

import pytest
from engine_stubs import Harness

from mifal import blind_pick, question_shape
from mifal.blind_pick import PickError
from mifal.runtime.engine import NotWaiting
from mifal.runtime.runindex import save_record
from mifal.schemas import AnswerReviewRequest, PickFact, PlannerQuestion, QuestionOption, StepReview

NOW = "2026-12-26T10:00:00+00:00"


def q(qid: str = "q1", rec: str | None = "a", **kw: Any) -> PlannerQuestion:
    opts = [
        QuestionOption(id=i, label=f"Label {i}", you_get=f"You get {i}.", catch=f"Catch of {i}.") for i in ("a", "b", "c")
    ]
    base: dict[str, Any] = dict(
        id=qid, question="Which one?", options=opts, recommended=rec, recommended_why="It can be undone." if rec else "",
        where_we_are="Here.", what="What.", why_matters="Why.", reversible=True,
    )
    return PlannerQuestion(**{**base, **kw})


def review(*items: PlannerQuestion) -> StepReview:
    items = items or (q(),)
    r = StepReview(kind="questions", questions=[i.question for i in items], question_items=list(items))
    r.picks = blind_pick.start_round(r, NOW, random.Random(3))
    return r


def first(r: StepReview, *picks: tuple[str, str], seen: str = "nothing") -> str:
    return blind_pick.put_first(r, r.picks.round, [(a, b, None) for a, b in picks], NOW, seen=seen)


# ---- no trace before the first pick -----------------------------------------------------------------------


def test_the_recommendation_is_hidden_until_the_first_pick_or_not_sure():
    r = review(q("q1"), q("q2"))
    red = blind_pick.redact_review(r, True)
    for item in red.question_items:
        assert item.recommended is None and item.recommended_why == "" and item.recommended_facts == []
    assert [o.id for o in red.question_items[0].options] == r.picks.questions[0].order
    assert blind_pick.view(r, True)["questions"][0]["mifal"] is None
    assert r.question_items[0].recommended == "a"  # the stored question is not touched
    blind_pick.reveal(r, 1, "q1", None, NOW)
    red = blind_pick.redact_review(r, True)
    assert red.question_items[0].recommended == "a" and red.question_items[1].recommended is None


def test_the_text_for_github_has_no_pick():
    from mifal.runtime.roles import render_review_md

    r = review()
    text = render_review_md(r, None)
    assert "mifal would pick" not in text and "(recommended)" not in text
    assert "mifal would pick" in question_shape.markdown(r.question_items[0])  # and it did before


def test_the_order_is_random_and_the_same_everywhere():
    orders = set()
    for seed in range(20):
        r = StepReview(kind="questions", questions=["x"], question_items=[q()])
        r.picks = blind_pick.start_round(r, NOW, random.Random(seed))
        orders.add(tuple(r.picks.questions[0].order))
        assert sorted(r.picks.questions[0].order) == ["a", "b", "c"]
    assert len(orders) > 2
    r = review()
    assert [o["id"] for o in blind_pick.view(r, True)["questions"][0]["options"]] == r.picks.questions[0].order


def test_an_assistant_does_not_read_the_first_pick_before_its_own_lock():
    r = review()
    first(r, ("q1", "b"))
    assert blind_pick.view(r, True)["questions"][0]["first"]["option"] == "b"
    assert blind_pick.view(r, False)["questions"][0]["first"] is None
    assert blind_pick.redact_review(r, False).picks.questions[0].first is None
    assert blind_pick.redact_review(r, False).question_items[0].recommended is None
    blind_pick.lock_assistant(r, 1, None, True, NOW)  # says it gives none
    assert blind_pick.view(r, False)["questions"][0]["first"]["option"] == "b"


# ---- the second screen --------------------------------------------------------------------------------------


def test_all_the_same_is_sent_at_once():
    r = review(q("q1"), q("q2", rec="b"))
    assert first(r, ("q1", "a")) == "wait"
    assert first(r, ("q2", "b")) == "send"
    assert r.picks.state == "sent" and blind_pick.answers(r) == ["Label a", "Label b"]
    assert blind_pick.lines_of_view(blind_pick.view(r, True))[0].startswith("q1: mifal picked the same")


def test_one_different_goes_to_the_second_screen_and_keep_or_switch_is_final():
    r = review(q("q1"), q("q2"))
    assert first(r, ("q1", "a"), ("q2", "c")) == "compare"
    lines = blind_pick.lines_of_view(blind_pick.view(r, True))
    assert any("mifal picked the same" in x for x in lines)
    why = next(x for x in lines if "Why:" in x)
    assert why.strip() == "Why: It can be undone."  # exactly the stored text
    assert any("The catch of your pick: Catch of c." in x for x in lines)
    assert any("You get: You get c." in x for x in lines)
    assert blind_pick.put_final(r, 1, [("q2", "a", None)], NOW) == ["Label a", "Label a"]
    assert r.picks.questions[1].changed_by == "mifal" and r.picks.questions[0].changed_by is None
    assert r.picks.questions[1].first.option == "c"  # the first pick is never changed


def test_keep_mine_sends_the_first_pick():
    r = review()
    assert first(r, ("q1", "b")) == "compare"
    assert blind_pick.put_final(r, 1, [], NOW) == ["Label b"]
    assert r.picks.questions[0].changed_by is None


def test_own_words_are_a_group_of_their_own_and_differ():
    r = review()
    assert blind_pick.put_first(r, 1, [("q1", None, "something else")], NOW) == "compare"
    assert r.picks.questions[0].first.text == "something else" and r.picks.questions[0].first.option is None
    assert blind_pick.put_final(r, 1, [], NOW) == ["something else"]


def test_a_question_without_a_recommendation_has_no_second_screen():
    r = review(q("q1", rec=None))
    assert first(r, ("q1", "b")) == "send"
    assert blind_pick.view(r, True)["questions"][0]["mifal"] is None


def test_a_text_that_is_an_option_label_is_that_option():
    r = review()
    blind_pick.put_first(r, 1, [("q1", None, "label a")], NOW)
    assert r.picks.questions[0].first.option == "a"


def test_not_sure_shows_the_pick_and_is_not_counted_as_agreed():
    r = review()
    blind_pick.reveal(r, 1, "q1", None, NOW)
    blind_pick.reveal(r, 1, "q1", "cant_choose", NOW)  # the reason may come later
    assert r.picks.questions[0].reason == "cant_choose" and r.picks.questions[0].not_sure
    assert first(r, ("q1", "a")) == "send"  # the same pick still goes at once
    assert r.picks.questions[0].seen_first == "mifal_pick"
    with pytest.raises(PickError) as e:
        blind_pick.reveal(review(), 1, "q1", "nonsense", NOW)
    assert e.value.code == "bad_reason"


def test_a_different_pick_after_not_sure_still_gets_the_second_screen():
    r = review()
    blind_pick.reveal(r, 1, "q1", "unclear", NOW)
    assert first(r, ("q1", "c")) == "compare"


def test_two_devices_the_first_writer_wins_and_a_stale_round_is_refused():
    r = review()
    first(r, ("q1", "b"))
    with pytest.raises(PickError) as e:
        first(r, ("q1", "c"))
    assert e.value.code == "first_set"
    first(r, ("q1", "b"))  # the same pick again is nothing
    with pytest.raises(PickError) as e:
        blind_pick.put_final(r, 7, [], NOW)
    assert e.value.code == "stale_round"
    with pytest.raises(PickError) as e:
        blind_pick.put_first(r, 7, [("q1", "b", None)], NOW)
    assert e.value.code == "stale_round"


def test_the_run_gets_the_final_picks_whatever_order_was_shown():
    for seed in range(6):
        r = StepReview(kind="questions", questions=["x", "y"], question_items=[q("q1"), q("q2", rec="c")])
        r.picks = blind_pick.start_round(r, NOW, random.Random(seed))
        first(r, ("q1", "b"), ("q2", "c"))
        assert blind_pick.put_final(r, 1, [("q1", "a", None)], NOW) == ["Label a", "Label c"]


# ---- the assistant ------------------------------------------------------------------------------------------


ASSISTANT = [{"question": "q1", "option": "c", "why": "Simplest.", "catches": {"b": "Slow."}}]


def test_the_assistant_locks_once_and_is_shown_after_the_first_pick():
    r = review()
    blind_pick.lock_assistant(r, 1, ASSISTANT, False, NOW)
    assert r.picks.questions[0].assistant.late is False
    assert blind_pick.view(r, True)["questions"][0]["assistant"] is None  # not before the owner's first pick
    with pytest.raises(PickError) as e:
        blind_pick.lock_assistant(r, 1, [{**ASSISTANT[0], "option": "b"}], False, NOW)
    assert e.value.code == "locked"
    with pytest.raises(PickError):
        blind_pick.lock_assistant(r, 1, None, True, NOW)  # not even "no pick" after a pick
    assert first(r, ("q1", "b")) == "compare"
    v = blind_pick.view(r, True)["questions"][0]
    assert v["assistant"]["option"] == "c" and v["assistant"]["why"] == "Simplest."
    assert v["assistant"]["catch"] == "Slow."  # the catch locked for the owner's option
    text = "\n".join(blind_pick.lines_of_view(blind_pick.view(r, True)))
    assert "locked at" in text and "before your answer" in text


def test_the_assistant_differing_alone_gets_the_second_screen_and_agreeing_with_mifal_says_not_proof():
    r = review()
    blind_pick.lock_assistant(r, 1, [{**ASSISTANT[0], "option": "a"}], False, NOW)
    assert first(r, ("q1", "b")) == "compare"
    assert "same kind of model" in "\n".join(blind_pick.lines_of_view(blind_pick.view(r, True)))
    r = review(q(rec="b"))
    blind_pick.lock_assistant(r, 1, ASSISTANT, False, NOW)
    assert first(r, ("q1", "b")) == "compare"  # only the assistant differs
    assert blind_pick.switch_targets(r) == [("assistant", "your assistant")]
    assert blind_pick.put_final(r, 1, blind_pick.final_for(r, "assistant"), NOW) == ["Label c"]
    assert r.picks.questions[0].changed_by == "assistant"


def test_a_late_pick_is_shown_but_never_counted():
    r = review(q(rec="b"))
    first(r, ("q1", "b"))  # the same as mifal: sent
    r = review(q(rec="a"))
    first(r, ("q1", "a"))
    r = review(q(rec="a"), q("q2", rec="a"))
    first(r, ("q1", "a"))
    blind_pick.lock_assistant(r, 1, [ASSISTANT[0]], False, NOW)
    v = r.picks.questions[0].assistant
    assert v.late is True
    assert blind_pick.differing(r, r.picks.questions[0]) is False  # a late pick does not make the owner differ
    assert first(r, ("q2", "a")) == "send"
    shown = blind_pick.view(r, True)["questions"][0]["assistant"]
    assert shown["late"] is True


def test_an_assistant_without_a_pick_opens_the_picks():
    r = review()
    blind_pick.lock_assistant(r, 1, None, True, NOW)
    assert r.picks.assistant_state == "none"
    with pytest.raises(PickError):
        blind_pick.lock_assistant(r, 1, ASSISTANT, False, NOW)


def test_a_pick_needs_a_reason_and_a_real_option():
    for bad in ({**ASSISTANT[0], "why": " "}, {**ASSISTANT[0], "option": "zz"}, {**ASSISTANT[0], "question": "q9"}):
        with pytest.raises(PickError):
            blind_pick.lock_assistant(review(), 1, [bad], False, NOW)


# ---- facts first --------------------------------------------------------------------------------------------


def test_a_fact_that_is_not_in_the_question_is_a_problem_and_then_the_reason_is_left_out():
    good = q(recommended_why="Ticket 12 waits for this.", what="Ticket 12 waits for this one.",
             recommended_facts=[PickFact(claim="Ticket 12 waits", part="what", quote="ticket 12 waits")])
    assert question_shape.fact_problems(good) == []
    bad = good.model_copy(update={"what": "Nothing waits."})
    found = question_shape.fact_problems(bad)
    assert found and found[0].startswith("fact:")
    assert question_shape.fact_problems(good.model_copy(update={"recommended_facts": [PickFact(claim="x", part="what", quote="y")]}))
    assert question_shape.fact_problems(good.model_copy(update={"recommended_facts": [PickFact(claim="Ticket 12 waits", part="nope", quote="y")]}))
    kept = question_shape.drop_unproven([bad, good])
    assert kept[0].recommended_why == "" and kept[0].recommended_facts == [] and kept[0].recommended == "a"
    assert kept[1].recommended_why == good.recommended_why
    assert any(x.startswith("fact:") for x in question_shape.problems(bad))  # it joins the one repair


def test_asking_again_keeps_the_first_round_and_does_not_count_it():
    r = review()
    first(r, ("q1", "b"))
    blind_pick.ask_again(r, 1, "q1", "Ticket 12 waits for this.", NOW)
    assert r.picks.round == 2 and r.picks.state == "first"
    assert "Ticket 12 waits for this." in r.question_items[0].what
    old = r.picks.earlier[0]
    assert old.not_counted == "missing_fact" and old.first.option == "b"
    assert r.picks.questions[0].first is None and r.picks.questions[0].order == old.order
    assert blind_pick.view(r, True)["questions"][0]["mifal"] is None  # hidden again until the new first pick
    with pytest.raises(PickError):
        blind_pick.ask_again(r, 1, "q1", "late", NOW)  # the old round number is stale


def test_this_wasnt_in_the_question_marks_the_round():
    r = review()
    first(r, ("q1", "b"))
    blind_pick.not_in_question(r, 1, "q1")
    assert r.picks.questions[0].not_counted == "not_in_question"


def test_a_one_step_answer_is_stored_as_not_measured():
    r = review()
    blind_pick.mark_unmeasured(r, ["b"], "github", NOW)
    rnd = r.picks
    assert rnd.measured is False and rnd.state == "sent" and rnd.questions[0].final.option == "b"
    assert rnd.questions[0].first is None and rnd.questions[0].seen_first == "not_known"


# ---- the engine ---------------------------------------------------------------------------------------------


def questions_step(h: Harness, n: int):
    return next((s for s in h.record(n).steps if s.review is not None and s.review.kind == "questions"), None)


def _engine_run(tmp_path, body, **kw):
    async def main():
        h = Harness(tmp_path, autonomy=1, runtime_settings={"answer_first": kw.pop("on", True)})
        await h.rt.start()
        n = h.issue("Do a small thing")
        await h.run_to_idle()
        try:
            await body(h, n)
        finally:
            await h.rt.stop()

    asyncio.run(main())


def test_with_the_setting_on_a_question_has_a_round_and_the_run_gets_the_final_picks(tmp_path):
    async def body(h, n):
        step = questions_step(h, n)
        rnd = step.review.picks
        assert rnd is not None and rnd.state == "first" and len(rnd.questions) == 2
        ids = [x.id for x in rnd.questions]
        a, b = (next(o.id for o in qi.options if o.id != qi.recommended) for qi in step.review.question_items)
        await h.rt.answer_picks(n, "first", {"round": 1, "picks": [{"question": ids[0], "option": a}, {"question": ids[1], "option": b}]})
        assert questions_step(h, n).review.picks.state == "compare" and h.record(n).status == "waiting"
        keep = [{"question": ids[0], "option": a}]
        await h.rt.answer_picks(n, "final", {"round": 1, "picks": keep})
        done = questions_step(h, n).review
        assert done.picks.state == "sent" and done.answered_at
        assert done.answers[0] == next(o.label for o in done.question_items[0].options if o.id == a) and done.picks.measured is True
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"

    _engine_run(tmp_path, body)


def test_with_the_setting_off_nothing_changes(tmp_path):
    async def body(h, n):
        step = questions_step(h, n)
        assert step.review.picks is None
        assert step.review.question_items[0].recommended is not None
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["x", "y"]))

    _engine_run(tmp_path, body, on=False)


def test_the_old_answer_route_is_one_step_and_not_measured(tmp_path):
    async def body(h, n):
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["Return an error", "Hide the section"]))
        done = questions_step(h, n).review
        assert done.picks.measured is False and done.picks.state == "sent" and done.picks.questions[0].final is not None

    _engine_run(tmp_path, body)


def test_the_served_run_and_step_have_no_pick_before_the_first_pick(tmp_path):
    async def body(h, n):
        step = questions_step(h, n)
        shown = blind_pick.redact_record(h.record(n), True)
        review = next(s.review for s in shown.steps if s.review is not None and s.review.kind == "questions")
        assert all(x.recommended is None and x.recommended_why == "" for x in review.question_items)
        hide = blind_pick.hidden_in_record(h.record(n), True)
        assert hide == {x.id for x in step.review.question_items}
        planner = next(s for s in h.record(n).steps if s.role == "planner")
        out = blind_pick.redact_planner(h._planner_output(planner) if hasattr(h, "_planner_output") else None, hide)
        assert out is None or all(x.recommended is None for x in out.questions)

    _engine_run(tmp_path, body)


def test_a_stale_write_is_refused_by_the_engine(tmp_path):
    async def body(h, n):
        ids = [x.id for x in questions_step(h, n).review.picks.questions]
        with pytest.raises(PickError) as e:
            await h.rt.answer_picks(n, "first", {"round": 5, "picks": [{"question": ids[0], "option": "x"}]})
        assert e.value.code == "stale_round"

    _engine_run(tmp_path, body)


# ---- a round that was sent but never reached the run (#1570) ----------------------------------------------------


def test_a_sent_round_can_be_sent_again_with_the_stored_picks_or_a_new_final_pick():
    r = review()
    assert first(r, ("q1", "a")) == "send" and r.picks.state == "sent"  # mifal picked the same: sent at once
    assert blind_pick.resend(r, 1, [], NOW, first=False) == ["Label a"]
    assert blind_pick.resend(r, 1, [("q1", "a", None)], NOW, first=True) == ["Label a"]
    with pytest.raises(PickError) as e:
        blind_pick.resend(r, 1, [("q1", "b", None)], NOW, first=True)  # the first pick is never changed
    assert e.value.code == "first_set"
    assert blind_pick.resend(r, 1, [("q1", "b", None)], NOW, first=False) == ["Label b"]
    assert r.picks.questions[0].first.option == "a" and r.picks.questions[0].final.option == "b"
    with pytest.raises(PickError) as e:
        blind_pick.resend(r, 7, [], NOW, first=False)
    assert e.value.code == "stale_round"
    with pytest.raises(PickError) as e:
        blind_pick.put_final(r, 1, [], NOW)  # the plain writes still refuse a sent round
    assert e.value.code == "not_comparing"


def _fail_answer_once(h: Harness, exc: Exception) -> dict[str, int]:
    """`answer_review` of the runtime fails once (as when the write of the run fails), then works."""
    real, calls = h.rt.answer_review, {"n": 0}

    async def flaky(*a: Any, **kw: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 1:
            raise exc
        return await real(*a, **kw)

    h.rt.answer_review = flaky  # type: ignore[method-assign]
    return calls


def _answered_events(h: Harness, n: int) -> list[dict[str, Any]]:
    return [e for e in h.events(n) if e["type"] == "review.answered"]


def test_a_round_whose_answer_failed_once_can_be_sent_again_and_starts_the_run_once(tmp_path):
    async def body(h, n):
        step = questions_step(h, n)
        ids = [x.id for x in step.review.picks.questions]
        rec = [next(o.id for o in qi.options if o.id == qi.recommended) for qi in step.review.question_items]
        calls = _fail_answer_once(h, OSError("disk full"))
        picks = {"round": 1, "picks": [{"question": i, "option": o} for i, o in zip(ids, rec)]}
        with pytest.raises(OSError):
            await h.rt.answer_picks(n, "first", picks)  # mifal's pick is the same: sent, but the run never got it
        assert questions_step(h, n).review.picks.state == "sent" and h.record(n).status == "waiting"
        assert not _answered_events(h, n)
        await h.rt.answer_picks(n, "first", picks)  # sent again
        assert calls["n"] == 2 and len(_answered_events(h, n)) == 1
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        with pytest.raises(NotWaiting):
            await h.rt.answer_picks(n, "first", picks)  # a third try finds the run gone on
        assert len(_answered_events(h, n)) == 1

    _engine_run(tmp_path, body)


def test_a_final_pick_of_a_sent_round_that_failed_once_can_still_be_changed(tmp_path):
    async def body(h, n):
        step = questions_step(h, n)
        ids = [x.id for x in step.review.picks.questions]
        a, b = (next(o.id for o in qi.options if o.id != qi.recommended) for qi in step.review.question_items)
        await h.rt.answer_picks(n, "first", {"round": 1, "picks": [{"question": ids[0], "option": a}, {"question": ids[1], "option": b}]})
        _fail_answer_once(h, OSError("disk full"))
        with pytest.raises(OSError):
            await h.rt.answer_picks(n, "final", {"round": 1, "picks": []})
        assert questions_step(h, n).review.picks.state == "sent"
        again = await h.rt.answer_picks(n, "final", {"round": 1, "picks": [{"question": ids[0], "option": b}]})
        assert again.picks.questions[0].final.option == b and again.picks.questions[0].first.option == a
        await h.run_to_idle()
        assert h.record(n).status == "succeeded" and len(_answered_events(h, n)) == 1

    _engine_run(tmp_path, body)


# ---- another mifal process runs the repo (#1570) ------------------------------------------------------------------


def _observer(h: Harness):
    obs = h.make_runtime("headless")
    obs._external = object()  # type: ignore[assignment]  # behave as an observer without taking a lock
    obs._started = True
    return obs


async def _hold_requests(h: Harness):
    """Stop the owner's scheduler from taking requests; returns the call that takes them. The scheduler loop runs in these
    tests, and a take that already started (a thread) would race the test for the file."""
    from engine_stubs import wait_for

    take = h.rt._consume_requests

    async def hold() -> None:
        h.rt._held_ticks = getattr(h.rt, "_held_ticks", 0) + 1  # the scheduler came by and took nothing

    h.rt._consume_requests = hold  # type: ignore[method-assign]
    await wait_for(lambda: not h.rt._requests_in_flight)
    return take


async def _owner_applies(h: Harness, task: "asyncio.Task[Any]") -> Any:
    """The owner process takes the request the observer wrote (its scheduler may take it first; then the task is waited for)."""
    from engine_stubs import wait_for

    await wait_for(lambda: any(h.paths.requests_dir.glob("*.json")) or task.done(), timeout=10)
    await h.rt._consume_requests()
    return await asyncio.wait_for(task, 10)


def test_an_answer_round_works_when_another_process_runs_the_repo(tmp_path):
    async def body(h, n):
        obs = _observer(h)
        step = questions_step(h, n)
        ids = [x.id for x in step.review.picks.questions]
        a, b = (next(o.id for o in qi.options if o.id != qi.recommended) for qi in step.review.question_items)
        first_picks = {"round": 1, "picks": [{"question": ids[0], "option": a}, {"question": ids[1], "option": b}]}
        out = await _owner_applies(h, asyncio.create_task(obs.answer_picks(n, "first", first_picks, source="telegram")))
        assert out.picks.state == "compare"
        stored = questions_step(h, n).review.picks
        assert stored.state == "compare" and stored.questions[0].first.option == a and stored.source == "telegram"
        out = await _owner_applies(h, asyncio.create_task(obs.answer_picks(n, "final", {"round": 1, "picks": [{"question": ids[0], "option": a}]})))
        assert out.picks.state == "sent"
        await h.run_to_idle()
        assert h.record(n).status == "succeeded" and len(_answered_events(h, n)) == 1
        obs._started, obs._external = False, None

    _engine_run(tmp_path, body)


def test_a_final_answer_the_owner_applied_counts_as_applied_while_the_run_waits_for_a_slot(tmp_path):
    async def body(h, n):
        step = questions_step(h, n)
        assert step.status == "waiting" and not step.review.answered_at
        assert h.rt._picks_applied(n, step.id, None, True) is False  # sent to the owner, not yet answered
        record = h.record(n)
        waiting = next(s for s in record.steps if s.id == step.id)
        waiting.review.answered_at = NOW  # what answer_review saves together with status "queued"; the step still waits
        record.status = "queued"
        h.rt._write_review(record, waiting)
        save_record(h.paths, record)
        h.rt.index.upsert(record)
        assert h.rt._picks_applied(n, step.id, None, True) is True

    _engine_run(tmp_path, body)


def test_a_round_left_sent_and_answered_by_hand_with_other_words_is_not_measured(tmp_path):
    async def body(h, n):
        step = questions_step(h, n)
        ids = [x.id for x in step.review.picks.questions]
        a, b = (next(o.id for o in qi.options if o.id != qi.recommended) for qi in step.review.question_items)
        await h.rt.answer_picks(n, "first", {"round": 1, "picks": [{"question": ids[0], "option": a}, {"question": ids[1], "option": b}]})
        _fail_answer_once(h, OSError("disk full"))
        with pytest.raises(OSError):
            await h.rt.answer_picks(n, "final", {"round": 1, "picks": []})
        assert questions_step(h, n).review.picks.measured is True
        await h.rt.answer_review(n, AnswerReviewRequest(answers=["something else", "words"]))  # the plain form of the page
        assert questions_step(h, n).review.picks.measured is False

    _engine_run(tmp_path, body)


def test_a_stale_answer_round_write_from_another_process_is_refused_at_once(tmp_path):
    async def body(h, n):
        obs = _observer(h)
        ids = [x.id for x in questions_step(h, n).review.picks.questions]
        with pytest.raises(PickError) as e:
            await obs.answer_picks(n, "first", {"round": 5, "picks": [{"question": ids[0], "option": "x"}]})
        assert e.value.code == "stale_round" and not list(h.paths.requests_dir.glob("*.json"))
        obs._started, obs._external = False, None

    _engine_run(tmp_path, body)


def test_a_request_the_owner_has_not_read_yet_is_left_queued_and_the_round_is_returned(tmp_path):
    async def body(h, n):
        owner_takes = await _hold_requests(h)
        obs = _observer(h)
        obs.observer_apply_s = 0.0  # no owner answers in this test
        step = questions_step(h, n)
        ids = [x.id for x in step.review.picks.questions]
        out = await obs.answer_picks(n, "reveal", {"round": 1, "question": ids[0], "reason": None})
        assert out.picks.questions[0].not_sure is True  # the round as it will be
        (queued,) = list(h.paths.requests_dir.glob("*.json"))
        assert '"answer_picks"' in queued.read_text()
        assert questions_step(h, n).review.picks.questions[0].not_sure is False  # nothing was written here
        await owner_takes()  # the owner takes it later
        assert questions_step(h, n).review.picks.questions[0].not_sure is True
        obs._started, obs._external = False, None

    _engine_run(tmp_path, body)


# ---- every place that shows a question ------------------------------------------------------------------------

WHY = "Zq7 reason that only the recommendation carries."


def _surface_review() -> StepReview:
    item = q("q1", rec="b", recommended_why=WHY)
    r = StepReview(kind="questions", questions=[item.question], question_items=[item])
    r.picks = blind_pick.start_round(r, NOW, random.Random(5))
    return r


def test_no_surface_shows_the_recommendation_before_the_first_pick():
    from mifal import issue_client
    from mifal.runtime.roles import render_review_md

    r = _surface_review()
    for page in (True, False):
        red = blind_pick.redact_review(r, page)
        item = red.question_items[0]
        assert item.recommended is None and item.recommended_why == "" and item.recommended_facts == []  # the API answer
        shown = red.model_dump_json()
        assert WHY not in shown  # the fields the reason travels in
        assert [o.id for o in item.options] == r.picks.questions[0].order  # the fixed order is the random one
        v = blind_pick.view(r, page)["questions"][0]
        assert v["mifal"] is None and v["first"] is None
        assert WHY not in str(blind_pick.view(r, page))
    served = blind_pick.redact_review(r, False).model_dump(mode="json")  # what `mifal issue status --json` and the CLI text read
    text = "\n".join(issue_client.review_lines({"review": served, "status": "waiting"}))
    assert WHY not in text and "mifal would pick" not in text and "answer first" in text
    assert WHY not in render_review_md(r, None) and "mifal would pick" not in render_review_md(r, None)  # GitHub comment and output.md
    assert WHY not in "\n".join(question_shape.lines(blind_pick.redact_review(r, True).question_items[0]))
    from mifal.schemas import Decision, PlannerOutput, Risk

    planner = PlannerOutput(risk=Risk(level="low", note=""), questions=r.question_items, decisions=[Decision(id="q1", choice=WHY, reason=WHY)])
    assert WHY not in blind_pick.redact_planner(planner, {"q1"}).model_dump_json()
    assert "Recommended" not in "\n".join(question_shape.lines(blind_pick.redact_review(r, True).question_items[0]))
    assert WHY in "\n".join(question_shape.lines(r.question_items[0]))  # the stored question still has it: the test sees the difference


def test_the_trace_of_the_planner_is_redacted_while_a_pick_is_hidden():
    from mifal.schemas import TraceEntry

    entries = blind_pick.redact_trace([TraceEntry(seq=0, ts="t", kind="text", text=WHY, input={"x": WHY})])
    assert entries[0].text == blind_pick.HIDDEN_TEXT and entries[0].input is None


def test_the_planner_output_is_in_the_shuffled_order_without_its_pick():
    from mifal.schemas import PlannerOutput, Risk

    r = _surface_review()
    planner = PlannerOutput(risk=Risk(level="low", note=""), questions=r.question_items)
    out = blind_pick.redact_planner(planner, {"q1"}, blind_pick.orders_in_record(SimpleNamespace(steps=[SimpleNamespace(review=r)])))
    assert [o.id for o in out.questions[0].options] == r.picks.questions[0].order and out.questions[0].recommended is None


def test_the_github_comment_lists_the_options_in_the_shuffled_order():
    from mifal.runtime.roles import _questions_md

    r = review(q("q1", rec="b"))
    md = _questions_md(r)
    pos = [md.index(f"Label {i}") for i in r.picks.questions[0].order]
    assert pos == sorted(pos)


def test_the_answers_are_the_labels_or_the_own_words_for_every_reader():
    r = review(q("q1"), q("q2"))
    blind_pick.put_first(r, 1, [("q1", "b", None), ("q2", None, "my own way")], NOW)
    blind_pick.put_final(r, 1, [], NOW)
    assert blind_pick.answers(r) == ["Label b", "my own way"]
    assert r.picks.questions[0].final.option == "b"  # the round keeps the id


def test_a_question_without_a_recommendation_has_no_second_screen_even_if_the_assistant_differs():
    r = review(q("q1", rec=None))
    blind_pick.lock_assistant(r, 1, [{"question": "q1", "option": "c", "why": "w"}], False, NOW)
    assert first(r, ("q1", "a")) == "send"
    assert not blind_pick.view(r, True)["questions"][0]["differs"]
    assert any("assistant picked" in x for x in blind_pick.compare_lines(r))


def test_an_assistant_that_locks_after_mifals_pick_was_shown_is_anchored():
    r = review()
    blind_pick.reveal(r, 1, "q1", None, NOW)
    blind_pick.lock_assistant(r, 1, [{"question": "q1", "option": "c", "why": "w"}], False, NOW)
    qp = r.picks.questions[0]
    assert qp.seen_assistant == "mifal_pick" and not qp.assistant.late


def test_asking_again_lets_the_assistant_lock_that_question_only_and_the_owner_is_not_blind():
    r = review(q("q1"), q("q2"))
    blind_pick.lock_assistant(r, 1, [{"question": "q1", "option": "a", "why": "w"}, {"question": "q2", "option": "a", "why": "w"}], False, NOW)
    blind_pick.put_first(r, 1, [("q1", "b", None)], NOW)
    blind_pick.ask_again(r, 1, "q1", "A new fact.", NOW)
    with pytest.raises(PickError) as e:  # q2's lock stays; so does a pick for a question that was not asked again
        blind_pick.lock_assistant(r, 2, [{"question": "q2", "option": "b", "why": "w"}], False, NOW)
    assert e.value.code == "locked"
    with pytest.raises(PickError):
        blind_pick.lock_assistant(r, 2, [], True, NOW)
    blind_pick.lock_assistant(r, 2, [{"question": "q1", "option": "c", "why": "new"}], False, NOW)
    qp = r.picks.questions[0]
    assert qp.assistant.option == "c" and not qp.assistant.late and r.picks.questions[1].assistant.option == "a"
    with pytest.raises(PickError):  # and once only
        blind_pick.lock_assistant(r, 2, [{"question": "q1", "option": "a", "why": "again"}], False, NOW)
    blind_pick.put_first(r, 2, [("q1", "c", None)], NOW)
    assert qp.seen_first == "mifal_pick"  # the owner had seen mifal's pick on the second screen


def test_a_github_reply_with_only_a_note_is_not_known_for_every_question():
    r = review(q("q1"), q("q2"))
    blind_pick.mark_unmeasured(r, [], "github", NOW)
    assert [qp.seen_first for qp in r.picks.questions] == ["not_known", "not_known"] and not r.picks.measured


def test_a_question_of_the_ticket_may_be_skipped():
    r = review(q("tq1"), q("q2"))
    r.question_items[0].id = r.picks.questions[0].id = "tq1"
    assert first(r, ("q2", "a")) == "wait"
    blind_pick.put_first(r, 1, [("tq1", None, "")], NOW)
    assert r.picks.state == "sent" and blind_pick.answers(r) == ["", "Label a"]
    with pytest.raises(PickError):
        blind_pick.put_first(review(q("q9")), 1, [("q9", None, "")], NOW)


def test_the_manager_card_has_no_recommendation_while_the_round_is_open():
    r = review()
    data = {"analysis": "Pick b, it is safer.", "recommended": 0, "options": [
        {"action": "answer", "label": "Answer: b", "why": "safer", "params": {"text": "b"}, "good": ["x"]},
        {"action": "dismiss", "label": "Dismiss", "why": "ok"},
    ]}
    record = SimpleNamespace(steps=[SimpleNamespace(review=r)])
    out = blind_pick.manager_data(data, "A question waits.", record)
    assert out["recommended"] is None and out["analysis"] == "A question waits."
    assert "safer" not in str(out["options"][0]) and "text" not in out["options"][0]["params"] and out["options"][1]["why"] == "ok"
    assert data["recommended"] == 0 and data["options"][0]["why"] == "safer"  # the stored decision is not touched
    first(r, ("q1", "a"))
    assert blind_pick.manager_data(data, "x", record) is data  # sent: nothing is hidden


def test_the_scheduler_cannot_take_a_queued_request_while_the_owner_is_held_back(tmp_path):
    async def body(h, n):
        from engine_stubs import wait_for

        owner_takes = await _hold_requests(h)
        obs = _observer(h)
        obs.observer_apply_s = 0.0
        ids = [x.id for x in questions_step(h, n).review.picks.questions]
        await obs.answer_picks(n, "reveal", {"round": 1, "question": ids[0], "reason": None})
        seen = getattr(h.rt, "_held_ticks", 0)
        await wait_for(lambda: getattr(h.rt, "_held_ticks", 0) >= seen + 3)  # three scheduler ticks pass
        assert len(list(h.paths.requests_dir.glob("*.json"))) == 1  # still queued
        assert questions_step(h, n).review.picks.questions[0].not_sure is False
        await owner_takes()
        assert questions_step(h, n).review.picks.questions[0].not_sure is True
        obs._started, obs._external = False, None

    _engine_run(tmp_path, body)
