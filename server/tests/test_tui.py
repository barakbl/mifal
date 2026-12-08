"""`mifal tui` driven by Textual's pilot against a fake `TuiData`."""

from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("textual")

from textual.widgets import DataTable, TabbedContent

from mifal.tui import MifalApp


class FakeData:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def workflows(self):
        return [{"meta": {"id": "default", "active_version": 1}}]

    def board(self, workflow):
        return {
            "columns": [{"id": "ready", "title": "Ready"}],
            "cards": [{"number": 3, "title": "Fix it", "column": "ready", "run": {"status": "queued"}}],
        }

    def triage(self):
        return {"items": [{"number": 7, "title": "Crash", "arrived_at": "2020-01-01T00:00:00+00:00", "suggestion": {"board": "default", "confidence": 0.8}}], "recent": []}

    def merged(self, last=30):
        return {"tickets": [{"number": 9, "title": "Done", "pr": 12, "merged_at": None, "total_ms": 5000}]}

    def triage_set(self, number, board, priority):
        self.calls.append(("set", number, board, priority))

    def triage_apply(self, number):
        self.calls.append(("apply", number))

    def triage_undo(self, number):
        self.calls.append(("undo", number))


def run(coro):
    return asyncio.run(coro)


async def _settled(app, pilot) -> None:
    await app.workers.wait_for_complete()
    await pilot.pause()


def test_tabs_load_and_apply_triggers_the_call():
    data = FakeData()

    async def go():
        app = MifalApp(data)
        async with app.run_test() as pilot:
            await _settled(app, pilot)
            assert app.query_one("#board-table", DataTable).row_count == 1
            assert app.query_one("#triage-table", DataTable).row_count == 1
            assert app.query_one("#merged-table", DataTable).row_count == 1
            app.query_one(TabbedContent).active = "triage"
            await pilot.pause()
            await pilot.press("a")
            await _settled(app, pilot)
            await pilot.press("q")

    run(go())
    assert data.calls == [("apply", 7)]


def test_pick_board_sets_the_ticket_and_server_errors_stay_in_the_app():
    data = FakeData()

    async def go():
        app = MifalApp(data)
        async with app.run_test() as pilot:
            await _settled(app, pilot)
            app.query_one(TabbedContent).active = "triage"
            await pilot.pause()
            await pilot.press("p", "b")
            await pilot.pause()
            await pilot.press("enter")
            await _settled(app, pilot)
            data.workflows = lambda: (_ for _ in ()).throw(RuntimeError("down"))
            await pilot.press("r")
            await _settled(app, pilot)
            assert "down" in str(app.query_one("#status").render())
            await pilot.press("q")

    run(go())
    assert data.calls == [("set", 7, "default", "high")]


def test_skipped_apply_is_reported_and_brackets_in_titles_are_literal():
    data = FakeData()
    data.triage = lambda: {"items": [{"number": 7, "title": "[BUG] a [/x] b \x1b]52;c;x\x07", "arrived_at": None, "suggestion": None}], "recent": []}
    data.triage_apply = lambda number: {"applied": [], "skipped": [{"number": number, "reason": "no suggestion"}]}

    async def go():
        app = MifalApp(data)
        async with app.run_test() as pilot:
            await _settled(app, pilot)
            await pilot.press("a")  # still on the Board tab: says why nothing happens
            await pilot.pause()
            assert "Triage tab" in str(app.query_one("#status").render())
            app.query_one(TabbedContent).active = "triage"
            await pilot.pause()
            await pilot.press("a")
            await _settled(app, pilot)
            assert "Skipped #7: no suggestion" in str(app.query_one("#status").render())
            await pilot.press("q")

    run(go())
