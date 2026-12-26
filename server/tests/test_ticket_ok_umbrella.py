"""#1471: an umbrella started by the start label queues the sub-tickets that need no OK, and leaves another author's
waiting for the owner (docs/security.md). Real git with a bare origin, as test_stacked_runs.py."""

from __future__ import annotations

import asyncio

from test_stacked_runs import UMBRELLA, make

from mifal import board as board_mod
from mifal import ticket_ok
from mifal.home import open_home, save_global_settings
from mifal.schemas import GlobalSettings


def build(h, authors: list[str | None]) -> list[int]:
    assert h.gh.add_issue("Umbrella", body="Plan.", labels=("mifal:ready",), author=None).number == UMBRELLA
    kids = [h.gh.add_issue(f"Part {i + 1}", body="Do it.", labels=(), author=a).number for i, a in enumerate(authors)]
    h.gh.set_sub_issues(UMBRELLA, kids)
    return kids


def test_the_start_label_queues_the_owners_sub_tickets_and_leaves_another_authors_waiting(tmp_path):
    async def main():
        h = make(tmp_path)
        mine, theirs = build(h, [None, "mallory"])
        await h.rt.start()
        await h.rt.sync_now()
        assert h.rt.index.latest_for_issue(mine) is not None  # the owner's own sub-ticket is queued
        assert h.rt.index.latest_for_issue(theirs) is None and ticket_ok.get(h.engine, theirs) is None
        card = next(c for c in board_mod.build_board(h.project, h.engine, h.rt, "default").cards if c.number == theirs)
        assert card.awaiting_ok is True and card.column == "backlog"  # "Send to Ready" asks for the OK
        await h.rt.stop()

    asyncio.run(main())


def test_a_waiting_sub_ticket_shows_on_a_default_board(tmp_path):
    async def main():
        from mifal.workflows import WorkflowStore  # noqa: PLC0415

        h = make(tmp_path)
        WorkflowStore(h.project).update_meta("default", backlog="labeled")  # the default setting
        _, theirs = build(h, [None, "mallory"])
        await h.rt.start()
        await h.rt.sync_now()
        card = next((c for c in board_mod.build_board(h.project, h.engine, h.rt, "default").cards if c.number == theirs), None)
        assert card is not None and card.awaiting_ok is True and card.column == "backlog"
        await h.rt.stop()

    asyncio.run(main())


def test_an_auto_take_author_starts_as_before(tmp_path):
    async def main():
        h = make(tmp_path)
        save_global_settings(open_home(), GlobalSettings(auto_take_authors=["mallory"]))
        _, theirs = build(h, [None, "mallory"])
        await h.rt.start()
        await h.rt.sync_now()
        assert h.rt.index.latest_for_issue(theirs) is not None
        assert ticket_ok.get(h.engine, theirs).ok_by == "auto_take:mallory"
        await h.rt.stop()

    asyncio.run(main())


def test_the_umbrella_card_waits_for_the_ok_of_its_sub_tickets_not_of_its_own_text(tmp_path):
    async def main():
        h = make(tmp_path)
        h.gh.add_issue("Umbrella", body="Plan.", labels=(), author="mallory")  # another author wrote the umbrella itself
        kid = h.gh.add_issue("Part 1", body="Do it.", labels=(), author=None).number
        h.gh.set_sub_issues(UMBRELLA, [kid])
        await h.rt.start()
        await h.rt.sync_now()
        card = next(c for c in board_mod.build_board(h.project, h.engine, h.rt, "default").cards if c.number == UMBRELLA)
        assert card.awaiting_ok is False  # its sub-tickets are the owner's
        await h.rt.stop()

    asyncio.run(main())
