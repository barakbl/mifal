"""Unit tests for the environment-problem signature and counting (#244). DB only, no network."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from mifal import env_problems as ep
from mifal.db import create_tables, make_engine

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def _engine(tmp_path):
    engine = make_engine(tmp_path / "db.sqlite")
    create_tables(engine)
    return engine


def _rec(engine, line="Error: Cannot find module 'vite'", *, n=1, now=T0, cause="environment", target="test", step="s1"):
    return ep.record(engine, target=target, cause=cause, error_text=line, ticket=n, run_seq=1, step_id=step,
                     repair="no fix applied", diagnosis="d", now=now)


def test_lines_that_differ_in_a_path_number_temp_folder_or_hash_share_a_signature():
    pairs = [
        ("ModuleNotFoundError: No module named 'x' in /Users/a/dev/repo/.venv/lib/python3.12",
         "ModuleNotFoundError: No module named 'x' in /home/ci/work/repo/.venv/lib/python3.13"),
        ("Error: ENOENT /var/folders/ab/cd12/T/tmpab12cd34/file", "Error: ENOENT /var/folders/zz/yy9/T/tmpxy98zx76/file"),
        ("Error: port 8790 is already in use", "Error: port 51234 is already in use"),
        ("fatal: bad object 3f2a9c1d7b", "fatal: bad object aa00ff11ee22"),
        ("failed: tmpa1b2c3d4 missing", "failed: tmpz9y8x7w6 missing"),
    ]
    for a, b in pairs:
        assert ep.signature("test", "environment", a) == ep.signature("test", "environment", b), (a, b)


def test_different_problems_targets_and_causes_get_different_signatures():
    base = ep.signature("test", "environment", "Error: Cannot find module 'vite'")
    assert base != ep.signature("test", "environment", "Error: Cannot find module 'vitest'")
    assert base != ep.signature("lint", "environment", "Error: Cannot find module 'vite'")
    assert base != ep.signature("test", "setup", "Error: Cannot find module 'vite'")


def test_first_error_line_skips_fences_and_prefers_an_error_line():
    text = "```\n----\nrunning tests\nERROR collecting tests/a.py\nmore\n```"
    assert ep.first_error_line(text) == "ERROR collecting tests/a.py"
    assert ep.first_error_line("hello\nworld") == "hello"
    assert ep.first_error_line("") == ""


def test_the_third_occurrence_opens_a_ticket_and_older_ones_do_not_count(tmp_path):
    engine = _engine(tmp_path)
    assert not _rec(engine, n=1, now=T0 - timedelta(days=15), step="a").open_ticket
    assert not _rec(engine, n=2, now=T0 - timedelta(days=2), step="b").open_ticket
    second = _rec(engine, n=3, now=T0 - timedelta(days=1), step="c")
    assert second.seen.count == 2 and not second.open_ticket  # the 15-day-old one does not count
    third = _rec(engine, n=4, now=T0, step="d")
    assert third.seen.count == 3 and third.open_ticket


def test_recording_the_same_step_twice_counts_once(tmp_path):
    engine = _engine(tmp_path)
    _rec(engine)
    assert _rec(engine).seen.count == 1


def test_the_seen_text_needs_a_ticket(tmp_path):
    engine = _engine(tmp_path)
    for i in range(3):
        rec = _rec(engine, n=i + 1, step=f"s{i}")
    assert rec.seen.text() == ""
    ep.set_ticket(engine, rec.signature, 77, T0)
    assert ep.lookup(engine, "test", "Error: Cannot find module 'vite'", T0).text() == "Seen 3 times in 14 days · fix ticket #77 (in Backlog, not started)"


def test_a_comment_is_due_once_a_day(tmp_path):
    engine = _engine(tmp_path)
    for i in range(3):
        rec = _rec(engine, n=i + 1, step=f"s{i}")
    ep.set_ticket(engine, rec.signature, 77, T0)
    assert _rec(engine, n=4, step="s4", now=T0 + timedelta(hours=1)).comment
    ep.mark_comment(engine, rec.signature, T0 + timedelta(hours=1))
    assert not _rec(engine, n=5, step="s5", now=T0 + timedelta(hours=2)).comment
    assert _rec(engine, n=6, step="s6", now=T0 + timedelta(hours=26)).comment


def test_a_closed_ticket_starts_a_new_count(tmp_path):
    engine = _engine(tmp_path)
    for i in range(3):
        rec = _rec(engine, n=i + 1, step=f"s{i}")
    ep.set_ticket(engine, rec.signature, 77, T0)
    later = T0 + timedelta(days=1)
    ep.ticket_closed(engine, rec.signature, later - timedelta(microseconds=1))
    again = _rec(engine, n=4, step="s4", now=later)
    assert again.seen.count == 1 and not again.open_ticket and again.seen.ticket is None
    _rec(engine, n=5, step="s5", now=later + timedelta(hours=1))
    assert _rec(engine, n=6, step="s6", now=later + timedelta(hours=2)).open_ticket
