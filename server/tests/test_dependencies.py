"""Task dependencies: an issue GitHub marks "blocked by" open issues is not started (and holds no slot)."""

from __future__ import annotations

import asyncio
import json
import logging

from engine_stubs import Harness, wait_for
from sqlmodel import Session

from mifal.db import IssueRow
from mifal.github.fake import FakeGitHub
from mifal.runtime.engine import Runtime
from mifal.runtime.ports import GhBlocker


def row(h: Harness, number: int) -> IssueRow:
    with Session(h.engine) as s:
        r = s.get(IssueRow, number)
        assert r is not None
        s.expunge(r)
        return r


def blocker_calls(h: Harness) -> list[str]:
    return [c for c in h.gh._state.calls if c.startswith("list_blocked_by")]


def test_blocked_issue_waits_without_holding_a_slot_then_starts_when_blocker_closes(tmp_path):
    async def main():
        h = Harness(tmp_path, defaults={}, runtime_settings={"max_concurrent": 1})
        blocker = h.issue("blocker", labels=())
        blocked = h.issue("blocked", taken=True)  # queued first
        other = h.issue("other", taken=True)
        h.gh.set_blockers(blocked, [blocker])
        await h.rt.start()
        await h.rt.sync_now()
        assert row(h, blocked).blocked_open == 1
        assert [b["number"] for b in json.loads(row(h, blocked).blocked_by_json)] == [blocker]
        # the unblocked issue behind it takes the only slot
        await wait_for(lambda: h.record(other).status == "succeeded", timeout=30)
        await asyncio.sleep(0.3)
        assert h.record(blocked).status == "queued" and not h.record(blocked).started_at
        # the blocker closes: the next sync clears the gate and the run starts by itself
        h.gh.close_issue(blocker)
        await h.rt.sync_now()
        assert row(h, blocked).blocked_open == 0
        await wait_for(lambda: h.record(blocked).status == "succeeded", timeout=30)
        await h.rt.stop()

    asyncio.run(main())


class CrossRepoGitHub(FakeGitHub):
    """The blocker lives in another repo; its state is whatever the test says."""

    other_state = "open"

    def list_blocked_by(self, number: int) -> list[GhBlocker]:
        return [GhBlocker(repo="other/repo", number=3, state=self.other_state,  # type: ignore[arg-type]
                          url="https://github.com/other/repo/issues/3", title="Elsewhere")]


def test_blocker_in_another_repo_gates_only_while_open(tmp_path):
    async def main():
        h = Harness(tmp_path, defaults={})
        gh = CrossRepoGitHub()
        h.gh = gh
        h.ports.github = gh  # type: ignore[assignment]
        n = h.issue("blocked", taken=True)
        gh.set_blockers(n, [999])  # only the count matters: the subclass serves the list
        await h.rt.start()
        await h.rt.sync_now()
        assert row(h, n).blocked_open == 1
        blockers = json.loads(row(h, n).blocked_by_json)
        assert blockers[0]["repo"] == "other/repo" and blockers[0]["number"] == 3
        await asyncio.sleep(0.4)
        assert not h.record(n).started_at and h.record(n).status == "queued"
        gh.other_state = "closed"
        await h.rt.sync_now()
        assert row(h, n).blocked_open == 0
        await wait_for(lambda: h.record(n).status == "succeeded", timeout=30)
        await h.rt.stop()

    asyncio.run(main())


def test_started_recovered_interrupted_and_feedback_runs_are_never_held(tmp_path):
    async def prepare(h: Harness, n: int) -> None:
        await h.rt.start()
        await h.rt.sync_now()
        await h.rt.stop()

    h = Harness(tmp_path, defaults={})
    n = h.issue("x", taken=True)
    h.gh.set_blockers(n, [h.issue("blocker", labels=())])
    asyncio.run(prepare(h, n))
    rows = {n: row(h, n)}
    assert rows[n].blocked_open == 1
    rec = h.record(n)
    assert Runtime._blocked(rec, rows) is True
    assert Runtime._blocked(rec.model_copy(update={"status": "running"}), rows) is False
    assert Runtime._blocked(rec.model_copy(update={"status": "interrupted"}), rows) is False
    assert Runtime._blocked(rec.model_copy(update={"started_at": "2026-01-01T00:00:00+00:00"}), rows) is False
    assert Runtime._blocked(rec.model_copy(update={"kind": "feedback"}), rows) is False
    assert Runtime._blocked(rec.model_copy(update={"kind": "explore"}), rows) is False


def test_issue_without_blockers_makes_no_call(tmp_path):
    async def main():
        h = Harness(tmp_path, defaults={})
        h.issue("plain", labels=())
        await h.rt.start()
        await h.rt.sync_now()
        assert blocker_calls(h) == []
        blocked = h.issue("blocked", labels=())
        h.gh.set_blockers(blocked, [1])
        await h.rt.sync_now()
        assert blocker_calls(h) and set(blocker_calls(h)) == {f"list_blocked_by {blocked}"}  # never for the plain issue
        await h.rt.stop()

    asyncio.run(main())


def test_failing_blocker_call_keeps_last_state_and_the_pass_succeeds(tmp_path, caplog):
    async def main():
        h = Harness(tmp_path, defaults={})
        n = h.issue("blocked", labels=())
        m = h.issue("blocked2", labels=())
        b = h.issue("blocker", labels=())
        h.gh.set_blockers(n, [b])
        h.gh.set_blockers(m, [b])
        await h.rt.start()
        await h.rt.sync_now()
        assert row(h, n).blocked_open == 1

        def boom(number: int):
            raise RuntimeError("HTTP 502")

        h.gh.list_blocked_by = boom  # type: ignore[method-assign]
        h.gh.close_issue(b)
        with caplog.at_level(logging.WARNING):
            await h.rt.sync_now()
        assert h.rt._sync_error is None
        assert row(h, n).blocked_open == 1 and row(h, m).blocked_open == 1  # kept
        logged = [r.getMessage() for r in caplog.records if "blockers" in r.getMessage()]
        assert logged and all("2 issue(s)" in m for m in logged)  # one line per pass, covering both issues
        await h.rt.stop()

    asyncio.run(main())


def test_removed_blocker_clears_the_gate(tmp_path):
    async def main():
        h = Harness(tmp_path, defaults={})
        n = h.issue("x", labels=())
        h.gh.set_blockers(n, [h.issue("b", labels=())])
        await h.rt.start()
        await h.rt.sync_now()
        assert row(h, n).blocked_open == 1
        h.gh.set_blockers(n, [])
        await h.rt.sync_now()
        r = row(h, n)
        assert r.blocked_open == 0 and r.blocked_by_json == "[]"
        await h.rt.stop()

    asyncio.run(main())


def test_new_columns_are_added_to_an_old_database(tmp_path):
    from sqlalchemy import text

    from mifal.db import create_tables, make_engine

    engine = make_engine(tmp_path / "old.db")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE issues (number INTEGER PRIMARY KEY, title VARCHAR)"))
        conn.execute(text("INSERT INTO issues (number, title) VALUES (1, 'old')"))
    create_tables(engine)
    with engine.connect() as conn:
        got = conn.execute(text("SELECT blocked_open, blocked_by_json FROM issues WHERE number = 1")).one()
    assert tuple(got) == (0, "[]")
