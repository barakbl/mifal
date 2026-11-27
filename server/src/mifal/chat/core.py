"""Service-agnostic chat logic: authorisation, command parsing, the per-user repo selection and calls into the hub.
Never imports a concrete chat service."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Callable

from fastapi import HTTPException
from sqlmodel import Session

from .. import board as board_mod
from .. import merge_manager
from ..db import IssueRow
from ..home import home_engine
from ..hub import RepoNotFound, RepoUnavailable
from ..runtime.engine import WorkflowInactive
from ..runtime.ports import GitHubError
from ..schemas import BoardCard, CreateIssueRequest, RunSummary
from ..settings import get_setting, set_setting
from .base import Button, IncomingMessage, Reply

if TYPE_CHECKING:
    from ..hub import Hub, RepoContext

log = logging.getLogger("mifal.chat")

HELP = """mifal chat: tap the buttons of /start, or use the commands:
/repos - list repos
/repo <id> - choose the repo to work on
/status - tasks of the chosen repo
/status <n> - one task's latest run
/new <title> - create and start a task (extra lines become the description)
/retry <n> - retry a failed task (resume); `/retry <n> scratch` starts over
/merge [n] - check PRs for conflicts and merge them (all tasks, or one; when the merge manager is on)
/reviewed <n> - mark a task as reviewed so its PR can merge
/help - this text"""

MAX_LIST = 15
EXIT = Button("⬅️ Exit", "m")


def _rows(*rows: list[Button]) -> tuple[tuple[Button, ...], ...]:
    return tuple(tuple(r) for r in rows if r)


def _label(text: str, limit: int = 40) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _cmd(text: str) -> tuple[str, str]:
    """('status', '12') for '/status@mybot 12'; ('', text) when it is not a command."""
    text = text.strip()
    if not text.startswith("/"):
        return "", text
    head, _, rest = text.partition(" ")
    head, _, tail = head.partition("\n")
    if tail:
        rest = tail + ("\n" + rest if rest else "")
    return head[1:].split("@", 1)[0].lower(), rest.strip()


def _card_line(c: BoardCard) -> str:
    state = c.run.status if c.run else c.column
    return f"#{c.number} {c.title[:70]} - {c.column} ({state})"


class ChatController:
    def __init__(self, hub: Hub, allowed: Callable[[str], frozenset[str]]) -> None:
        self.hub = hub
        self._allowed = allowed  # service name -> allowed user ids (read per message: the env file may change)

    # ---- entry point ---------------------------------------------------------------------------

    async def handle(self, msg: IncomingMessage) -> str | Reply | None:
        if msg.user_id not in self._allowed(msg.service):
            log.warning("chat: rejected %s user %s", msg.service, msg.user_id)
            return f"Not authorized (your {msg.service.capitalize()} ID: {msg.user_id})"
        if msg.callback is not None:
            return await self._callback(msg, msg.callback)
        cmd, arg = _cmd(msg.text)
        try:
            if cmd in ("start", "menu"):
                return await self._menu(msg)
            if cmd == "repos":
                return await self._repos(msg)
            if cmd == "repo":
                return self._select(msg, arg)
            if cmd == "status":
                return await self._status(msg, arg)
            if cmd == "new":
                return await self._new(msg, arg)
            if cmd == "retry":
                return await self._retry(msg, arg)
            if cmd == "merge":
                return await self._merge(msg, arg)
            if cmd == "reviewed":
                return await self._reviewed(msg, arg)
        except (RepoNotFound, RepoUnavailable) as exc:
            return str(exc) or "That repo is not available."
        except HTTPException as exc:
            return str(exc.detail)
        except WorkflowInactive as exc:
            return str(exc)
        return HELP

    # ---- selected repo -------------------------------------------------------------------------

    @staticmethod
    def _key(msg: IncomingMessage) -> str:
        return f"chat_repo:{msg.service}:{msg.user_id}"

    def _selected_id(self, msg: IncomingMessage) -> str | None:
        ids = self.hub.ids()
        chosen = get_setting(home_engine(self.hub.home), self._key(msg))
        if isinstance(chosen, str) and chosen in ids:
            return chosen
        return ids[0] if len(ids) == 1 else None

    def _ctx(self, msg: IncomingMessage) -> RepoContext:
        repo_id = self._selected_id(msg)
        if repo_id is None:
            raise HTTPException(409, "No repo chosen yet. Send /repos, then /repo <id>.")
        return self.hub.get(repo_id)

    def _select(self, msg: IncomingMessage, arg: str) -> str:
        repo_id = arg.strip()
        if not repo_id:
            return "Usage: /repo <id> (see /repos)"
        ctx = self.hub.get(repo_id)  # RepoNotFound / RepoUnavailable are answered by `handle`
        set_setting(home_engine(self.hub.home), self._key(msg), ctx.id)
        return f"Working on {ctx.id} ({ctx.name})."

    async def _repos(self, msg: IncomingMessage) -> str:
        repos = self.hub.summaries().repos
        if not repos:
            return "No repos are registered in mifal."
        chosen = self._selected_id(msg)
        lines = []
        for r in repos:
            mark = "->" if r.id == chosen else "  "
            note = "" if r.state == "ok" else f" [{r.state}]"
            lines.append(f"{mark} {r.id} - {r.name}{note}")
        return "Repos:\n" + "\n".join(lines) + "\n\nChoose one with /repo <id>."

    # ---- buttons -------------------------------------------------------------------------------

    def _header(self, msg: IncomingMessage) -> str:
        repo_id = self._selected_id(msg)
        if repo_id is None:
            return "🏭 mifal · no repo chosen"
        ctx = self.hub.get(repo_id)
        state = ctx.runtime.status().state if ctx.runtime else "runtime disabled"
        return f"🏭 mifal · {ctx.id} · {state}"

    async def _menu(self, msg: IncomingMessage, note: str = "") -> Reply:
        repo_id = self._selected_id(msg)
        text = self._header(msg)
        if note:
            text += "\n\n" + note
        if repo_id is None:
            text += "\n\nChoose a repo to start."
        else:
            text += "\n\nWhat do you want to do?"
        row1 = [Button("📦 Repos", "r"), Button("🔀 Workflows", "w"), Button("📊 Status", "s")]
        row2 = [Button("➕ New task", "n")]
        if repo_id is not None and merge_manager.enabled(self.hub.get(repo_id).project):
            row2.append(Button("🔗 Merge", "g"))
        row2.append(Button("❓ Help", "h"))
        return Reply(text, _rows(row1, row2))

    def _exit(self, text: str, *rows: list[Button]) -> Reply:
        return Reply(text, _rows(*rows, [EXIT]))

    async def _callback(self, msg: IncomingMessage, data: str) -> Reply | str:
        try:
            return await self._screen(msg, data)
        except (RepoNotFound, RepoUnavailable) as exc:
            return self._exit(str(exc) or "That repo is not available.")
        except HTTPException as exc:
            return self._exit(str(exc.detail), [Button("📦 Repos", "r")])
        except WorkflowInactive as exc:
            return self._exit(str(exc))

    async def _screen(self, msg: IncomingMessage, data: str) -> Reply:
        kind, *args = data.split(":")
        arg = args[0] if args else ""
        if kind == "r":
            return await self._repos_screen(msg, arg)
        if kind == "w":
            return await self._status_screen(msg, "Workflows", arg, per_workflow=True)
        if kind == "s":
            return await self._status_screen(msg, "Status", arg, per_workflow=False)
        if kind == "t" and arg.isdigit():
            return await self._task_screen(msg, int(arg))
        if kind == "a" and len(args) == 2 and arg.isdigit():
            return await self._action(msg, int(arg), args[1])
        if kind == "g" and not arg:
            ctx = self._ctx(msg)
            if not merge_manager.enabled(ctx.project):
                return self._exit(merge_manager.OFF_MESSAGE)
            return self._exit("🔗 Merge\n\nCheck every finished PR for conflicts and merge it.",
                              [Button("🔗 Merge all", "a:0:g")])
        if kind == "n":
            return self._exit("➕ New task\n\nSend /new <title> to create and start a task. Extra lines become the "
                              "description.")
        if kind == "h":
            return self._exit(HELP)
        return await self._menu(msg)  # "m", or a stale/unknown button

    async def _repos_screen(self, msg: IncomingMessage, arg: str) -> Reply:
        repos = self.hub.summaries().repos
        if arg.isdigit() and int(arg) < len(repos):
            ctx = self.hub.get(repos[int(arg)].id)
            set_setting(home_engine(self.hub.home), self._key(msg), ctx.id)
            return await self._menu(msg, f"Working on {ctx.id} ({ctx.name}).")
        if not repos:
            return self._exit("📦 Repos\n\nNo repos are registered in mifal.")
        chosen = self._selected_id(msg)
        rows = []
        for i, r in enumerate(repos):
            note = "" if r.state == "ok" else f" [{r.state}]"
            rows.append([Button(_label(f"{'✅ ' if r.id == chosen else ''}{r.id} - {r.name}{note}"), f"r:{i}")])
        return self._exit("📦 Repos\n\nTap a repo to work on it.", *rows)

    async def _status_screen(self, msg: IncomingMessage, title: str, arg: str, per_workflow: bool) -> Reply:
        ctx = self._ctx(msg)
        runtime = ctx.runtime
        header = self._header(msg)
        if runtime is None:
            return self._exit(f"{header}\n\nThe runtime is disabled.")
        active = runtime.active_workflows()
        if not active:
            return self._exit(f"{header}\n\nNo workflow is active.")
        if per_workflow and not arg:  # one button per workflow
            boards = await self._boards(ctx)
            rows = [[Button(_label(f"{name} ({summary})"), f"w:{i}")] for i, name, summary, _ in boards]
            return self._exit(f"{header}\n\n🔀 Workflows\n\nTap a workflow to see its tasks.", *rows)
        boards = await self._boards(ctx, int(arg) if arg.isdigit() else None)
        lines = [header, "", f"📊 {title}" if not per_workflow else f"🔀 {boards[0][1] if boards else 'Workflow'}"]
        rows: list[list[Button]] = []
        shown = 0
        for _, name, summary, interesting in boards:
            lines += ["", f"{name}: {summary}"] if not per_workflow else ["", summary]
            for c in interesting[:MAX_LIST]:
                lines.append(_card_line(c))
                rows.append([Button(_label(f"#{c.number} {c.title}"), f"t:{c.number}")])
                shown += 1
            if len(interesting) > MAX_LIST:
                lines.append(f"... and {len(interesting) - MAX_LIST} more")
        if shown:
            lines += ["", "Tap a task for its actions."]
        if per_workflow:
            rows.append([Button("🔀 Workflows", "w")])
        return self._exit("\n".join(lines), *rows)

    async def _task_screen(self, msg: IncomingMessage, number: int) -> Reply:
        ctx = self._ctx(msg)
        runs = ctx.runtime.index.list(ticket=str(number), limit=1) if ctx.runtime else []
        text = _run_text(runs[0]) if runs else f"#{number} has no runs."
        row1 = [Button("🔁 Retry", f"a:{number}:r"), Button("♻️ From scratch", f"a:{number}:s")] if runs else []
        row2 = []
        if merge_manager.enabled(ctx.project):
            row2 = [Button("👀 Mark reviewed", f"a:{number}:v"), Button("🔗 Merge", f"a:{number}:g")]
        return self._exit(f"📋 Task #{number}\n\n{text}", row1, row2, [Button("📊 Status", "s")])

    async def _action(self, msg: IncomingMessage, number: int, act: str) -> Reply:
        if act == "r":
            text = await self._retry(msg, f"{number}")
        elif act == "s":
            text = await self._retry(msg, f"{number} scratch")
        elif act == "v":
            text = await self._reviewed(msg, str(number))
        elif act == "g":
            text = await self._merge(msg, str(number) if number else "")
        else:
            return await self._menu(msg)
        back = [Button(f"📋 Task #{number}", f"t:{number}")] if number else []
        return self._exit(text, back)

    # ---- status --------------------------------------------------------------------------------

    async def _boards(self, ctx: RepoContext, only: int | None = None) -> list[tuple[int, str, str, list[BoardCard]]]:
        """(index, name, counts summary, running/failed cards) per active workflow (only #only when given)."""
        runtime = ctx.runtime
        out = []
        for i, wf in enumerate(runtime.active_workflows() if runtime else []):
            if only is not None and only != i:
                continue
            try:
                board = await asyncio.to_thread(board_mod.build_board, ctx.project, ctx.engine, runtime, wf.id)
            except WorkflowInactive:
                continue
            counts = {c.id: 0 for c in board.columns}
            for card in board.cards:
                counts[card.column] = counts.get(card.column, 0) + 1
            titles = {c.id: c.title for c in board.columns}
            summary = ", ".join(f"{titles.get(k, k)} {n}" for k, n in counts.items() if n)
            interesting = [c for c in board.cards if c.column == "failed" or (c.run and c.run.status in
                           ("running", "queued", "waiting"))]
            out.append((i, wf.name or wf.id, summary or "no tasks", interesting))
        return out

    async def _status(self, msg: IncomingMessage, arg: str) -> str:
        ctx = self._ctx(msg)
        runtime = ctx.runtime
        if runtime is None:
            return f"{ctx.id}: the runtime is disabled."
        if arg:
            return await self._issue_status(ctx, arg)
        if not runtime.active_workflows():
            return f"{ctx.id}: no workflow is active."
        out = [f"{ctx.id} ({runtime.status().state})"]
        for _, name, summary, interesting in await self._boards(ctx):
            out.append(f"\n{name}: {summary}")
            out += [_card_line(c) for c in interesting[:MAX_LIST]]
            if len(interesting) > MAX_LIST:
                out.append(f"... and {len(interesting) - MAX_LIST} more")
        return "\n".join(out)

    async def _issue_status(self, ctx: RepoContext, arg: str) -> str:
        number = _number(arg)
        runs = ctx.runtime.index.list(ticket=str(number), limit=1) if ctx.runtime else []
        if not runs:
            return f"#{number} has no runs."
        return _run_text(runs[0])

    # ---- new / retry ---------------------------------------------------------------------------

    async def _new(self, msg: IncomingMessage, arg: str) -> str:
        from ..api.workflow_routes import create_ticket  # api imports hub: import late

        title, _, body = arg.partition("\n")
        if not title.strip():
            return "Usage: /new <title> (extra lines become the description)"
        ctx = self._ctx(msg)
        created = await create_ticket(
            ctx, CreateIssueRequest(title=title.strip()[:256], body=body.strip(), start=True)
        )
        return f"Created #{created.number} in {ctx.id} and started it.\n{created.url}".strip()

    async def _retry(self, msg: IncomingMessage, arg: str) -> str:
        parts = arg.split()
        if not parts or len(parts) > 2:
            return "Usage: /retry <n> [scratch]"
        number = _number(parts[0])
        mode = "resume"
        if len(parts) == 2:
            if parts[1].lower() not in ("scratch", "resume"):
                return "Usage: /retry <n> [scratch]"
            mode = parts[1].lower()
        ctx = self._ctx(msg)
        if ctx.runtime is None:
            return f"{ctx.id}: the runtime is disabled."
        try:
            run = await ctx.runtime.retry_issue(number, mode)
        except LookupError as exc:
            return str(exc) or f"#{number} has no run to retry."
        except ValueError as exc:  # includes WorkflowInactive
            return str(exc)
        return f"Retrying #{number} ({mode}): run {run.seq} is {run.status}."

    # ---- merge manager -------------------------------------------------------------------------

    async def _merge(self, msg: IncomingMessage, arg: str) -> str:
        from ..api.deps import ApiError  # api imports hub: import late
        from ..api.workflow_routes import run_merge_manager

        only = _number(arg) if arg.strip() else None
        ctx = self._ctx(msg)
        if not merge_manager.enabled(ctx.project):
            return merge_manager.OFF_MESSAGE
        if ctx.runtime is None:
            return f"{ctx.id}: the runtime is disabled."
        active = ctx.runtime.active_workflows()
        if not active:
            return f"{ctx.id}: no workflow is active."
        out: list[str] = []
        for wf in active:
            name = wf.name or wf.id
            try:
                result = await run_merge_manager(ctx, wf.id, only)
            except (ApiError, HTTPException, WorkflowInactive) as exc:  # one board failing keeps the others' results
                detail = exc.detail if isinstance(exc, (ApiError, HTTPException)) else str(exc)
                out += [f"{name}:", f"not run - {detail}"]
                continue
            if only is not None and not result.outcomes:
                continue  # #n is not on this board
            lines = [f"#{o.number} PR #{o.pr}: {o.outcome} - {o.detail}" for o in result.outcomes]
            out += [f"{name}:", *(lines or ["no PRs to merge"])]
        if not out:
            return f"#{only} has no finished PR to merge on an active board."
        return "\n".join(out)

    async def _reviewed(self, msg: IncomingMessage, arg: str) -> str:
        if not arg.strip():
            return "Usage: /reviewed <n>"
        number = _number(arg)
        ctx = self._ctx(msg)
        if not merge_manager.enabled(ctx.project):
            return merge_manager.OFF_MESSAGE
        with Session(ctx.engine) as session:
            issue = session.get(IssueRow, number)
        if issue is None:
            return f"#{number} is not a known task of {ctx.id}."
        if issue.workflow_id is None:
            return f"#{number} is not on a board."
        gh = ctx.runtime.ports.github if ctx.runtime is not None else None
        try:
            await asyncio.to_thread(merge_manager.mark_reviewed, ctx.engine, gh, number, issue.workflow_id, True)
        except (merge_manager.NothingToReview, merge_manager.MergeUnavailable) as exc:
            return str(exc)
        except GitHubError as exc:
            return f"GitHub could not read the PR of #{number}: {exc}"
        ctx.bus.board()
        return f"#{number} is marked as reviewed. Send /merge {number} to merge it."


def _number(raw: str) -> int:
    raw = raw.strip().lstrip("#")
    if not raw.isdigit() or int(raw) < 1:
        raise HTTPException(422, f"'{raw}' is not an issue number")
    return int(raw)


def _run_text(run: RunSummary) -> str:
    title = run.issue.title if run.issue else ""
    lines = [f"#{run.ticket} {title}".strip(), f"Run {run.seq}: {run.status}"]
    if run.current:
        lines.append("Now: " + ", ".join(run.current))
    if run.waiting_step:
        lines.append(f"Waiting at: {run.waiting_step}")
    if run.error:
        lines.append(f"Error: {run.error.message[:300]}")
    if run.pr:
        lines.append(f"PR: {run.pr.url}")
    return "\n".join(lines)
