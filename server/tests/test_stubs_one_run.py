"""Issue #1250: one merge starts one `feedback` run per owner ticket, and a stand-in cannot wait on its own umbrella.
Fake GitHub and agents only."""

from __future__ import annotations

from sqlmodel import Session
from test_stubs import coder, handoff, make, merge_blocker, rows, run, stub, sync_cleanup
from test_umbrellas import checklist_umbrella

from mifal.db import StubRow
from mifal.runtime import stubs as stubs_mod
from mifal.runtime.stubs import StubError

WHAT = "switch triageExitPath to the list route"


def add_row(h, owner: int, seq: int, waits_on: int, what: str = WHAT) -> None:
    with Session(h.engine) as s:
        s.add(StubRow(run_ticket=str(owner), run_seq=seq, file="a.py", line=1, waits_on=waits_on, what=what))
        s.commit()


async def owner_with_pr(tmp_path, blocker: int = 9100, *extra: int):
    h, spy, n = make(tmp_path, [coder(handoff(), "src/a.py")], waits=(blocker, *extra))
    await h.rt.start()
    await h.run_to_idle()
    return h, spy, n


def test_two_rows_with_the_same_text_start_one_run_and_stay_resolved(tmp_path):
    async def main():
        h, spy, n = await owner_with_pr(tmp_path)
        add_row(h, n, 1, 9100)
        add_row(h, n, 2, 9100)
        merge_blocker(h, 9100)
        await sync_cleanup(h)
        rs = rows(h)
        assert [r.status for r in rs] == ["resolved", "resolved"]
        assert rs[0].resolution == rs[1].resolution and "feedback run" in rs[0].resolution
        rec = h.record(n)
        assert rec.kind == "feedback" and rec.feedback.note == f"{WHAT}, now that #9100 merged"
        seq = rec.seq
        await h.run_to_idle()
        await sync_cleanup(h)
        await stubs_mod.on_merged(h.rt, h.gh, 9100)
        await h.run_to_idle()
        assert h.record(n).seq == seq
        await h.rt.stop()

    run(main())


def test_a_failed_run_starts_no_other_run_for_the_same_rows(tmp_path):
    async def main():
        boom = {"match": {"role": "coder", "prompt_has": "now that #9100 merged"}, "error": "boom"}
        h, spy, n = make(tmp_path, [boom, coder(handoff(), "src/a.py")], waits=(9100,))
        await h.rt.start()
        await h.run_to_idle()
        add_row(h, n, 1, 9100)
        add_row(h, n, 2, 9100)
        merge_blocker(h, 9100)
        await sync_cleanup(h)
        seq = h.record(n).seq
        assert h.record(n).kind == "feedback"
        await h.run_to_idle()
        assert h.record(n).status == "failed"
        await sync_cleanup(h)
        await stubs_mod.on_merged(h.rt, h.gh, 9100)
        await h.run_to_idle()
        assert h.record(n).seq == seq
        assert [r.status for r in rows(h)] == ["resolved", "resolved"]
        await h.rt.stop()

    run(main())


def test_two_different_texts_are_both_in_the_one_run(tmp_path):
    async def main():
        h, spy, n = await owner_with_pr(tmp_path)
        add_row(h, n, 1, 9100, "first stand-in")
        add_row(h, n, 2, 9100, "second stand-in")
        merge_blocker(h, 9100)
        await sync_cleanup(h)
        assert [r.status for r in rows(h)] == ["resolved", "resolved"]
        rec = h.record(n)
        assert "first stand-in" in rec.feedback.note and "second stand-in" in rec.feedback.note
        await h.run_to_idle()
        prompts = spy.prompts("coder")
        assert any("first stand-in" in p and "second stand-in" in p for p in prompts)
        await h.rt.stop()

    run(main())


def test_a_busy_owner_keeps_all_rows_open_and_a_later_pass_starts_one_run(tmp_path):
    async def main():
        h, spy, n = await owner_with_pr(tmp_path)
        add_row(h, n, 1, 9100)
        add_row(h, n, 2, 9100, "other")
        merge_blocker(h, 9100)
        h.rt.merge_stage_active = lambda _n: True  # type: ignore[method-assign]
        before = h.record(n).seq
        assert await stubs_mod.on_merged(h.rt, h.gh, 9100) == 0
        assert [r.status for r in rows(h)] == ["open", "open"] and h.record(n).seq == before
        del h.rt.merge_stage_active
        assert await stubs_mod.on_merged(h.rt, h.gh, 9100) == 2
        assert h.record(n).seq == before + 1 and h.record(n).kind == "feedback"
        await h.run_to_idle()
        await h.rt.stop()

    run(main())


def test_rows_of_other_tickets_stay_open_and_two_owners_get_one_run_each(tmp_path):
    async def main():
        h, spy, n = await owner_with_pr(tmp_path, 9100, 9101)
        other = h.issue("second owner")
        await h.run_to_idle()
        add_row(h, n, 1, 9100)
        add_row(h, n, 1, 9101, "waits on another")
        add_row(h, other, 1, 9100)
        merge_blocker(h, 9100)
        assert await stubs_mod.on_merged(h.rt, h.gh, 9100) == 2
        by = {(r.run_ticket, r.waits_on): r for r in rows(h)}
        assert by[(str(n), 9101)].status == "open"
        assert by[(str(n), 9100)].resolution != by[(str(other), 9100)].resolution
        assert h.record(n).kind == "feedback" and h.record(other).kind == "feedback"
        await h.run_to_idle()
        await h.rt.stop()

    run(main())


def test_a_failed_mark_after_create_run_starts_no_second_run(tmp_path, monkeypatch):
    async def main():
        h, spy, n = await owner_with_pr(tmp_path)
        add_row(h, n, 1, 9100)
        add_row(h, n, 2, 9100, "other")
        merge_blocker(h, 9100)

        def boom(*a, **k):
            raise RuntimeError("db down")

        monkeypatch.setattr(stubs_mod, "_mark_all", boom)
        before = h.record(n).seq
        assert await stubs_mod.on_merged(h.rt, h.gh, 9100) == 0  # the failure is logged, not raised
        assert h.record(n).seq == before + 1 and h.record(n).kind == "feedback"
        assert [r.status for r in rows(h)] == ["resolving", "resolving"]
        await h.run_to_idle()
        assert await stubs_mod.on_merged(h.rt, h.gh, 9100) == 0
        await h.run_to_idle()
        assert h.record(n).seq == before + 1  # no second run for the same stubs
        await h.rt.stop()

    run(main())


def test_a_failed_create_run_gives_the_stubs_back(tmp_path, monkeypatch):
    async def main():
        h, spy, n = await owner_with_pr(tmp_path)
        add_row(h, n, 1, 9100)
        add_row(h, n, 2, 9100, "other")
        merge_blocker(h, 9100)
        real = h.rt.create_run

        def boom(*a, **k):
            raise RuntimeError("db down")

        monkeypatch.setattr(h.rt, "create_run", boom)
        assert await stubs_mod.on_merged(h.rt, h.gh, 9100) == 0
        assert [r.status for r in rows(h)] == ["open", "open"]
        monkeypatch.setattr(h.rt, "create_run", real)
        assert await stubs_mod.on_merged(h.rt, h.gh, 9100) == 2
        await h.run_to_idle()
        await h.rt.stop()

    run(main())


# ---- the own umbrella ----------------------------------------------------------------------------------------------


async def sub_of_umbrella(tmp_path):
    h, spy, n = make(tmp_path, [coder(handoff(), "src/a.py")], umbrellas=True)
    other = h.issue("other", labels=())
    u = checklist_umbrella(h, [n, other])
    await h.rt.start()
    await h.rt.sync_now()
    return h, n, other, u


def test_a_declared_stub_on_the_own_umbrella_is_orphaned_at_once(tmp_path):
    async def main():
        h, n, other, u = await sub_of_umbrella(tmp_path)
        add_row(h, n, 1, u)
        assert await stubs_mod.validate_declared(h.rt, h.gh, str(n), 1) == 1
        [r] = rows(h)
        assert r.status == "orphaned" and r.resolution == f"#{u} is the umbrella of #{n}"
        await h.rt.stop()

    run(main())


def test_an_open_row_on_the_own_umbrella_is_orphaned_by_the_sync_pass_and_the_umbrella_closes_after_a_drop(tmp_path):
    async def main():
        h, n, other, u = await sub_of_umbrella(tmp_path)
        add_row(h, n, 1, u)
        await sync_cleanup(h)
        [r] = rows(h)
        assert r.status == "orphaned" and r.resolution == f"#{u} is the umbrella of #{n}"
        h.gh.close_issue(n)
        h.gh.close_issue(other)
        await h.rt.sync_now()
        assert h.gh.get_issue(u).state == "open"
        await stubs_mod.act(h.rt, h.gh, r.id, "drop", note="fine")
        await h.rt.sync_now()
        assert h.gh.get_issue(u).state == "closed"
        await h.rt.stop()

    run(main())


def test_a_sibling_or_a_foreign_umbrella_stays_open(tmp_path):
    async def main():
        h, n, other, u = await sub_of_umbrella(tmp_path)
        foreign = checklist_umbrella(h, [h.issue("third", labels=())], title="Foreign")
        add_row(h, n, 1, other)
        add_row(h, n, 1, foreign, "foreign")
        await sync_cleanup(h)
        assert [r.status for r in rows(h)] == ["open", "open"]
        await h.rt.stop()

    run(main())


def test_re_pointing_to_the_own_umbrella_is_refused(tmp_path):
    async def main():
        h, n, other, u = await sub_of_umbrella(tmp_path)
        add_row(h, n, 1, 9999)
        with Session(h.engine) as s:
            row = s.get(StubRow, rows(h)[0].id)
            row.status, row.resolution = "orphaned", "gone"
            s.add(row)
            s.commit()
        try:
            await stubs_mod.act(h.rt, h.gh, rows(h)[0].id, "repoint", ticket=u)
        except StubError as exc:
            assert str(exc) == f"#{u} is the umbrella of #{n}"
        else:
            raise AssertionError("refused")
        assert rows(h)[0].status == "orphaned"
        await h.rt.stop()

    run(main())
