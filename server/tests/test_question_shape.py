"""Issue #1474: the shape of a question for the owner: the check, the text in order and the merge of a repair."""

from __future__ import annotations

from typing import Any

import pytest

from mifal import question_shape as qs
from mifal.schemas import PlannerQuestion


def full(**kw: Any) -> PlannerQuestion:
    base: dict[str, Any] = {
        "id": "q1",
        "where_we_are": "The Lab gets a new test that gives the Planner fewer turns.",
        "what": "A side sometimes runs out of turns. Today that counts as a technical error.",
        "why_matters": "Without those tickets a bad limit can look good.",
        "question": "What should count when a side runs out of turns?",
        "options": [
            {"id": "count", "label": "Count it as a result", "you_get": "an honest test.", "catch": "one unlucky run counts."},
            {"id": "leave", "label": "Leave the ticket out, as today", "you_get": "only finished plans.", "catch": "a low limit looks better."},
        ],
        "recommended": "count", "recommended_why": "running out of turns is what this test should find.",
        "reversible": True, "change_note": "it only affects new tests.",
    }
    return PlannerQuestion.model_validate({**base, **kw})


def test_a_full_question_has_no_problems():
    assert qs.problems(full()) == []
    assert qs.is_shaped(full())


def test_an_old_question_is_not_shaped():
    old = PlannerQuestion(id="q1", question="Which transport?", options=[{"id": "a", "label": "SSE", "description": "One-way."}])  # type: ignore[list-item]
    assert not qs.is_shaped(old)


@pytest.mark.parametrize("field, word", [
    ("where_we_are", "where_we_are is missing"), ("what", "what is missing"), ("why_matters", "why_matters is missing"),
    ("recommended_why", "recommended_why is missing"),
])
def test_each_missing_part_is_named(field, word):
    assert word in qs.problems(full(**{field: ""}))


def test_a_missing_question_mark_fewer_answers_and_a_missing_pick_are_named():
    assert "question does not end with a question mark" in qs.problems(full(question="Outcome when the limit is reached"))
    one = full(options=[{"id": "a", "label": "Only", "you_get": "x.", "catch": "y."}], recommended="a")
    assert "fewer than 2 answers" in qs.problems(one)
    assert "recommended does not name one of the answers" in qs.problems(full(recommended="nope"))
    assert "reversible is missing" in qs.problems(full(reversible=None))
    assert any("change_note is missing" in p for p in qs.problems(full(reversible=False, change_note="")))


def test_an_answer_without_you_get_or_the_catch_is_named():
    opts = [
        {"id": "a", "label": "Yes", "you_get": "", "catch": "costs."},
        {"id": "b", "label": "No", "you_get": "saves.", "catch": ""},
    ]
    found = qs.problems(full(options=opts, recommended="a"))
    assert 'answer "Yes": you_get is missing' in found and 'answer "No": catch is missing' in found


def test_a_label_of_60_characters_passes_and_61_fails():
    def with_label(n: int) -> PlannerQuestion:
        opts = [
            {"id": "a", "label": "x" * n, "you_get": "a.", "catch": "b."}, {"id": "b", "label": "Other", "you_get": "c.", "catch": "d."},
        ]
        return full(options=opts, recommended="b")

    assert qs.problems(with_label(60)) == []
    assert any("label has 61 characters" in p for p in qs.problems(with_label(61)))


@pytest.mark.parametrize("field, limit", [
    ("where_we_are", qs.WHERE_MAX), ("what", qs.WHAT_MAX), ("why_matters", qs.WHY_MAX), ("change_note", qs.CHANGE_NOTE_MAX),
    ("recommended_why", qs.PICK_WHY_MAX),
])
def test_a_part_over_its_limit_is_named_and_at_the_limit_passes(field, limit):
    assert qs.problems(full(**{field: "w" * limit})) == []
    assert any(f"{field} has {limit + 1} characters" in p for p in qs.problems(full(**{field: "w" * (limit + 1)})))


def test_you_get_and_the_catch_have_their_limits():
    long = "z" * (qs.YOU_GET_MAX + 1)
    opts = [{"id": "a", "label": "A", "you_get": long, "catch": long}, {"id": "b", "label": "B", "you_get": "ok.", "catch": "ok."}]
    found = qs.problems(full(options=opts, recommended="b"))
    assert any("you_get has 91 characters" in p for p in found) and any("catch has 91 characters" in p for p in found)


def test_the_parts_come_in_the_same_order():
    lines = qs.lines(full())
    heads = [next((i for i, x in enumerate(lines) if x.startswith(w)), -1) for w in (
        "Where we are:", "What:", "Why it matters:", "What should count", "- Count it", "  You get:", "  The catch:", "Easy to change later", "mifal would pick:",
    )]
    assert heads == sorted(heads) and -1 not in heads
    assert lines[-1] == "mifal would pick: Count it as a result, because running out of turns is what this test should find."
    assert "Easy to change later: it only affects new tests." in lines


def test_a_hard_to_change_question_says_why():
    assert qs.change_line(full(reversible=False, change_note="it changes the file format")) == "Hard to change later, because it changes the file format."
    assert qs.change_line(full(reversible=True, change_note="")) == "Easy to change later."
    assert qs.change_line(full(reversible=None)) == ""


def test_the_pick_line_strips_a_doubled_because_and_full_stop():
    assert qs.pick_line(full(recommended_why="Because it is cheap.")) == "mifal would pick: Count it as a result, because it is cheap."
    assert qs.pick_line(full(recommended=None)) == ""


def test_skip_leaves_out_the_named_parts_but_never_the_answers():
    lines = qs.lines(full(), skip=qs.DROP_ORDER)
    assert not any(x.startswith(("Where we are", "What:", "Why it matters", "Easy to change")) for x in lines)
    assert sum(1 for x in lines if x.startswith("  You get:")) == 2 and sum(1 for x in lines if x.startswith("  The catch:")) == 2


def test_markdown_has_bold_headings_and_the_pick_last():
    md = qs.markdown(full())
    assert md.startswith("**Where we are:**") and md.rstrip().endswith("this test should find.")
    assert "**What should count when a side runs out of turns?**" in md


def test_merge_repair_takes_a_better_version_and_keeps_mifals_fields():
    bad = full(where_we_are="", what="", about="Outcome when the turn limit is reached", reversible=False, change_note="x")
    better = full(reversible=True)
    merged = qs.merge_repair([bad], [better.model_copy(update={"id": "other"}), better])
    assert merged[0].id == "q1" and merged[0].about == "Outcome when the turn limit is reached"
    assert merged[0].what == better.what and merged[0].reversible is False  # the value that was known stays


def test_merge_repair_keeps_the_first_when_the_repair_is_not_better():
    first = full(what="")
    worse = full(what="", where_we_are="", why_matters="")
    assert qs.merge_repair([first], [worse]) == [first]
    assert qs.merge_repair([first], []) == [first]


def test_the_repair_prompt_lists_the_problems_and_the_questions():
    q = full(what="")
    text = qs.repair_prompt([q], qs.bad([q]))
    assert "q1: what is missing" in text and "What should count" in text and "at most 60 characters" in text
