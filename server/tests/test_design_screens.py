"""#1412: a change's screen is the brief's own name, however the reviewer wrote it; a name that matches nothing is kept."""

from __future__ import annotations

import json

import pytest

from mifal import design_changes as dc
from mifal import design_screens as dsc
from mifal.design_shots import slug

BRIEF = (
    "# Experiments\n<!-- has-ui: true -->\n\n## Screens\n"
    "- **Experiment running**: the live view\n  - Empty (first run)\n  - Error\n"
    "- **Experiment results (the long form of the name that goes on and on)**: the numbers\n"
    "- **Summary**: one page\n\n## Constraints\n- Mobile\n"
)


@pytest.fixture
def design(tmp_path):
    (tmp_path / "brief.md").write_text(BRIEF, encoding="utf-8")
    return tmp_path


def _change(screen: str, state: str = "", status: str = "proposed", **kw):
    return {"id": "p1", "status": status, "source": "ux", "text": "x", "screen": screen, "state": state, **kw}


def _read(design, *items):
    (design / "changes.json").write_text(json.dumps({"a": list(items)}), encoding="utf-8")
    return dc.read(design)["a"]


@pytest.mark.parametrize("written", ["experiment-running", "Experiment Running", "experiment running", "Experiment running", " EXPERIMENT-RUNNING "])
def test_a_screen_written_differently_is_stored_as_the_briefs_name(design, written):
    got = _read(design, _change(written))[0]
    assert got["screen"] == "Experiment running" and not got.get("screen_unknown")


def test_the_data_screen_value_and_a_trailing_explanation_match(design):
    long = "Experiment results (the long form of the name that goes on and on)"
    for written in ("experiment-results", slug(long), "Experiment results", "experiment results (anything)"):
        assert _read(design, _change(written))[0]["screen"] == long, written


def test_a_state_is_matched_within_its_screen(design):
    got = _read(design, _change("experiment-running", "empty"), _change("experiment-running", "Nothing like it"))
    assert got[0]["state"] == "Empty (first run)" and got[0]["screen"] == "Experiment running"
    assert got[1]["state"] == "Nothing like it"  # an unmatched state is kept


def test_a_name_that_matches_nothing_is_kept_and_flagged_when_it_is_open(design):
    got = _read(
        design, _change("Settings"), _change("Settings", status="approved", id="p2"), _change("Settings", status="rejected", id="p3"),
    )
    assert [c["screen"] for c in got] == ["Settings"] * 3
    assert [bool(c.get("screen_unknown")) for c in got] == [True, True, False]  # a decided change is history
    assert all(dsc.is_unknown(c) for c in got[:2]) and not dsc.is_unknown(got[2])


def test_the_whole_page_is_not_an_unknown_screen(design):
    got = _read(design, _change(""))[0]
    assert got["screen"] == "" and not got.get("screen_unknown")


def test_two_screens_with_the_same_short_form_are_never_guessed(tmp_path):
    (tmp_path / "brief.md").write_text(
        "# T\n<!-- has-ui: true -->\n\n## Screens\n- **Item list**: a\n- **Item-list**: b\n- **Other**: c\n", encoding="utf-8",
    )
    (tmp_path / "changes.json").write_text(json.dumps({"a": [_change("itemlist"), _change("Item list", id="p2"), _change("other", id="p3")]}))
    got = dc.read(tmp_path)["a"]
    assert got[0]["screen"] == "itemlist" and got[0]["screen_unknown"]  # two hits: not guessed
    assert got[1]["screen"] == "Item list" and not got[1].get("screen_unknown")  # the exact name still wins
    assert got[2]["screen"] == "Other"


def test_names_without_a_latin_letter_are_not_guessed_from_their_slug(tmp_path):
    (tmp_path / "brief.md").write_text("# T\n<!-- has-ui: true -->\n\n## Screens\n- **מסך ראשי**: a\n- **מסך שני**: b\n", encoding="utf-8")
    assert slug("מסך ראשי") == slug("מסך שני") == "x"
    (tmp_path / "changes.json").write_text(json.dumps({"a": [_change("x"), _change("מסך  ראשי", id="p2"), _change("מסך-שני", id="p3")]}))
    got = dc.read(tmp_path)["a"]
    assert got[0]["screen_unknown"]  # "x" is not a name
    assert got[1]["screen"] == "מסך ראשי" and got[2]["screen"] == "מסך שני"  # the loose form still matches


def test_a_renamed_approved_screen_still_matches_its_approval(design):
    (design / "approvals.json").write_text(json.dumps({"a": {"Old name": {"version": "v1", "shots": {}}}}))
    got = _read(design, _change("old-name"))[0]
    assert got["screen"] == "Old name" and not got.get("screen_unknown")


def test_without_a_brief_nothing_is_changed_or_flagged(tmp_path):
    (tmp_path / "changes.json").write_text(json.dumps({"a": [_change("whatever")]}))
    got = dc.read(tmp_path)["a"][0]
    assert got["screen"] == "whatever" and not got.get("screen_unknown")


def test_an_old_changes_file_and_an_old_pins_file_read_with_the_right_names_and_stay_as_they_are(design):
    changes = {"a": [_change("experiment-running", id="p1"), _change("SUMMARY", id="p2")]}
    (design / "changes.json").write_text(json.dumps(changes), encoding="utf-8")
    before = (design / "changes.json").read_bytes()
    assert [c["screen"] for c in dc.read(design)["a"]] == ["Experiment running", "Summary"]
    assert (design / "changes.json").read_bytes() == before  # a read never rewrites the file
    (design / "changes.json").unlink()
    pins = {"a": {"v1": [{"id": "p1", "status": "open", "source": "user", "text": "t", "screen": "experiment running", "state": ""}]}}
    (design / "pins.json").write_text(json.dumps(pins), encoding="utf-8")
    before = (design / "pins.json").read_bytes()
    got = dc.read(design)["a"][0]
    assert got["screen"] == "Experiment running" and got["status"] == "approved"
    assert (design / "pins.json").read_bytes() == before and not (design / "changes.json").exists()


def test_a_write_stores_the_briefs_name_and_never_the_flag(design):
    data = {"a": [_change("experiment-running"), _change("Nowhere", id="p2")]}
    dc.write(design, data)
    stored = json.loads((design / "changes.json").read_text())["a"]
    assert [c["screen"] for c in stored] == ["Experiment running", "Nowhere"]
    assert all("screen_unknown" not in c for c in stored)
    assert [bool(c.get("screen_unknown")) for c in dc.read(design)["a"]] == [False, True]


def test_the_downgrade_leaves_the_computed_flag_out(design):
    got = _read(design, _change("Nowhere"))
    assert "screen_unknown" in got[0]
    assert "screen_unknown" not in dc.to_pins({"a": got})["a"]["v1"][0]


def test_match_name_tiers():
    names = ["Main screen", "Detail"]
    assert dsc.match_name(names, "Main screen") == "Main screen"
    assert dsc.match_name(names, "main-screen") == "Main screen"
    assert dsc.match_name(names, "MAIN  SCREEN") == "Main screen"
    assert dsc.match_name(names, "") is None and dsc.match_name(names, "Other") is None and dsc.match_name([], "Detail") is None
