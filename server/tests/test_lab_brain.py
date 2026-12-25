"""Cutting the brain notes out of a saved Planner prompt (#1461, `lab_brain`). Small prompts built by the real writers
(`brief.brain_section`, `brain_pack.render`), so the closing texts and the next headings cannot drift from them."""

from __future__ import annotations

import pytest
from lab_helpers import prompt_with_notes

from mifal import lab_brain
from mifal.lab_trial import user_prompt

START = "# Issue #1: do a thing\n\nPlan it.\n"


def _cut(text: str) -> tuple[str | None, str | None]:
    return lab_brain.cut(text)


@pytest.mark.parametrize("pack", [True, False], ids=["pack", "hub and menu"])
@pytest.mark.parametrize("search", [False, True], ids=["no search", "search"])
@pytest.mark.parametrize("own_headings", [False, True], ids=["plain note", "note with own headings"])
def test_a_prompt_built_by_the_real_writers_loses_only_the_brain_section(pack, search, own_headings):
    prompt = prompt_with_notes("abc", pack=pack, search=search, own_headings=own_headings)
    cut, why = _cut(prompt)
    assert why is None and cut is not None
    assert lab_brain.START not in cut and "A note that must stay." not in cut
    assert "A heading named like a real section." not in cut  # the note's own `##` heading went with it
    assert cut.endswith("## Your step\n\n- Node: **Planner** (attempt 1)\n- Role: planner\n")
    assert "## The worktree" in cut and "Plan it." in cut
    # what stays is the prompt as it was before and after the section, with one blank line between
    before = prompt[: prompt.index(lab_brain.START)].rstrip("\n")
    assert cut.startswith(before + "\n\n## Your step")


def test_notes_in_the_middle_keep_everything_after_them():
    prompt = prompt_with_notes("abc")
    after = prompt[prompt.index("## Your step\n\n- Node"):]
    cut, _ = _cut(prompt.replace("## Your step\n\n- Node", "## Open questions in the ticket\n\nOne?\n\n## Your step\n\n- Node"))
    assert cut is not None and "## Open questions in the ticket\n\nOne?\n\n" + after in cut


def test_notes_at_the_end_of_the_prompt():
    prompt = prompt_with_notes("abc")
    prompt = prompt[: prompt.index("\n\n## Your step\n\n- Node")] + "\n"
    cut, why = _cut(prompt)
    assert why is None and cut is not None and lab_brain.START not in cut and cut.endswith("\n") and not cut.endswith("\n\n")


def test_a_note_heading_named_like_a_real_section_does_not_end_the_section():
    prompt = prompt_with_notes("abc", own_headings=True)
    assert "\n## Your step\n\nA heading named like a real section." in prompt  # the trap is in the fixture
    cut, why = _cut(prompt)
    assert why is None and cut is not None and "A heading named like a real section." not in cut and "### Time limit" not in cut


def test_the_saved_prompt_the_lab_replays_is_cut_after_its_time_limit_is_made_the_labs():
    saved = "The old body.\n\n## Runtime rules\n\n- a rule\n\n---\n\n" + prompt_with_notes("abc") + "\n## Time limit\n\nThis step has 5 minutes.\n"
    cut, why = _cut(user_prompt(saved))
    assert why is None and cut is not None and "## Time limit" in cut and lab_brain.START not in cut


def test_no_notes_is_not_used():
    assert _cut(START) == (None, "no_notes")
    assert _cut(START + "\n## Brain briefing\n\nan old heading.\n") == (None, "no_notes")  # a heading that is not the real one


def test_a_section_with_no_closing_text_is_unsure():
    prompt = START + f"\n{lab_brain.START}\n\nCore.\n\n### [[a]]\n\nA note.\n\n## Your step\n\n- Node\n"
    assert _cut(prompt) == (None, "unsure")


def test_a_truncated_prompt_is_unsure():
    prompt = prompt_with_notes("abc")
    assert _cut(prompt[: prompt.index("A note that must stay.") + 5]) == (None, "unsure")


def test_two_sections_or_two_ends_are_unsure():
    prompt = prompt_with_notes("abc")
    assert _cut(prompt + "\n" + prompt[prompt.index(lab_brain.START):]) == (None, "unsure")  # two brain sections
    closing = "do not ask about anything a note answers."
    doubled = prompt.replace(closing, closing + "\n\n## Progress so far\n\nx\n\n" + "Before asking the person a question, check the decisions and conventions above, and " + closing)
    assert closing in prompt and _cut(doubled) == (None, "unsure")  # two closings, each followed by a known heading
    assert doubled.count("do not ask") == 2


def test_a_closing_text_in_a_note_that_is_not_followed_by_a_known_heading_is_no_end():
    prompt = prompt_with_notes("abc", own_headings=False)
    closing = "Before asking the person a question, check the decisions and conventions above, and do not ask about anything a note answers."
    assert closing in prompt
    tricky = prompt.replace("A note that must stay.", f"A note that must stay. {closing}\n\n## A heading nobody knows\n\nmore")
    cut, why = _cut(tricky)
    assert why is None and cut is not None and "A heading nobody knows" not in cut  # the real end is the only end


def test_the_in_flight_section_written_by_the_brief_can_follow_the_brain_section():
    from mifal.runtime.in_flight import InFlight, render

    prompt = prompt_with_notes("abc")
    item = InFlight(ticket=5, title="Other", kind="run", files=["a.py"])
    prompt = prompt.replace("## Your step", render([item]) + "\n\n## Your step")
    cut, why = _cut(prompt)
    assert why is None and cut is not None and "## In flight" in cut and lab_brain.START not in cut
