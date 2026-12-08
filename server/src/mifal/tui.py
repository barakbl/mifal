"""`mifal tui`: a full-screen terminal app over the board, triage and the latest merged tickets (docs/cli.md).

Textual, imported only by `mifal tui`, so every other command starts as fast as before. `TuiData` is the only thing
that talks to the server (the same `issue_client.Client` the other commands use); the app loads through it in a
thread so the screen never blocks. Textual itself honours NO_COLOR.
"""

from __future__ import annotations

import asyncio
from typing import Any

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.widgets import DataTable, Footer, Header, OptionList, Static, TabbedContent, TabPane

from .cli_style import ago, duration, one_line

PRIORITIES = ("low", "normal", "high")


class TuiData:
    """What the app reads and does on the server; tests swap it for a fake."""

    def __init__(self, client: Any) -> None:
        self.client = client

    def workflows(self) -> list[dict[str, Any]]:
        return self.client.get("/workflows")

    def board(self, workflow: str) -> dict[str, Any]:
        return self.client.get(f"/workflows/{workflow}/board")

    def triage(self) -> dict[str, Any]:
        return self.client.get("/triage")

    def merged(self, last: int = 30) -> dict[str, Any]:
        return self.client.get_global(f"/api/time-report?last={last}&repo={self.client.repo}")

    def triage_set(self, number: int, board: str, priority: str) -> Any:
        return self.client.post(f"/triage/{number}", {"board": board, "priority": priority, "labels": []})

    def triage_apply(self, number: int) -> Any:
        return self.client.post("/triage/apply", {"numbers": [number]})

    def triage_undo(self, number: int) -> Any:
        return self.client.post(f"/triage/{number}/undo")


class PickBoard(ModalScreen[str | None]):
    """Choose the board (workflow) a ticket goes to."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, boards: list[str]) -> None:
        super().__init__()
        self.boards = boards

    def compose(self) -> ComposeResult:
        yield OptionList(*self.boards, id="pick")

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self.boards[event.option_index])


class MifalApp(App[None]):
    TITLE = "mifal"
    CSS = "DataTable { height: 1fr; } #status { height: 1; padding: 0 1; } #pick { margin: 4 8; }"
    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("r", "refresh", "Refresh"),
        Binding("w", "next_workflow", "Next board"),
        Binding("b", "pick_board", "Triage to board"),
        Binding("a", "apply", "Apply suggestion"),
        Binding("p", "priority", "Priority"),
        Binding("t", "toggle_recent", "Untriaged/recent"),
        Binding("u", "undo", "Undo"),
    ]

    def __init__(self, data: TuiData) -> None:
        super().__init__()
        self.data = data
        self.workflow_ids: list[str] = []
        self.workflow = 0
        self.priority = "normal"
        self.recent = False
        self.triage_rows: list[dict[str, Any]] = []

    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent(initial="board"):
            with TabPane("Board", id="board"):
                yield DataTable(id="board-table", cursor_type="row")
            with TabPane("Triage", id="triage"):
                yield DataTable(id="triage-table", cursor_type="row")
            with TabPane("Merged", id="merged"):
                yield DataTable(id="merged-table", cursor_type="row")
        yield Static("", id="status")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#board-table", DataTable).add_columns("Column", "#", "Title", "Run")
        self.query_one("#triage-table", DataTable).add_columns("#", "Title", "Suggestion", "When")
        self.query_one("#merged-table", DataTable).add_columns("#", "Title", "PR", "Merged", "Took")
        self.action_refresh()

    # -- loading ------------------------------------------------------------------------------

    def say(self, text: str) -> None:
        self.query_one("#status", Static).update(text)

    def action_refresh(self) -> None:
        self.run_worker(self._load(), exclusive=True, group="load")

    async def _load(self) -> None:
        try:
            workflows = await asyncio.to_thread(self.data.workflows)
            self.workflow_ids = [w["meta"]["id"] for w in workflows if w["meta"].get("active_version")] or [w["meta"]["id"] for w in workflows]
            self.workflow = min(self.workflow, max(len(self.workflow_ids) - 1, 0))
            board = await asyncio.to_thread(self.data.board, self.workflow_ids[self.workflow]) if self.workflow_ids else None
            triage = await asyncio.to_thread(self.data.triage)
            merged = await asyncio.to_thread(self.data.merged)
        except Exception as exc:  # the server is down or answered an error: show it, keep the app open
            self.say(f"Error: {exc}")
            return
        self._show_board(board)
        self._show_triage(triage)
        table = self.query_one("#merged-table", DataTable)
        table.clear()
        for t in merged.get("tickets") or []:
            table.add_row(str(t.get("number") or "-"), one_line(t.get("title", ""), 60), f"#{t['pr']}" if t.get("pr") else "-", ago(t.get("merged_at")), duration(t.get("total_ms")))
        self.say(f"board {self.workflow_ids[self.workflow] if self.workflow_ids else '-'} · priority {self.priority}")

    def _show_board(self, board: dict[str, Any] | None) -> None:
        table = self.query_one("#board-table", DataTable)
        table.clear()
        if board is None:
            return
        titles = {c["id"]: c["title"] for c in board["columns"]}
        order = {c["id"]: i for i, c in enumerate(board["columns"])}
        for card in sorted(board["cards"], key=lambda c: order.get(c["column"], 0)):
            run = card.get("run") or {}
            table.add_row(titles.get(card["column"], card["column"]), str(card["number"]), one_line(card["title"], 60), run.get("status", ""))

    def _show_triage(self, listing: dict[str, Any]) -> None:
        self.triage_rows = listing.get("recent" if self.recent else "items") or []
        table = self.query_one("#triage-table", DataTable)
        table.clear()
        for row in self.triage_rows:
            if self.recent:
                what = f"{row.get('board') or '-'} / {row.get('priority') or '-'}" + (" (undo)" if row.get("undo_available") else "")
                when = ago(row.get("triaged_at"))
            else:
                sug = row.get("suggestion")
                what = f"{sug['board']} ({round(sug['confidence'] * 100)}%)" if sug else "-"
                when = ago(row.get("arrived_at"))
            table.add_row(str(row["number"]), one_line(row["title"], 60), what, when)

    # -- actions ------------------------------------------------------------------------------

    def _selected_ticket(self) -> dict[str, Any] | None:
        table = self.query_one("#triage-table", DataTable)
        if self.query_one(TabbedContent).active != "triage" or not self.triage_rows or table.cursor_row >= len(self.triage_rows):
            return None
        return self.triage_rows[table.cursor_row]

    def _act(self, label: str, fn, *args: Any) -> None:
        async def go() -> None:
            try:
                await asyncio.to_thread(fn, *args)
            except Exception as exc:
                self.say(f"Error: {exc}")
                return
            self.say(label)
            await self._load()

        self.run_worker(go(), group="act")

    def action_next_workflow(self) -> None:
        if self.workflow_ids:
            self.workflow = (self.workflow + 1) % len(self.workflow_ids)
            self.action_refresh()

    def action_priority(self) -> None:
        self.priority = PRIORITIES[(PRIORITIES.index(self.priority) + 1) % len(PRIORITIES)]
        self.say(f"priority {self.priority}")

    def action_toggle_recent(self) -> None:
        self.recent = not self.recent
        self.action_refresh()

    def action_apply(self) -> None:
        ticket = self._selected_ticket()
        if ticket and not self.recent:
            self._act(f"Applied the suggestion for #{ticket['number']}", self.data.triage_apply, ticket["number"])

    def action_undo(self) -> None:
        ticket = self._selected_ticket()
        if ticket and self.recent:
            self._act(f"Undid #{ticket['number']}", self.data.triage_undo, ticket["number"])

    def action_pick_board(self) -> None:
        ticket = self._selected_ticket()
        if not ticket or self.recent or not self.workflow_ids:
            return

        def chosen(board: str | None) -> None:
            if board:
                self._act(f"Triaged #{ticket['number']} -> {board}", self.data.triage_set, ticket["number"], board, self.priority)

        self.push_screen(PickBoard(self.workflow_ids), chosen)
