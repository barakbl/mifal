"""Issue #651: a stub whose ticket can no longer merge is orphaned, asks the owner once, and has three actions.
Fake GitHub and agents only."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from sqlmodel import Session
from test_stubs import coder, handoff, make, merge_blocker, rows, run, stub, sync_cleanup
from test_umbrellas import checklist_umbrella

from mifal import attention as attention_mod
from mifal.chat.notify import SWITCHES, _head
from mifal.db import StubRow
from mifal.runtime import stubs as stubs_mod
from mifal.runtime.stubs import StubError, render_block


async def orphaned_after_sync(tmp_path, blocker: int = 9300, *, reason: str = "not_planned", umbrellas: bool = False):
    """A run that declared a stub on `blocker`, which is then closed with `reason` and a sync pass."""
    h, spy, n = make(tmp_path, [coder(handoff(stub(blocker)), "src/a.py")], umbrellas=umbrellas, waits=(blocker,))
    await h.rt.start()
    await h.run_to_idle()
    [r] = rows(h)
    assert r.status == "open"
    h.gh.close_issue(blocker, reason=reason)
    await sync_cleanup(h)
    return h, spy, n


def test_a_number_that_is_missing_closed_or_the_runs_own_is_orphaned_at_once_and_in_the_brief(tmp_path):
    async def main():
        stubs = [stub(9990, "missing"), stub(8001, "closed"), stub(1, "own"), stub(8002, "fine")]
        h, spy, n = make(tmp_path, [coder(handoff(*stubs), "src/a.py")], waits=(8001, 8002))
        h.gh.close_issue(8001)
        await h.rt.start()
        await h.run_to_idle()
        by = {r.waits_on: r for r in rows(h)}
        assert n == 1
        assert by[9990].status == "orphaned" and "does not exist" in by[9990].resolution
        assert by[8001].status == "orphaned" and "already closed" in by[8001].resolution
        assert by[1].status == "orphaned" and "own ticket" in by[1].resolution
        assert by[8002].status == "open" and by[8002].resolution == ""
        reviews = spy.prompts("reviewer")
        assert reviews
        for p in reviews:
            assert "ORPHANED: #9990 does not exist" in p and "ORPHANED: #8001 is already closed" in p
            assert "`web/src/lib/repo.ts:12` waits on #8002" in p and "ORPHANED: #8002" not in p
        await h.rt.stop()

    run(main())


def test_an_awaited_ticket_closed_as_not_planned_is_orphaned_on_the_next_sync_once(tmp_path):
    async def main():
        h, spy, n = await orphaned_after_sync(tmp_path)
        [r] = rows(h)
        assert r.status == "orphaned" and r.resolution == "#9300 was closed as not planned"
        ctx = SimpleNamespace(engine=h.engine, id="repo")
        [item] = attention_mod._stub_items(ctx, "Repo")
        assert item.kind == "stub" and item.action == "stub_orphaned" and item.issue_number == n
        assert "web/src/lib/repo.ts:12` waited on #9300, which was closed without merging" in item.summary
        assert [o.action for o in item.options] == ["stub_ticket", "stub_repoint", "stub_drop"]
        assert "stub" in SWITCHES and "Orphaned stub" in _head(item)
        await sync_cleanup(h)  # the same state again: no new transition, the same item (one notification)
        [again] = attention_mod._stub_items(ctx, "Repo")
        assert again.id == item.id and rows(h)[0].status == "orphaned"
        await h.rt.stop()

    run(main())


def test_an_awaited_ticket_that_does_not_exist_is_orphaned_by_the_sync_pass(tmp_path):
    async def main():
        h, spy, n = make(tmp_path, [coder(handoff(stub(9301)), "src/a.py")], waits=(9301,))
        await h.rt.start()
        await h.run_to_idle()
        with h.gh._mutate() as s:  # the ticket disappears (deleted or transferred)
            s.issues = [i for i in s.issues if i.number != 9301]
        await sync_cleanup(h)
        [r] = rows(h)
        assert r.status == "orphaned" and "does not exist" in r.resolution
        await h.rt.stop()

    run(main())


def test_a_ticket_closed_by_a_merged_non_mifal_pr_resolves_the_stub_as_merged(tmp_path):
    async def main():
        blocker = 9302
        h, spy, n = make(tmp_path, [coder(handoff(stub(blocker)), "src/a.py")], waits=(blocker,))
        await h.rt.start()
        await h.run_to_idle()
        h.gh.close_issue(n)
        pr = h.gh.create_pr("someone/by-hand", "main", "by hand", "")
        h.gh.merge_pr(pr.number)
        h.gh.set_closing_pr(blocker, pr.number)
        h.gh.close_issue(blocker)
        await sync_cleanup(h)
        [r] = rows(h)
        assert r.status == "resolved" and r.resolved_ticket is not None  # a follow-up: the owner is closed
        await h.rt.stop()

    run(main())


def test_an_open_awaited_ticket_is_left_alone(tmp_path):
    async def main():
        h, spy, n = make(tmp_path, [coder(handoff(stub(9303)), "src/a.py")], waits=(9303,))
        await h.rt.start()
        await h.run_to_idle()
        await sync_cleanup(h)
        assert [r.status for r in rows(h)] == ["open"]
        await h.rt.stop()

    run(main())


def test_turn_into_a_ticket_creates_the_follow_up_with_the_reason(tmp_path):
    async def main():
        h, spy, n = await orphaned_after_sync(tmp_path)
        [r] = rows(h)
        out = await stubs_mod.act(h.rt, h.gh, r.id, "ticket", note="please do it")
        assert out.status == "resolved" and out.resolved_ticket is not None
        new = h.gh.get_issue(out.resolved_ticket)
        assert "#9300 was closed as not planned" in new.body and "web/src/lib/repo.ts:12" in new.body
        assert "please do it" in new.body and "mifal:wf:default" in new.labels
        assert attention_mod._stub_items(SimpleNamespace(engine=h.engine, id="repo"), "Repo") == []
        with pytest.raises(StubError):  # decided once
            await stubs_mod.act(h.rt, h.gh, r.id, "drop")
        await h.rt.stop()

    run(main())


def gate_create_issue(h, monkeypatch):
    """`create_issue` counted, and held on a gate until the test opens it."""
    created = []
    started, gate = asyncio.Event(), asyncio.Event()
    real = h.gh.create_issue
    loop = asyncio.get_running_loop()

    def create_issue(*args, **kwargs):
        created.append(args)
        loop.call_soon_threadsafe(started.set)
        asyncio.run_coroutine_threadsafe(gate.wait(), loop).result()
        return real(*args, **kwargs)

    monkeypatch.setattr(h.gh, "create_issue", create_issue)
    return created, started, gate


def test_two_concurrent_ticket_clicks_create_one_follow_up(tmp_path, monkeypatch):
    async def main():
        h, spy, n = await orphaned_after_sync(tmp_path)
        [r] = rows(h)
        created, started, gate = gate_create_issue(h, monkeypatch)
        first = asyncio.create_task(stubs_mod.act(h.rt, h.gh, r.id, "ticket"))
        await started.wait()
        with pytest.raises(StubError):
            await stubs_mod.act(h.rt, h.gh, r.id, "ticket")
        with pytest.raises(StubError):  # drop and repoint cannot overwrite a stub that is being resolved
            await stubs_mod.act(h.rt, h.gh, r.id, "drop")
        gate.set()
        out = await first
        assert len(created) == 1 and out.status == "resolved" and out.resolved_ticket is not None
        with pytest.raises(StubError):
            await stubs_mod.act(h.rt, h.gh, r.id, "drop")
        assert rows(h)[0].status == "resolved"
        await h.rt.stop()

    run(main())


def test_a_mark_failure_after_create_issue_does_not_create_a_second_ticket(tmp_path, monkeypatch):
    async def main():
        h, spy, n = await orphaned_after_sync(tmp_path)
        [r] = rows(h)
        made = []
        real = h.gh.create_issue
        monkeypatch.setattr(h.gh, "create_issue", lambda *a, **k: made.append(a) or real(*a, **k))

        async def broken(*args, **kwargs):
            raise RuntimeError("db is gone")

        monkeypatch.setattr(stubs_mod, "_mark", broken)
        with pytest.raises(RuntimeError):
            await stubs_mod.act(h.rt, h.gh, r.id, "ticket")
        assert len(made) == 1 and rows(h)[0].status == "resolving"
        with pytest.raises(StubError):  # the owner clicks again
            await stubs_mod.act(h.rt, h.gh, r.id, "ticket")
        assert await stubs_mod.on_merged(h.rt, h.gh, r.waits_on) == 0  # and the next pass
        assert len(made) == 1
        await h.rt.stop()

    run(main())


def test_a_create_issue_failure_gives_the_claim_back(tmp_path, monkeypatch):
    async def main():
        h, spy, n = await orphaned_after_sync(tmp_path)
        [r] = rows(h)
        real = h.gh.create_issue

        def boom(*a, **k):
            raise RuntimeError("GitHub is down")

        monkeypatch.setattr(h.gh, "create_issue", boom)
        with pytest.raises(RuntimeError):
            await stubs_mod.act(h.rt, h.gh, r.id, "ticket")
        assert rows(h)[0].status == "orphaned"
        monkeypatch.setattr(h.gh, "create_issue", real)
        out = await stubs_mod.act(h.rt, h.gh, r.id, "ticket")
        assert out.status == "resolved"
        await h.rt.stop()

    run(main())


def test_re_point_waits_on_the_new_ticket_and_resolves_when_it_merges(tmp_path):
    async def main():
        h, spy, n = await orphaned_after_sync(tmp_path)
        h.gh.add_issue("new blocker", labels=(), number=9400)
        h.gh.add_issue("done blocker", labels=(), number=9401)
        h.gh.close_issue(9401)
        [r] = rows(h)
        for bad in (None, 1, 9999, 9401):  # none, the owner's own, missing, closed
            with pytest.raises(StubError):
                await stubs_mod.act(h.rt, h.gh, r.id, "repoint", bad)
        out = await stubs_mod.act(h.rt, h.gh, r.id, "repoint", 9400)
        assert (out.status, out.waits_on, out.resolution) == ("open", 9400, "")
        h.gh.close_issue(n)
        merge_blocker(h, 9400)
        await sync_cleanup(h)
        [r] = rows(h)
        assert r.status == "resolved" and r.resolved_ticket is not None
        await h.rt.stop()

    run(main())


def test_drop_resolves_the_stub_with_the_note_and_unknown_ids_are_refused(tmp_path):
    async def main():
        h, spy, n = await orphaned_after_sync(tmp_path)
        [r] = rows(h)
        out = await stubs_mod.act(h.rt, h.gh, r.id, "drop", note="  fine as it is ")
        assert (out.status, out.resolution) == ("dropped", "fine as it is") and out.resolved_at is not None
        with pytest.raises(StubError) as missing:
            await stubs_mod.act(h.rt, h.gh, 9999, "drop")
        assert missing.value.missing
        with pytest.raises(StubError):
            await stubs_mod.act(h.rt, h.gh, r.id, "explode")
        await h.rt.stop()

    run(main())


def test_the_umbrella_shows_an_orphaned_stub_and_closes_once_it_is_dropped(tmp_path):
    async def main():
        blocker = 9500
        h, spy, n = make(tmp_path, [coder(handoff(stub(blocker)), "src/a.py")], umbrellas=True, waits=(blocker,))
        other = h.issue("other", labels=())
        u = checklist_umbrella(h, [n, other])
        await h.rt.start()
        await h.run_to_idle()
        await h.rt.sync_now()
        h.gh.close_issue(blocker, reason="not_planned")
        await sync_cleanup(h)
        await h.rt.sync_now()
        body = h.gh.get_issue(u).body
        assert "**orphaned: needs your decision**" in body and "#9500 was closed as not planned" in body
        h.gh.close_issue(n)
        h.gh.close_issue(other)
        await h.rt.sync_now()
        assert h.gh.get_issue(u).state == "open"  # an orphaned stub is unfinished work
        [r] = rows(h)
        await stubs_mod.act(h.rt, h.gh, r.id, "drop", note="fine")
        await h.rt.sync_now()
        assert h.gh.get_issue(u).state == "closed"
        assert "## Open stubs" not in h.gh.get_issue(u).body
        await h.rt.stop()

    run(main())


def test_render_block_marks_only_orphaned_rows():
    ok = StubRow(run_ticket="1", run_seq=1, file="a.py", line=3, waits_on=5, what="x")
    bad = StubRow(run_ticket="1", run_seq=1, file="b.py", line=4, waits_on=6, what="y", status="orphaned", resolution="#6 does not exist")
    block = render_block([ok, bad])
    [a, b] = [ln for ln in block.splitlines() if ln.startswith("- ")]
    assert "orphaned" not in a and "orphaned: needs your decision" in b and "#6 does not exist" in b
    assert stubs_mod.brief_section([], [bad]).count("ORPHANED") == 1


def test_a_stub_check_failure_on_github_leaves_the_stub_open(tmp_path):
    async def main():
        h, spy, n = make(tmp_path, [coder(handoff(stub(9600)), "src/a.py")], waits=(9600,))
        await h.rt.start()
        await h.run_to_idle()
        with Session(h.engine) as s:
            assert s.get(StubRow, rows(h)[0].id).status == "open"
        h.gh.close_issue(9600, reason="not_planned")
        gh = SimpleNamespace(get_issue=lambda number: (_ for _ in ()).throw(RuntimeError("GitHub request failed: timed out")))
        await stubs_mod.check_waiting(h.rt, gh, set())
        assert [r.status for r in rows(h)] == ["open"]  # a transient failure is not an answer
        await h.rt.stop()

    run(main())
