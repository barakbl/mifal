"""#1303: Finish compares the Layout of a ticket with the facts of the demo (#976), without a model."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from mifal.design_finish import BadLayout, check_facts, facts_problems
from mifal.design_layout_check import screen_problems

FACTS = json.loads((Path(__file__).parent / "data" / "976-layout.json").read_text(encoding="utf-8"))
NAMES = list(FACTS["screens"])


def ticket(screen: str, surface: str, desktop: str, phone: str = "one column, tabs"):
    body = (
        f"## Screens and states\n\n- {screen}: [desktop](x.webp)\n\n## Layout\n\n### {screen}\n\n"
        f"- Surface: {surface}\n- Desktop: {desktop}\n- Phone (360): {phone}\n"
    )
    return SimpleNamespace(key="t1", body=body, backend=False)


# the Layout texts of the table in the ticket
T1143 = ticket("Ideas page", "page", "columns Spark, Shaping, In work, sticky notes")
T1144 = ticket("Idea detail", "page", "the brief on the left; on the right side: files, images and sketch")
T1145 = ticket("Grill me", "modal", "a modal over the brief with the questions", "full-screen modal")


def test_1143_names_ready_and_closed():
    got = facts_problems(FACTS, [T1143], NAMES)["Ideas page"]
    assert len(got) == 1 and "Ready" in got[0] and "Closed" in got[0] and "In work" not in got[0]


def test_1144_names_the_missing_tabs():
    got = " ".join(facts_problems(FACTS, [T1144], NAMES)["Idea detail"])
    assert "Grill me" in got and "Review" in got and "Chat" in got


def test_1145_names_the_wrong_surface():
    got = " ".join(facts_problems(FACTS, [T1145], NAMES)["Grill me"])
    assert "modal" in got and "no dialog" in got


def test_a_dialog_in_every_state_that_the_layout_calls_a_page_is_wrong_the_other_way_round():
    got = screen_problems(FACTS, "Surprise me", {"surface": "page", "desktop": "columns Spark, Shaping, Ready, In work, Closed", "phone": "tabs"})
    assert any("dialog" in p for p in got)


def test_correct_texts_report_nothing():
    good = [
        ticket("Ideas page", "page", "five columns Spark, Shaping, Ready, In work, Closed with draggable sticky notes"),
        ticket("Idea detail", "page", "the brief on the left, a side pane on the right with tabs Grill me, Review, Chat", "tabs Grill me, Review, Chat"),
        ticket("Grill me", "page", "the Grill me tab of the side pane beside the brief"),
    ]
    for t in good:
        assert facts_problems(FACTS, [t], NAMES) == {}


def test_finish_refuses_until_the_text_is_right_or_a_reason_is_written():
    with pytest.raises(BadLayout) as err:
        check_facts(FACTS, [T1143, T1144, T1145], NAMES)
    assert "Ready" in str(err.value) and "Review" in str(err.value) and "modal" in str(err.value)
    reasons = {"Ideas page": "owner agreed", "Idea detail": "owner agreed", "Grill me": "owner agreed"}
    check_facts(FACTS, [T1143, T1144, T1145], NAMES, reasons)  # a written reason lets it pass
    with pytest.raises(BadLayout):
        check_facts(FACTS, [T1143, T1144], NAMES, {"Ideas page": "  "})  # an empty reason is none


def test_a_design_without_facts_is_not_compared():
    check_facts(None, [T1143, T1144, T1145], NAMES)
    assert facts_problems({}, [T1145], NAMES) == {}
