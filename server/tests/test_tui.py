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


def _status(app) -> str:
    return str(app.query_one("#status").render())


def test_empty_tables_show_a_placeholder_and_empty_columns_stay_visible():
    data = FakeData()
    data.board = lambda w: {"columns": [{"id": "ready", "title": "Ready", "kind": "ready"}, {"id": "done", "title": "Done", "kind": "done"}], "cards": []}
    data.triage = lambda: {"items": [], "recent": []}
    data.merged = lambda last=30: {"tickets": []}

    async def go():
        app = MifalApp(data)
        async with app.run_test() as pilot:
            await _settled(app, pilot)
            board = app.query_one("#board-table", DataTable)
            assert [str(board.get_row_at(i)[2]) for i in range(board.row_count)] == ["(empty)", "(empty)"]
            assert str(app.query_one("#triage-table", DataTable).get_row_at(0)[1]) == "Nothing untriaged"
            assert str(app.query_one("#merged-table", DataTable).get_row_at(0)[1]) == "No merged tickets"
            await pilot.press("q")

    run(go())


def test_board_cells_are_coloured_and_a_column_name_is_not_repeated():
    data = FakeData()
    data.board = lambda w: {
        "columns": [{"id": "ready", "title": "Ready", "kind": "ready"}],
        "cards": [{"number": 3, "title": "A", "column": "ready", "run": {"status": "failed"}},
                  {"number": 4, "title": "B", "column": "ready", "run": {"status": "running"}}],
    }

    async def go():
        app = MifalApp(data)
        async with app.run_test() as pilot:
            await _settled(app, pilot)
            table = app.query_one("#board-table", DataTable)
            first, second = table.get_row_at(0), table.get_row_at(1)
            assert str(first[0]) == "Ready" and "cyan" in str(first[0].style)
            assert str(second[0]) == ""
            assert "red" in str(first[3].style) and "yellow" in str(second[3].style)
            await pilot.press("q")

    run(go())


def test_a_failed_first_load_is_styled_with_a_tooltip_and_placeholders():
    data = FakeData()
    data.workflows = lambda: (_ for _ in ()).throw(RuntimeError("connection refused " * 10))

    async def go():
        app = MifalApp(data)
        async with app.run_test() as pilot:
            await _settled(app, pilot)
            status = app.query_one("#status")
            assert "connection refused" in _status(app) and any("red" in str(sp.style) for sp in status.render().spans)
            assert "connection refused" in str(status.tooltip)
            assert "retry" in str(app.query_one("#board-table", DataTable).get_row_at(0)[1])
            await pilot.press("q")

    run(go())


def test_the_picker_has_a_title_and_the_cursor_stays_after_applying_one_ticket():
    data = FakeData()
    data.triage = lambda: {"items": [{"number": n, "title": f"T{n}", "arrived_at": None, "suggestion": None} for n in (7, 8, 9)], "recent": []}

    async def go():
        app = MifalApp(data)
        async with app.run_test() as pilot:
            await _settled(app, pilot)
            app.query_one(TabbedContent).active = "triage"
            await pilot.pause()
            table = app.query_one("#triage-table", DataTable)
            table.move_cursor(row=1)
            await pilot.press("b")
            await pilot.pause()
            assert "Triage #8" in str(app.screen.query_one("#pick-title").render())
            assert "Priority: normal" in str(app.screen.query_one("#pick-hint").render())
            await pilot.press("enter")
            await _settled(app, pilot)
            assert table.cursor_row == 1
            await pilot.press("q")

    run(go())
    assert data.calls == [("set", 8, "default", "normal")]


def test_a_failed_refresh_after_an_action_is_not_hidden_by_the_success_message():
    data = FakeData()

    def apply(number):
        data.calls.append(("apply", number))
        data.workflows = lambda: (_ for _ in ()).throw(RuntimeError("down"))

    data.triage_apply = apply

    async def go():
        app = MifalApp(data)
        async with app.run_test() as pilot:
            await _settled(app, pilot)
            app.query_one(TabbedContent).active = "triage"
            await pilot.pause()
            await pilot.press("a")
            await _settled(app, pilot)
            assert "Applied the suggestion for #7, but the refresh failed: down" in _status(app)
            await pilot.press("q")

    run(go())
