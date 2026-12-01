"""Start-up deletes the settings rows of the removed merge-manager conflict runs and leaves the others alone."""

from __future__ import annotations

from sqlmodel import Session, select

from mifal.db import SettingRow, create_tables, make_engine
from mifal.settings import get_setting, set_setting


def test_create_tables_removes_the_old_conflict_rows_and_keeps_the_rest(tmp_path):
    engine = make_engine(tmp_path / "mifal.db")
    create_tables(engine)
    set_setting(engine, "merge_conflict", {"5": {"pr": 9, "run": 2}})
    set_setting(engine, "merge_conflict_tries", {"5": "abc"})
    set_setting(engine, "merge_state", {"5": "conflict"})
    create_tables(engine)  # the next start
    with Session(engine) as s:
        assert sorted(r.key for r in s.exec(select(SettingRow)).all()) == ["merge_state"]
    assert get_setting(engine, "merge_state") == {"5": "conflict"}
    create_tables(engine)  # nothing left to delete: harmless
    assert get_setting(engine, "merge_state") == {"5": "conflict"}
