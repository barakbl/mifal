"""SQLite engines use write-ahead logging and a 30 s lock wait, so concurrent writers don't fail with
"database is locked" (4 Dec 2026: a sync pass failed while several runs wrote)."""

from __future__ import annotations

import sqlite3
import threading
import time

from sqlalchemy import text

from mifal.db import BUSY_TIMEOUT_S, make_engine


def test_a_new_engine_uses_wal_and_the_busy_timeout(tmp_path):
    engine = make_engine(tmp_path / "x" / "mifal.db")
    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert conn.execute(text("PRAGMA busy_timeout")).scalar() == BUSY_TIMEOUT_S * 1000
    engine.dispose()


def test_an_old_file_in_rollback_mode_is_switched_to_wal(tmp_path):
    path = tmp_path / "old.db"
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA journal_mode=DELETE")
    raw.execute("CREATE TABLE t (k TEXT PRIMARY KEY, v TEXT)")
    raw.commit()
    raw.close()
    engine = make_engine(path)
    with engine.begin() as conn:
        assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        conn.execute(text("INSERT INTO t VALUES ('a', '1')"))
    with engine.connect() as conn:
        assert conn.execute(text("SELECT v FROM t WHERE k = 'a'")).scalar() == "1"
    engine.dispose()


def test_a_writer_waits_for_another_writers_lock_instead_of_failing(tmp_path):
    """One connection holds a write lock for 1 s; a second writer through the engine waits and succeeds (with the old
    5 s default this also passes, so the point here is that waiting works at all under WAL with our settings)."""
    engine = make_engine(tmp_path / "w.db")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE t (k TEXT PRIMARY KEY, v TEXT)"))
    holder = sqlite3.connect(tmp_path / "w.db", check_same_thread=False)
    holder.execute("BEGIN IMMEDIATE")
    holder.execute("INSERT INTO t VALUES ('held', '1')")
    released = threading.Event()

    def release() -> None:
        time.sleep(1.0)
        holder.commit()
        released.set()

    threading.Thread(target=release, daemon=True).start()
    with engine.begin() as conn:  # blocks until the holder commits, then writes
        conn.execute(text("INSERT INTO t VALUES ('second', '2')"))
    assert released.is_set()
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM t")).scalar() == 2
    holder.close()
    engine.dispose()
