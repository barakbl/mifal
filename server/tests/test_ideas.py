"""Ideas: title, tags, search, and notes that are kept as written (R73, R78, R79)."""

from __future__ import annotations

import json

from sqlmodel import Session

from mifal import ideas
from mifal.db import IdeaRow, make_engine


def test_title_is_the_first_non_empty_line_trimmed():
    assert ideas.title_of("\n\n  Dark mode for the board \nmore") == "Dark mode for the board"
    long = ideas.title_of("x" * 200)
    assert len(long) == ideas.MAX_TITLE and long.endswith("…")


def test_suggest_tags_is_deterministic_and_only_the_starter_set():
    text = "Fix the broken button on the phone screen"
    assert ideas.suggest_tags(text) == ideas.suggest_tags(text)
    tags = ideas.suggest_tags(text)
    assert tags and set(tags) <= set(ideas.STARTER_TAGS) and len(tags) <= 3
    assert "ui" in tags and "bug" in tags
    assert ideas.suggest_tags("zzz qqq") == []


def test_tags_are_free_text_lowercased_deduped_and_capped():
    out = ideas.normalize_tags(["  UI ", "#ui", "My Tag", "", *[f"t{i}" for i in range(20)]])
    assert out[:2] == ["ui", "my tag"] and len(out) == ideas.MAX_TAGS


def test_matches_needs_every_word_in_any_field_case_insensitive():
    row = IdeaRow(id=1, title="Dark mode", brief="A Brief about themes", tags_json=json.dumps(["ui"]))
    hay = ideas.haystack(row, ["first NOTE about colours"])
    assert ideas.matches(hay, "dark colours")
    assert ideas.matches(hay, "BRIEF themes")
    assert ideas.matches(hay, "ui")
    assert ideas.matches(hay, "")
    assert not ideas.matches(hay, "dark purple")


def test_notes_are_kept_verbatim_and_in_order(tmp_path):
    engine = make_engine(tmp_path / "x.db")
    from mifal.db import REPO_TABLES
    from sqlmodel import SQLModel

    SQLModel.metadata.create_all(engine, tables=REPO_TABLES)
    text = "  Weird   spacing\n\n and a second line  "
    with Session(engine) as s:
        row = ideas.create_idea(s, text, ["B", "a"], "cli")
        assert row.id is not None
        ideas.add_note(s, row, "later thought", "page")
        notes = ideas.notes_of(s, row.id)
        assert [n.text for n in notes] == [text, "later thought"]
        assert [n.via for n in notes] == ["cli", "page"]
        assert ideas.tags_of(row) == ["b", "a"]


def test_save_brief_numbers_versions_and_skips_an_unchanged_text(tmp_path):
    from sqlmodel import Session, SQLModel, create_engine

    engine = create_engine(f"sqlite:///{tmp_path}/t.db")
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        row = ideas.create_idea(s, "Offline mode", [], "page")
        assert ideas.save_brief(s, row, "## Problem\nA", "you").version == 1
        assert ideas.save_brief(s, row, "## Problem\nA\n", "you") is None
        assert ideas.save_brief(s, row, "## Problem\nB", "grill").version == 2
        assert [(v.version, v.by) for v in ideas.brief_versions(s, row.id)] == [(1, "you"), (2, "grill")]
        assert ideas.restore_version(s, row, 1).version == 3 and row.brief == "## Problem\nA"
