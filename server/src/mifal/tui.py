"""`mifal tui`: a full-screen terminal app over the board, triage and the latest merged tickets (docs/cli.md).

Textual, imported only by `mifal tui`, so every other command starts as fast as before. `TuiData` is the only thing
that talks to the server (the same `issue_client.Client` the other commands use); the app loads through it in a
thread so the screen never blocks. Textual itself honours NO_COLOR.
"""

from __future__ import annotations

import asyncio
from typing import Any

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.containers import Vertical
from textual.widgets import DataTable, Footer, Header, Label, OptionList, Static, TabbedContent, TabPane

from .cli_style import ago, clean, column_color, duration, one_line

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


def cell(value: object, style: str = "") -> Text:
    """A table cell that is never parsed as markup: titles come from strangers."""
    return Text(clean(value), style=style)


def rich_color(name: str | None) -> str:
    """`cli_style` colour names as Rich styles (its "gray" is Rich's bright black)."""
    return "bright_black" if name == "gray" else (name or "")


_RUN_COLOR = {"succeeded": "green", "done": "green", "failed": "red", "cancelled": "red", "running": "yellow",
              "queued": "yellow", "waiting": "yellow"}


def placeholder(table: DataTable, text: str) -> None:
    """The empty state of a table: one dim row, so a blank tab is never mistaken for a broken one."""
    row = [cell("")] * len(table.columns)
    row[min(1, len(row) - 1)] = cell(text, "dim italic")
    table.add_row(*row)


def keep_cursor(table: DataTable, row: int) -> None:
    """After `clear()` the cursor is at row 0: put it back where it was (or on the last row)."""
    if table.row_count:
        table.move_cursor(row=min(row, table.row_count - 1))


class PickBoard(ModalScreen[str | None]):
    """Choose the board (workflow) a ticket goes to."""

    BINDINGS = [Binding("escape", "dismiss(None)", "Cancel")]

    def __init__(self, boards: list[str], number: int | None = None, priority: str = "normal") -> None:
        super().__init__()
        self.boards = boards
        self.number = number
        self.priority = priority

    def compose(self) -> ComposeResult:
        with Vertical(id="pick-box"):
            yield Label(f"Triage #{self.number} to which board?" if self.number else "Triage to which board?", id="pick-title")
            yield Label(f"Priority: {self.priority} (Esc, press p to change it, then b again)", id="pick-hint")
            yield OptionList(*self.boards, id="pick")

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self.boards[event.option_index])


class MifalApp(App[None]):
    TITLE = "mifal"
    CSS = "DataTable { height: 1fr; } #status { height: auto; max-height: 3; padding: 0 1; } #pick-box { margin: 4 8; height: auto; } #pick-title { text-style: bold; } #pick-hint { color: $text-muted; }"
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
        self._loaded = False  # a load has succeeded: the tables hold real data
        self._last_error = ""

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

    def say(self, text: str, error: bool = False) -> None:
        status = self.query_one("#status", Static)
        status.update(Text(clean(text), style="bold red" if error else ""))
        status.tooltip = clean(text) if error else None  # the full text, when the row is clipped

    def action_refresh(self) -> None:
        self.run_worker(self._load(), exclusive=True, group="load")

    async def _load(self) -> bool:
        """Reload the three tabs. False (with the error in the status bar) when the server could not be read."""
        self.say("Loading…")
        try:
            workflows = await asyncio.to_thread(self.data.workflows)
            self.workflow_ids = [w["meta"]["id"] for w in workflows if w["meta"].get("active_version")] or [w["meta"]["id"] for w in workflows]
            self.workflow = min(self.workflow, max(len(self.workflow_ids) - 1, 0))
            board = await asyncio.to_thread(self.data.board, self.workflow_ids[self.workflow]) if self.workflow_ids else None
            triage = await asyncio.to_thread(self.data.triage)
            merged = await asyncio.to_thread(self.data.merged)
        except Exception as exc:  # the server is down or answered an error: show it, keep the app open
            self._last_error = clean(str(exc))
            self.say(f"Error: {exc}" + (" (showing old data)" if self._loaded else ""), error=True)
            if not self._loaded:
                for name in ("#board-table", "#triage-table", "#merged-table"):
                    table = self.query_one(name, DataTable)
                    table.clear()
                    placeholder(table, "Could not load; press r to retry")
            return False
        self._loaded = True
        self._show_board(board)
        self._show_triage(triage)
        table = self.query_one("#merged-table", DataTable)
        at = table.cursor_row
        table.clear()
        if not merged.get("tickets"):
            placeholder(table, "No merged tickets")
        for t in merged.get("tickets") or []:
            table.add_row(*(cell(v) for v in (t.get("number") or "-", one_line(t.get("title", ""), 60), f"#{t['pr']}" if t.get("pr") else "-", ago(t.get("merged_at")), duration(t.get("total_ms")))))
        empty = [name for name, rows in (("cards", board and board["cards"]), ("untriaged tickets" if not self.recent else "recently triaged tickets", self.triage_rows), ("merged tickets", merged.get("tickets"))) if not rows]
        note = f" · none: {', '.join(empty)}" if empty else ""
        keep_cursor(table, at)
        self.say(f"board {self.workflow_ids[self.workflow] if self.workflow_ids else '-'} · priority {self.priority}{note}")
        return True

    def _show_board(self, board: dict[str, Any] | None) -> None:
        table = self.query_one("#board-table", DataTable)
        at = table.cursor_row
        table.clear()
        if board is None:
            placeholder(table, "No boards")
            return
        cards: dict[str, list[dict[str, Any]]] = {}
        for card in board["cards"]:
            cards.setdefault(card["column"], []).append(card)
        known = {c["id"] for c in board["columns"]}
        columns = [(c["id"], c["title"], c.get("kind")) for c in board["columns"]]
        columns += [(cid, cid, None) for cid in cards if cid not in known]  # a card in a column the board lost
        for cid, title, kind in columns:
            head = cell(title, f"bold {rich_color(column_color(kind or ''))}".strip())
            mine = cards.get(cid, [])
            if not mine:  # an empty column stays visible, as in `mifal board show`
                table.add_row(head, cell(""), cell("(empty)", "bright_black"), cell(""))
            for n, card in enumerate(mine):
                status = (card.get("run") or {}).get("status", "")
                table.add_row(head if n == 0 else cell(""), cell(card["number"]), cell(one_line(card["title"], 60)),
                              cell(status, rich_color(_RUN_COLOR.get(status, "bright_black" if status else ""))))
        keep_cursor(table, at)

    def _show_triage(self, listing: dict[str, Any]) -> None:
        self.triage_rows = listing.get("recent" if self.recent else "items") or []
        table = self.query_one("#triage-table", DataTable)
        at = table.cursor_row
        table.clear()
        if not self.triage_rows:
            placeholder(table, "Nothing recently triaged" if self.recent else "Nothing untriaged")
        for row in self.triage_rows:
            if self.recent:
                what = f"{row.get('board') or '-'} / {row.get('priority') or '-'}" + (" (undo)" if row.get("undo_available") else "")
                when = ago(row.get("triaged_at"))
            else:
                sug = row.get("suggestion")
                what = f"{sug['board']} ({round(sug['confidence'] * 100)}%)" if sug else "-"
                when = ago(row.get("arrived_at"))
            table.add_row(*(cell(v) for v in (row["number"], one_line(row["title"], 60), what, when)))
        keep_cursor(table, at)

    # -- actions ------------------------------------------------------------------------------

    def _selected_ticket(self) -> dict[str, Any] | None:
        table = self.query_one("#triage-table", DataTable)
        if self.query_one(TabbedContent).active != "triage" or not self.triage_rows or table.cursor_row >= len(self.triage_rows):
            return None
        return self.triage_rows[table.cursor_row]

    def _act(self, label: Any, fn, *args: Any) -> None:
        """Run `fn` in a thread, then show `label` (a text, or a function of the result) and reload."""

        async def go() -> None:
            try:
                result = await asyncio.to_thread(fn, *args)
            except Exception as exc:
                self.say(f"Error: {exc}", error=True)
                return
            message = label(result) if callable(label) else label
            if await self._load():
                self.say(message)
            else:  # the action went through: do not let the success message hide the failed refresh
                self.say(f"{message}, but the refresh failed: {self._last_error}", error=True)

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

    def _ticket_for(self, recent: bool) -> dict[str, Any] | None:
        """The selected triage row, or None after telling the user why this key does nothing here."""
        if self.query_one(TabbedContent).active != "triage":
            self.say("Switch to the Triage tab first.")
        elif self.recent != recent:
            self.say("Press t to list the recently triaged tickets." if recent else "Press t to list the untriaged tickets.")
        elif (ticket := self._selected_ticket()) is None:
            self.say("No ticket selected.")
        else:
            return ticket
        return None

    def action_apply(self) -> None:
        ticket = self._ticket_for(False)
        if ticket is None:
            return
        number = ticket["number"]

        def message(result: Any) -> str:
            skipped = [s for s in (result or {}).get("skipped") or [] if s.get("number") == number]
            if skipped:
                return f"Skipped #{number}: {skipped[0].get('reason', '')}"
            return f"Applied the suggestion for #{number}"

        self._act(message, self.data.triage_apply, number)

    def action_undo(self) -> None:
        ticket = self._ticket_for(True)
        if ticket:
            self._act(f"Undid #{ticket['number']}", self.data.triage_undo, ticket["number"])

    def action_pick_board(self) -> None:
        ticket = self._ticket_for(False)
        if not ticket:
            return
        if not self.workflow_ids:
            self.say("This repo has no boards.")
            return

        def chosen(board: str | None) -> None:
            if board:
                self._act(f"Triaged #{ticket['number']} -> {board}", self.data.triage_set, ticket["number"], board, self.priority)

        self.push_screen(PickBoard(self.workflow_ids, ticket['number'], self.priority), chosen)
