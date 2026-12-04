"""Start-up moves the five old `settings` blobs into the merge tables, after a JSON backup."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import text
from sqlmodel import Session, select

from mifal import merge_store as store
from mifal.db import RunRow, SettingRow, create_tables, make_engine
from mifal.settings import get_setting, set_setting

STEPS = [{"name": "Rebase", "status": "succeeded", "detail": "ok", "started_at": "t0", "finished_at": "t1"}]


def _old_database(tmp_path):
    """A database as the release before #247 left it: the blobs in `settings`, no merge tables."""
    engine = make_engine(tmp_path / "mifal.db")
    create_tables(engine)
    with engine.begin() as conn:
        for table in ("merge_marks", "merge_stages", "merge_outcomes", "merge_ci_recovery", "merge_notices"):
            conn.execute(text(f"DROP TABLE {table}"))
    with Session(engine) as s:
        s.add(RunRow(ticket="12", seq=1, kind="issue", status="done", issue_number=12))
        s.add(RunRow(ticket="12", seq=2, kind="feedback", status="done", issue_number=12))
        s.commit()
    set_setting(engine, "merge_reviewed", {"12": {"pr": 40, "sha": "aaa", "run": 2}})
    set_setting(engine, "merge_state", {"12": "merge_failed", "13": "merging", "14": "merged"})
    set_setting(engine, "merge_stage", {
        "12": {"status": "failed", "pr": 40, "head": "aaa", "n": 3, "run_seq": 2, "category": "tests", "cause": None,
               "summary": "Tests failed", "detail": "x" * 4000, "steps": STEPS, "started_at": "t0", "finished_at": "t2"},
        "13": {"status": "running", "pr": 41, "head": "bbb", "n": 1, "run_seq": 1, "detail": "Rebase", "steps": [
            {"name": "Rebase", "status": "running", "detail": "", "started_at": "t0", "finished_at": None}]},
    })
    set_setting(engine, "merge_sha_notified", {"12": "aaa"})
    set_setting(engine, "ci_recovery", {"12": {"head": "aaa", "rerun": 1, "feedback": 0, "failed": {"t.py::a": 2},
                                               "commented": False, "warned_time": True}})
    set_setting(engine, "risk_rules", {"mode": "observe"})  # another key: stays
    create_tables(engine)  # the new tables appear at start-up, the blobs wait for the migration
    return engine


def _keys(engine):
    with Session(engine) as s:
        return sorted(r.key for r in s.exec(select(SettingRow)).all())


def test_the_blobs_become_rows_and_the_keys_go(tmp_path):
    engine = _old_database(tmp_path)
    backup = store.migrate_blobs(engine, tmp_path / "repo-mifal")
    assert _keys(engine) == ["risk_rules"]
    assert store.review_marks(engine) == {12: {"pr": 40, "sha": "aaa", "run": 2}}
    assert store.merge_states(engine) == {12: "merge_failed", 13: "merging", 14: "merged"}  # the board shows the same
    records = store.stage_records(engine)
    assert records[12]["summary"] == "Tests failed" and records[12]["steps"] == STEPS and records[12]["n"] == 3
    assert records[13]["status"] == "running"
    assert store.ci_state(engine, 12, "aaa") == {"head": "aaa", "rerun": 1, "feedback": 0, "failed": {"t.py::a": 2},
                                                 "commented": False, "warned_time": True}
    assert store.note_mismatch(engine, 12, "aaa") is False  # it was notified already
    assert backup is not None and backup.parent == tmp_path / "repo-mifal"
    saved = json.loads(backup.read_text(encoding="utf-8"))
    assert set(saved) == set(store.LEGACY_KEYS) and saved["merge_state"]["12"] == "merge_failed"


def test_a_second_start_does_nothing(tmp_path):
    engine = _old_database(tmp_path)
    store.migrate_blobs(engine, tmp_path / "bk")
    assert store.migrate_blobs(engine, tmp_path / "bk") is None
    assert len(list((tmp_path / "bk").glob("merge-state-backup-*.json"))) == 1


def test_a_database_with_no_blobs_writes_no_backup(tmp_path):
    engine = make_engine(tmp_path / "mifal.db")
    create_tables(engine)
    assert store.migrate_blobs(engine, tmp_path / "bk") is None
    assert not (tmp_path / "bk").exists()


def test_a_failed_backup_leaves_the_blobs_alone(tmp_path):
    engine = _old_database(tmp_path)
    blocked = tmp_path / "file"
    blocked.write_text("not a folder", encoding="utf-8")
    with pytest.raises(OSError):
        store.migrate_blobs(engine, blocked)
    assert get_setting(engine, "merge_state") == {"12": "merge_failed", "13": "merging", "14": "merged"}
    assert store.merge_states(engine) == {} and store.stage_records(engine) == {}


def test_rows_already_in_the_tables_win_over_the_blobs(tmp_path):
    engine = _old_database(tmp_path)
    store.write_mark(engine, 12, pr=40, run_seq=2, head_sha="aaa", who="owner")
    store.migrate_blobs(engine, tmp_path / "bk")
    assert store.review_marks(engine)[12]["sha"] == "aaa"


def test_a_bare_list_of_marks_carries_no_mark(tmp_path):
    engine = _old_database(tmp_path)
    set_setting(engine, "merge_reviewed", [12])
    store.migrate_blobs(engine, tmp_path / "bk")
    assert store.review_marks(engine) == {}


def test_a_stage_running_at_the_restart_is_failed_as_before(tmp_path):
    from mifal import merge_manager as mm

    engine = _old_database(tmp_path)
    store.migrate_blobs(engine, tmp_path / "bk")
    assert mm.interrupt_stages(engine) == [13]
    rec = store.stage_records(engine)[13]
    assert rec["status"] == "failed" and rec["cause"] == "restart" and rec["steps"][0]["status"] == "failed"
    assert store.merge_states(engine)[13] == "merge_failed"
