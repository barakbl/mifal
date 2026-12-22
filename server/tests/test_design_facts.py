"""#1303: the facts read from the demo of #976. The saved facts serve every test; one test reads the real demo in Chromium."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from test_design_run import run

from mifal import design_facts as facts
from mifal.design_brief import parse_brief_markdown
from mifal.design_shots import ChromiumMissing

DESIGN = next((Path(__file__).resolve().parents[2] / "docs" / "design").glob("976-*"))
SAVED = json.loads((Path(__file__).parent / "data" / "976-layout.json").read_text(encoding="utf-8"))


def states(screen: str) -> dict:
    return SAVED["screens"][screen]["states"]


def check_976(doc: dict) -> None:
    ideas = doc["screens"]["Ideas page"]["states"]["a few ideas"]["desktop"]
    assert ideas["columns"] == ["Spark", "Shaping", "Ready", "In work", "Closed"]  # five, counts are not part of the names
    assert ideas["draggable"] == 18 and ideas["dialogs"] == []
    detail = doc["screens"]["Idea detail"]["states"]["Spark (one line)"]["desktop"]
    assert detail["tabs"] == ["Grill me", "Review", "Chat"]
    assert any(p["side"] == "right" for p in detail["panes"])
    for state in doc["screens"]["Grill me"]["states"].values():  # Grill me is a tab in the side pane: no dialog in any state
        assert state["desktop"]["dialogs"] == [] and state["phone"]["dialogs"] == []


def test_the_saved_facts_of_976_have_five_columns_draggable_notes_tabs_in_a_side_pane_and_no_dialog_for_grill_me():
    check_976(SAVED)


def test_the_real_demo_of_976_gives_the_same_facts():
    brief = parse_brief_markdown((DESIGN / "brief.md").read_text(encoding="utf-8"))
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        shutil.copytree(DESIGN / "demo", Path(tmp) / "options" / "a" / "v1")
        try:
            got = run(facts.extract_facts(Path(tmp), "a", "v1", brief))
        except ChromiumMissing:
            pytest.skip("no Chromium")
    check_976(got)
    assert got["pages"] == 2 * sum(len(s.states or [""]) for s in brief.screens)


def test_facts_are_saved_per_version_and_read_back_without_a_browser(tmp_path, monkeypatch):
    brief = parse_brief_markdown((DESIGN / "brief.md").read_text(encoding="utf-8"))
    shutil.copytree(DESIGN / "demo", tmp_path / "options" / "a" / "v1")
    calls = []

    async def fake(*_args):
        calls.append(1)
        return SAVED

    monkeypatch.setattr(facts, "EXTRACTOR", fake)
    assert facts.read_facts(tmp_path, "a", "v1") is None  # a design from before layout.json
    assert run(facts.load_facts(tmp_path, "a", "v1", brief)) == SAVED
    assert run(facts.load_facts(tmp_path, "a", "v1", brief)) == SAVED and calls == [1]


def test_a_missing_browser_gives_no_facts_and_saves_nothing(tmp_path):
    brief = parse_brief_markdown((DESIGN / "brief.md").read_text(encoding="utf-8"))
    shutil.copytree(DESIGN / "demo", tmp_path / "options" / "a" / "v1")
    assert run(facts.load_facts(tmp_path, "a", "v1", brief)) is None  # the suite's extractor raises ChromiumMissing
    assert facts.read_facts(tmp_path, "a", "v1") is None
