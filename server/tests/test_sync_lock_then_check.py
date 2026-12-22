"""#1328: a sync takes SQLite's write lock first and checks `sync_may_touch` after it, so a move that starts while
the sync waits for the lock keeps its values."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading

import pytest
from engine_stubs import Harness
from sqlmodel import Session

from mifal.db import IssueRow
from mifal.runtime.ports import GhIssue
from mifal.runtime.sync import Syncer

MOVE_LABELS = json.dumps(["mifal:moved"])


class Waiting:
    """A sync (`work`, run in a thread) that waits for the write lock another connection holds. `move()` is what a
    move does meanwhile: it marks the ticket busy and saves its labels, then the lock is released."""

    def __init__(self, h: Harness, number: int, work, *, columns: str):
        self.h, self.number, self.columns = h, number, columns
        self.busy = False
        self.entered, self.checked = threading.Event(), threading.Event()
        self.error: list[BaseException] = []
        self.thread = threading.Thread(target=self._run, args=(work,), name="run-sync-test")

        def may_touch(n: int, started: float) -> bool:
            self.checked.set()
            return not (self.busy and n == number)

        h.rt.sync_may_touch = may_touch  # type: ignore[method-assign]
        self.work = work

    def _run(self, work) -> None:
        self.entered.set()
        try:
            work()
        except BaseException as exc:  # noqa: BLE001 - re-raised in the test
            self.error.append(exc)

    def go(self, *, move: bool) -> None:
        lock = sqlite3.connect(self.h.project.db_path, timeout=0, isolation_level=None)
        lock.execute("BEGIN IMMEDIATE")
        try:
            self.thread.start()
            self.entered.wait()
            # On the old code the check runs before the lock wait: give it its turn (an event, not a duration).
            self.checked.wait(timeout=0.5)
            if move:
                self.busy = True
                lock.execute(f"UPDATE issues SET {self.columns} WHERE number = ?", (self.number,))
            lock.execute("COMMIT")
        finally:
            lock.close()
            self.thread.join()
        if self.error:
            raise self.error[0]


def _row(h: Harness, number: int) -> IssueRow:
    with Session(h.rt.engine) as s:
        row = s.get(IssueRow, number)
        s.expunge(row)
        return row


def _upsert_case(tmp_path, *, move: bool):
    h = Harness(tmp_path)
    number = h.issue()
    syncer = Syncer(h.rt)
    syncer._started = 0.0
    active = h.rt.active_graphs()
    syncer._upsert(h.gh.list_open_issues(200), active)
    h.gh.add_labels(number, ["mifal:extra"])  # GitHub now differs from the cached row
    issues = h.gh.list_open_issues(200)
    out: list = []
    w = Waiting(h, number, lambda: out.append(syncer._upsert(issues, active)),
                columns=f"labels_json = '{MOVE_LABELS}', ready_since = NULL")
    w.go(move=move)
    return h, number, syncer, out[0]


def test_upsert_keeps_the_values_of_a_move_that_starts_during_the_lock_wait(tmp_path):
    h, number, syncer, to_label = _upsert_case(tmp_path, move=True)
    assert _row(h, number).labels_json == MOVE_LABELS
    assert to_label == []
    assert syncer._first_seen == [] and syncer._trigger_removed == [] and syncer._trigger_added == []
    assert syncer._claim_requests == []


def test_upsert_without_a_move_saves_its_values_after_the_wait(tmp_path):
    h, number, _syncer, _ = _upsert_case(tmp_path, move=False)
    assert "mifal:extra" in json.loads(_row(h, number).labels_json)


def _blockers_case(tmp_path, *, move: bool):
    h = Harness(tmp_path)
    number = h.issue()
    syncer = Syncer(h.rt)
    syncer._started = 0.0
    syncer._upsert(h.gh.list_open_issues(200), h.rt.active_graphs())  # the row exists
    with Session(h.rt.engine) as s:
        row = s.get(IssueRow, number)
        row.blocked_open, row.blocked_by_json = 1, "[]"
        s.add(row)
        s.commit()
    issue: GhIssue = h.gh.list_open_issues(200)[0]
    assert issue.blocked_by_total == 0  # no blockers on GitHub: the sync clears the cached count
    w = Waiting(h, number, lambda: asyncio.run(syncer._refresh_blockers(h.gh, [issue])),
                columns="blocked_open = 7, blocked_by_json = '[\"moved\"]'")
    w.go(move=move)
    return h, number


def test_blockers_keep_the_values_of_a_move_that_starts_during_the_lock_wait(tmp_path):
    h, number = _blockers_case(tmp_path, move=True)
    row = _row(h, number)
    assert (row.blocked_open, row.blocked_by_json) == (7, '["moved"]')


def test_blockers_without_a_move_are_saved_after_the_wait(tmp_path):
    h, number = _blockers_case(tmp_path, move=False)
    row = _row(h, number)
    assert (row.blocked_open, row.blocked_by_json) == (0, "[]")
