"""Service-agnostic chat logic: authorisation, command parsing, the per-user repo selection and calls into the hub.
Never imports a concrete chat service."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable
from typing import TYPE_CHECKING, Any, Callable

from fastapi import HTTPException
from sqlmodel import Session

from ..runtime.states import is_failed_or_cancelled, is_listed_active
from .. import board as board_mod
from .. import ideas
from .. import merge_manager
from .. import skill_runner
from .. import skills as skills_mod
from ..db import IssueRow
from ..home import home_engine
from ..hub import RepoNotFound, RepoUnavailable
from ..runtime import origin
from ..runtime.engine import MoveRefused, WorkflowInactive
from ..runtime.ports import GitHubError
from ..schemas import BoardCard, CreateIssueRequest, RunRecord, RunSummary
from ..settings import get_setting, set_setting
from . import notify, skill_session
from .base import Button, IncomingMessage, Reply

if TYPE_CHECKING:
    from ..hub import Hub, RepoContext

log = logging.getLogger("mifal.chat")

EXPIRED_NOTE = "Your skill session expired after 24 hours idle."
HELP = """mifal chat: tap the buttons of /start, or use the commands:
/repos - list repos
/repo <id> - choose the repo to work on
/status - tasks of the chosen repo
/status <n> - one task's latest run
/new <title> - create and start a task (extra lines become the description)
/retry <n> - retry a failed task (resume); `/retry <n> scratch` starts over (add `confirm` to replace an open PR's work)
/merge [n] - check PRs for conflicts and merge them (all tasks, or one; when the merge manager is on)
/reviewed <n> - mark a task as reviewed so its PR can merge
/idea <text> - save an idea (or send /idea, then your text, a voice message or a photo)
/help - this text"""

MAX_LIST = 15
MAX_IDEA_TEXT = 2000
_VERIFY_TITLES = {
    "deploy_started": "🚀 Deploy started",
    "deploy_finished": "📦 Deploy finished",
    "passed": "✅ Verify passed",
    "failed": "❌ Verify failed",
    "approval": "🛑 Approve deploy?",
    "sandbox_hold": "🧪 Sandbox: waiting for you",
    "toggle_off": "🔌 Toggle turned off: prod is safe",
    "rollback_started": "↩️ Rolling prod back",
    "rollback_finished": "↩️ Rollback finished: prod is healthy",
    "revert_pr": "🔁 Revert PR opened",
    "fix_started": "🛠 Fix run started",
    "second_failure": "🆘 Verify failed again: needs you",
    "toggle_failed": "⚠️ The toggle could not be turned off",
    "no_rollback": "⚠️ Verify failed: no verified release to roll back to",
    "revert_failed": "⚠️ The revert PR could not be merged: needs you",
    "rollback_failed": "🚨 URGENT: the rollback failed, this repo is stopped",
}
#: the manual actions of a failed verify run (Telegram: ask first, then do): short code -> (runtime method, label, asks)
VERIFY_ACTIONS = {
    "rb": ("rollback_now", "↩️ Roll back now", "Roll prod back to the last verified release, run the base smoke and merge a revert PR?"),
    "to": ("toggle_off", "🔌 Toggle off", "Turn the feature toggle Off in prod?"),
    "rv": ("retry_verify", "🔁 Retry verify", "Deploy and verify the same merge again?"),
}
EXIT = Button("⬅️ Exit", "m")


def verify_reply(hub: Hub, repo_id: str, event: str, record: RunRecord) -> Reply:
    """The Telegram message for a Prod verify event: what happened, links to the run and the prod site, and (Ask mode)
    an Approve deploy button."""
    from ..home import load_global_settings

    info = record.verify
    title = record.issue.title if record.issue else ""
    lines = [f"{_VERIFY_TITLES.get(event, 'Prod verify')}", f"#{record.ticket} {title}".strip()]
    if info is not None:
        lines.append(f"Commit {info.sha[:7]}" + (f" · release {info.release}" if info.release else ""))
    if event == "deploy_finished" and record.steps:
        step = next((s for s in reversed(record.steps) if s.node_id == "deploy"), None)
        if step is not None and step.summary:
            lines.append(step.summary)
    if event == "failed" and record.error is not None:
        lines.append(record.error.message[:300])
    if info is not None and event in ("toggle_off", "rollback_started", "rollback_finished"):
        if info.toggle and event == "toggle_off":
            lines.append(f"Toggle {info.toggle} is Off.")
        if info.rolled_back_to:
            lines.append(f"Release {info.rolled_back_to}")
    if info is not None and event == "revert_pr" and info.revert_pr:
        lines.append(f"Revert PR #{info.revert_pr}: merged without review once the checks pass.")
    if info is not None and event == "fix_started" and info.fix_seq:
        lines.append(f"Fix run {info.fix_seq} started: the one automatic attempt.")
    if event in ("second_failure", "rollback_failed", "revert_failed", "no_rollback"):
        lines.append("Nothing more happens automatically." if event != "no_rollback" else "Prod was left as it is.")
    sb = info.sandbox if info is not None else None
    if sb is not None and event in ("approval", "sandbox_hold"):
        if sb.hold:
            lines.append(f"Sandbox {sb.name}: " + ("smoke failed" if sb.hold == "smoke_failed" else "could not start"))
            lines.append(sb.reason[:300])
            lines.append("Nothing is deployed to prod until you decide (open the run).")
        elif sb.passed_sha:
            lines.append(f"Sandbox {sb.name}: the smoke tests passed.")
    if event == "approval":
        lines.append("Ask mode: it goes live with the next deploy of everything merged. Nothing is deployed until you press the button.")
    if info is not None and info.url:
        lines.append(f"Prod: {info.url}")
    settings = load_global_settings(hub.home)
    host = "localhost" if settings.host in ("0.0.0.0", "127.0.0.1", "::") else settings.host
    lines.append(f"Run: http://{host}:{settings.port}/r/{repo_id}/runs/{record.ticket}/{record.seq}")
    data = f"dl:{repo_id}"
    buttons = ()
    if event == "approval" and len(data.encode()) <= 64:
        buttons = _rows([Button("🚀 Open the deploy list", data)])
    if event in ("failed", "second_failure", "no_rollback", "revert_failed"):
        acts = [Button(label, f"k:{code}:{repo_id}:{record.ticket}:{record.seq}")
                for code, (_, label, _) in VERIFY_ACTIONS.items() if code != "to" or (info is not None and info.toggle)]
        buttons = _rows(*[[b] for b in acts if len(b.data.encode()) <= 64])
    return Reply("\n".join(lines), buttons)


def approval_list_reply(repo_id: str, view: Any, fallback: Reply) -> Reply:
    """The one message of a repo that waits for a deploy: the list of merged tickets and one button (it is edited when
    the list changes)."""
    numbers = ", ".join(f"#{t.number}" for t in view.tickets)
    lines = ["🛑 Deploy all merged?", f"{len(view.tickets)} merged ticket{'s' if len(view.tickets) != 1 else ''} wait: {numbers}",
             f"Live now: {view.live.release or 'unknown'} · highest risk: {view.risk}",
             "Nothing is deployed until you press the button."]
    return Reply("\n".join(lines), fallback.buttons)


def _rows(*rows: list[Button]) -> tuple[tuple[Button, ...], ...]:
    return tuple(tuple(r) for r in rows if r)


def _label(text: str, limit: int = 40) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _int(raw: str) -> int | None:
    """An ASCII-digit number (str.isdigit also accepts digits like '²' that int() rejects)."""
    return int(raw) if raw.isascii() and raw.isdigit() and len(raw) <= 9 else None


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
        #: shows a typing indicator: (service, chat_id); set by the manager, None in tests without a service
        self.typing: Callable[[str, str], Awaitable[None]] | None = None
        #: fetches a file the person sent: (service, file_id, max_bytes) -> (bytes, mime); set by the manager
        self.download: Callable[[str, str, int], Awaitable[tuple[bytes, str]]] | None = None

    # ---- entry point ---------------------------------------------------------------------------

    async def handle(self, msg: IncomingMessage) -> str | Reply | None:
        if msg.user_id not in self._allowed(msg.service):
            log.warning("chat: rejected %s user %s", msg.service, msg.user_id)
            return f"Not authorized (your {msg.service.capitalize()} ID: {msg.user_id})"
        if msg.callback is not None:
            return await self._callback(msg, msg.callback)
        cmd, arg = _cmd(msg.text)
        try:
            if msg.media is not None:
                return await self._idea_media(msg)
            idea_armed = self._take_pending_idea(msg)
            if idea_armed and not cmd and arg:  # the next plain message after "Idea" is the idea
                return await self._idea(msg, arg)
            pending = self._take_pending_new(msg)
            if pending and not cmd and arg:  # the next plain message after "New task" is the title
                return await self._new(msg, arg)
            answering = notify.get_pending(self.hub, msg)
            if answering is not None:
                if cmd:  # any command ends "Answer"
                    notify.clear_pending(self.hub, msg)
                elif arg:  # the next plain message after "Answer" is the answer, after a confirmation
                    return await notify.take_text(self, msg, answering, arg)
            expired = ""
            if cmd in ("start", "menu"):
                if skill_session.get(self.hub.home, msg.service, msg.user_id) is None and skill_session.take_expired(
                    self.hub.home, msg.service, msg.user_id
                ):
                    return await self._menu(msg, EXPIRED_NOTE)
            if not cmd and arg:  # free text only means something inside a skill session (otherwise: the menu)
                session = skill_session.get(self.hub.home, msg.service, msg.user_id)
                if session is not None:
                    return await self._skill_turn(msg, session, arg)
                if skill_session.take_expired(self.hub.home, msg.service, msg.user_id):
                    expired = EXPIRED_NOTE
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
            if cmd == "idea":
                return await self._idea(msg, arg)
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
        if cmd == "help":
            return self._exit(HELP)
        note = "I didn't understand that. Pick a button, or send /help for the commands."
        return await self._menu(msg, f"{expired}\n\n{note}" if expired else note)

    def _pending_key(self, msg: IncomingMessage) -> str:
        return f"chat_new:{msg.service}:{msg.user_id}"

    def _take_pending_new(self, msg: IncomingMessage) -> bool:
        """Whether "New task" was tapped before this message; clears the flag either way."""
        engine = home_engine(self.hub.home)
        if not get_setting(engine, self._pending_key(msg)):
            return False
        set_setting(engine, self._pending_key(msg), False)
        return True

    # ---- ideas (docs/ideas.md, "Capture channels") ----------------------------------------------

    def _idea_key(self, msg: IncomingMessage) -> str:
        return f"chat_idea:{msg.service}:{msg.user_id}"

    def _take_pending_idea(self, msg: IncomingMessage) -> bool:
        engine = home_engine(self.hub.home)
        if not get_setting(engine, self._idea_key(msg)):
            return False
        set_setting(engine, self._idea_key(msg), False)
        return True

    def _arm_idea(self, msg: IncomingMessage) -> None:
        set_setting(home_engine(self.hub.home), self._idea_key(msg), True)

    async def _idea(self, msg: IncomingMessage, text: str) -> str:
        text = text.strip()
        if not text:
            self._ctx(msg)  # no repo chosen: say so now, not after they typed
            self._arm_idea(msg)
            return "💡 Send the idea as your next message: text, a voice message or a photo."
        return self._capture(msg, text, "message")[1]

    def _capture(self, msg: IncomingMessage, text: str, detail: str):
        ctx = self._ctx(msg)
        text = text[:MAX_IDEA_TEXT]
        with Session(ctx.engine) as s:
            row, _ = ideas.capture(s, text, "telegram", detail)
            return ctx, f"💡 Saved idea #{row.id}: {row.title}", row

    async def _idea_media(self, msg: IncomingMessage) -> str:
        """A voice message or photo is always an idea: the person sent something that is not a command."""
        self._take_pending_idea(msg)
        if self._selected_id(msg) is None:
            return "Choose a repo first: /repos"
        voice = msg.media == "voice"
        text = msg.text.strip() or (f"Voice note ({msg.duration} s)" if voice and msg.duration else "Voice note" if voice else "Photo")
        ctx, reply, row = self._capture(msg, text, "voice note" if voice else "photo")
        number = row.id
        limit = ideas.MAX_FILE_BYTES
        if msg.file_size is not None and msg.file_size > limit:
            return f"{reply}\nThe file could not be attached: it is {ideas.mb(msg.file_size)}, the limit is {ideas.mb(limit)}."
        try:
            if self.download is None or msg.file_id is None:
                raise NotImplementedError
            data, mime = await self.download(msg.service, msg.file_id, limit)
            if voice:
                name, mime = f"voice-{number}.ogg", "audio/ogg"
            else:
                name, mime = "photo.jpg", mime if mime in ideas.IMAGE_MIMES else "image/jpeg"
            with Session(ctx.engine) as s:
                fresh = s.get(type(row), number)
                assert fresh is not None
                ideas.save_file(ctx.project, s, fresh, name, mime, data)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the idea is kept; say the file is not
            log.info("chat: idea file not attached: %s", type(exc).__name__)
            return f"💡 Saved idea #{number}, but the file could not be attached."
        return f"{reply}\nThe {'audio' if voice else 'photo'} is attached."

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
        session = skill_session.get(self.hub.home, msg.service, msg.user_id) if self._skills_on() else None
        if session is not None:
            text += f"\n\n🧩 A skill session is open ({self._skill_label(session)}): send a message to continue it."
        if repo_id is None:
            text += "\n\nChoose a repo to start."
        else:
            text += "\n\nWhat do you want to do?"
        row1 = [Button("📦 Repos", "r"), Button("🔀 Workflows", "w"), Button("📊 Status", "s")]
        row2 = [Button("➕ New task", "n")]
        if repo_id is not None:
            row2.append(Button("💡 Idea", "id"))
        if repo_id is not None and self._skills_on():  # toggle mifal-140-telegram-skills
            row2.append(Button("🧩 Skills", "z"))
        if repo_id is not None and merge_manager.enabled(self.hub.get(repo_id).project):
            row2.append(Button("🔗 Merge", "g"))
        row2.append(Button("❓ Help", "h"))
        row3 = [Button("⏹ End session", "ze")] if session is not None else []
        return Reply(text, _rows(row1, row2, row3))

    def _exit(self, text: str, *rows: list[Button]) -> Reply:
        return Reply(text, _rows(*rows, [EXIT]))

    async def _callback(self, msg: IncomingMessage, data: str) -> Reply | str:
        try:
            if data != "n":
                self._take_pending_new(msg)
            if data != "id":
                self._take_pending_idea(msg)
            if not data.startswith("iy:"):  # a button other than "Send" ends "Answer"
                notify.clear_pending(self.hub, msg)
            return await self._screen(msg, data)
        except (RepoNotFound, RepoUnavailable) as exc:
            return self._exit(str(exc) or "That repo is not available.")
        except HTTPException as exc:
            if exc.status_code == 409:  # no repo chosen
                return self._exit("Choose a repo first.", [Button("📦 Repos", "r")])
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
        number = _int(arg)
        if kind == "t" and number is not None:
            back = _int(args[1]) if len(args) > 1 else None
            return await self._task_screen(msg, number, back)
        if kind == "c" and len(args) == 2 and number is not None:
            return await self._confirm(msg, number, args[1])
        if kind == "a" and len(args) == 2 and number is not None:
            return await self._action(msg, number, args[1])
        if kind == "d" and len(args) == 3:
            return await self._approve_deploy(args[0], args[1], args[2])
        if kind in ("dl", "dm") and args:
            return await self._deploy_list(args[0], args[1] if kind == "dm" and len(args) > 1 else None)
        if kind in ("k", "y") and len(args) == 4:
            return await self._verify_action(kind, *args)
        if kind == "g" and not arg:
            ctx = self._ctx(msg)
            if not merge_manager.enabled(ctx.project):
                return self._exit(merge_manager.OFF_MESSAGE)
            return self._exit("🔗 Merge\n\nCheck every finished PR for conflicts and merge it.",
                              [Button("🔗 Merge all", "c:0:g")])
        if kind == "n":
            set_setting(home_engine(self.hub.home), self._pending_key(msg), True)
            return self._exit("➕ New task\n\nSend the title as your next message. Extra lines become the "
                              "description. Tap Exit to cancel.")
        if kind == "id":
            self._ctx(msg)
            self._arm_idea(msg)
            return self._exit("💡 Idea\n\nSend the idea as your next message: text, a voice message or a photo. "
                              "Tap Exit to cancel.")
        if kind == "h":
            return self._exit(HELP)
        if kind in ("i", "iy", "in"):
            return await notify.handle_callback(self, msg, kind, args)
        if kind == "mu":
            return await notify.handle_manager_undo(self, args)
        if kind in ("z", "zq", "ze", "zt", "zy", "zn"):
            return await self._skill_screen(msg, kind, args)
        return await self._menu(msg)  # "m", or a stale/unknown button

    # ---- skill sessions (docs/skills.md, "Telegram") -------------------------------------------

    def _skills_on(self) -> bool:
        return skill_session.enabled(self.hub.home)

    def _session_reply(self, text: str, questions: list | None = None) -> Reply:
        """A session message: free text, the skill's questions as buttons, then Create ticket and End."""
        rows: list[list[Button]] = []
        questions = questions or []
        lines = [text]
        for qi, q in enumerate(questions):
            prefix = f"{qi + 1}. " if len(questions) > 1 else ""
            if len(questions) > 1:
                lines.append(f"{prefix}{q.question}")
            elif q.options:
                lines.append(q.question)
            rows += [[Button(_label(f"{prefix}{o.label}"), f"zq:{qi}:{oi}")] for oi, o in enumerate(q.options)]
        rows.append([Button("🎫 Create ticket", "zt"), Button("⏹ End", "ze")])
        return Reply("\n\n".join(lines), _rows(*rows), plain=True)

    async def _typing_once(self, msg: IncomingMessage) -> None:
        if self.typing is not None:
            try:
                await self.typing(msg.service, msg.chat_id)
            except Exception:  # noqa: BLE001 - cosmetic
                log.info("chat: typing indicator failed")

    async def _typing_loop(self, msg: IncomingMessage) -> None:
        while True:
            await asyncio.sleep(4)  # Telegram clears the indicator after ~5 seconds
            await self._typing_once(msg)

    async def _skill_turn(self, msg: IncomingMessage, session: skill_session.SkillSession, text: str) -> Reply | str:
        lock = skill_session.lock_for(msg.service, msg.user_id)
        if lock.locked():
            return "Still working on your last message."
        async with lock:
            await self._typing_once(msg)
            typer = asyncio.create_task(self._typing_loop(msg))
            try:
                result = await skill_session.run_turn(self.hub, session, text)
            except skill_runner.SkillRefused as exc:
                return await self._end_session(msg, f"The skill {session.skill_id} was turned off, so the session ended ({exc}).")
            except (RepoNotFound, RepoUnavailable) as exc:
                return await self._end_session(msg, f"The session ended: {str(exc) or 'that repo is not available.'}")
            except skill_session.SkillTurnError as exc:
                return self._session_reply(f"The skill could not answer: {exc}", session.questions)
            finally:
                typer.cancel()
        return self._session_reply(result.reply, result.questions)

    async def _end_session(self, msg: IncomingMessage, note: str) -> Reply:
        skill_session.end(self.hub.home, msg.service, msg.user_id)
        return await self._menu(msg, note)

    async def _skill_screen(self, msg: IncomingMessage, kind: str, args: list[str]) -> Reply:
        home = self.hub.home
        if kind == "z":
            if not self._skills_on():
                return await self._menu(msg)
            if not args:
                return self._skills_list(msg)
            if len(args) == 1:
                return await self._skill_pick(msg, args[0])
            return await self._skill_start(msg, args[0], args[1])
        session = skill_session.get(home, msg.service, msg.user_id)
        if kind == "ze":
            skill_session.end(home, msg.service, msg.user_id)
            return await self._menu(msg, "The skill session ended." if session is not None else "")
        if session is None:
            return await self._menu(msg, "That skill session is over. Start a new one from Skills.")
        if kind == "zq":
            qi, oi = (_int(a) for a in (args + ["", ""])[:2])
            if qi is None or oi is None or qi >= len(session.questions) or oi >= len(session.questions[qi].options):
                return self._session_reply("That question is no longer open. Send your answer as a message.")
            q = session.questions[qi]
            reply = await self._skill_turn(msg, session, f"{q.question} → {q.options[oi].label}")
            return reply if isinstance(reply, Reply) else self._session_reply(reply, session.questions)
        if kind == "zt":
            return await self._ticket_draft(msg, session)
        if kind == "zn":
            session.draft = None
            skill_session.save(home, session)
            return self._session_reply("Cancelled: no ticket was created.")
        return await self._ticket_create(msg, session)  # zy

    def _skill_label(self, session: skill_session.SkillSession) -> str:
        """The skill's label (its id when the skill is not active any more)."""
        active = next((a for a in self._active_skills(session.repo) if a.skill.id == session.skill_id), None)
        return active.skill.label if active is not None else session.skill_id

    def _active_skills(self, repo_id: str) -> list:
        try:
            return [a for a in skills_mod.active_for(self.hub.home, repo_id, skill_session.CHAT_TYPE)
                    if a.skill.id not in skills_mod.MODE_SKILL_IDS]
        except skills_mod.SkillError:
            return []

    def _skills_list(self, msg: IncomingMessage) -> Reply:
        ctx = self._ctx(msg)
        active = self._active_skills(ctx.id)
        if not active:
            return self._exit(f"🧩 Skills\n\nNo skill is active for {ctx.id} in Telegram. Turn one on in the web app, "
                              "Skills, Where active.")
        lines = [f"🧩 Skills for {ctx.id}", "", "Tap a skill to start a session with it."]
        rows = []
        for i, a in enumerate(active):
            lines += ["", a.skill.label + (f": {a.skill.purpose}" if a.skill.purpose else "")]
            rows.append([Button(_label(f"🧩 {a.skill.label}"), f"z:{i}")])
        return self._exit("\n".join(lines), *rows)

    def _skill_at(self, msg: IncomingMessage, raw: str):
        """(ctx, the active skill) for a button index (`*` is a stale index kept for the task screen), or None."""
        ctx = self._ctx(msg)
        index = _int(raw)
        active = self._active_skills(ctx.id)
        if index is None or index >= len(active):
            return ctx, None
        return ctx, active[index].skill

    async def _skill_pick(self, msg: IncomingMessage, raw: str) -> Reply:
        """What to work on: the repo, or one of the running or failed tasks."""
        ctx, skill = self._skill_at(msg, raw)
        if skill is None:
            return self._skills_list(msg)
        rows = [[Button("📦 The repo", f"z:{raw}:0")]]
        for _, _, _, interesting in await self._boards(ctx):
            for c in interesting[:MAX_LIST]:
                state = c.run.status if c.run else c.column
                rows.append([Button(_label(f"#{c.number} {c.title} · {state}"), f"z:{raw}:{c.number}")])
        text = f"🧩 {skill.label}" + (f"\n\n{skill.purpose}" if skill.purpose else "")
        return self._exit(f"{text}\n\nWhat do you want to work on?", *rows)

    async def _skill_start(self, msg: IncomingMessage, raw: str, target: str) -> Reply:
        number = _int(target)
        if raw == "*":  # the task screen's button: pick the skill for that task
            if number is None:
                return self._skills_list(msg)
            ctx = self._ctx(msg)
            active = self._active_skills(ctx.id)
            if not active:
                return self._skills_list(msg)
            rows = [[Button(_label(f"🧩 {a.skill.label}"), f"z:{i}:{number}")] for i, a in enumerate(active)]
            return self._exit(f"🧩 Skills on #{number}\n\nTap a skill to work on this task.", *rows,
                              [Button(f"📋 Task #{number}", f"t:{number}")])
        ctx, skill = self._skill_at(msg, raw)
        if skill is None or number is None:
            return self._skills_list(msg)
        issue = run_seq = None
        what = f"the repo {ctx.id}"
        if number:
            with Session(ctx.engine) as s:
                row = s.get(IssueRow, number)
            if row is None:
                return self._exit(f"#{number} is not a known task of {ctx.id}.", [Button("🧩 Skills", "z")])
            issue, what = number, f"task #{number} {row.title[:60]}".strip()
            runs = ctx.runtime.index.list(ticket=str(number), limit=1) if ctx.runtime else []
            run_seq = runs[0].seq if runs else None
        old = skill_session.get(self.hub.home, msg.service, msg.user_id)
        skill_session.start(self.hub.home, skill_session.SkillSession(
            service=msg.service, user_id=msg.user_id, skill_id=skill.id, skill_version=skill.current_version,
            repo=ctx.id, issue=issue, run_seq=run_seq))
        replaced = f"Replaced your open session ({self._skill_label(old)}).\n\n" if old is not None else ""
        text = (replaced + f"🧩 {skill.label}\n\n" + (f"{skill.purpose}\n\n" if skill.purpose else "")
                + f"Working on {what} (read-only).\nSend your first message. Tap End to stop; the session also "
                "ends after 24 hours idle.")
        return Reply(text, _rows([Button("⏹ End", "ze")]))

    async def _ticket_draft(self, msg: IncomingMessage, session: skill_session.SkillSession) -> Reply:
        await self._typing_once(msg)
        lock = skill_session.lock_for(msg.service, msg.user_id)
        if lock.locked():
            return self._session_reply("Still working on your last message.")
        async with lock:
            typer = asyncio.create_task(self._typing_loop(msg))
            try:
                draft = await skill_session.draft_ticket(self.hub, session)
            except skill_runner.SkillRefused as exc:
                return await self._end_session(msg, f"The skill {session.skill_id} was turned off, so the session ended ({exc}).")
            except skill_session.SkillTurnError as exc:
                return self._session_reply(str(exc), session.questions)
            finally:
                typer.cancel()
        body = draft["body"] if len(draft["body"]) <= 2500 else draft["body"][:2500] + "…"
        text = f"🎫 Create this ticket in {session.repo}?\n\n{draft['title']}\n\n{body}"
        return Reply(text, _rows([Button("✅ Create", "zy"), Button("Cancel", "zn")]), plain=True)

    async def _ticket_create(self, msg: IncomingMessage, session: skill_session.SkillSession) -> Reply:
        from ..api.workflow_routes import create_ticket  # api imports hub: import late

        draft = session.draft
        if not draft:
            return self._session_reply("There is no draft to create. Tap Create ticket to write one.")
        ctx = self.hub.get(session.repo)
        try:
            created = await create_ticket(ctx, CreateIssueRequest(title=draft["title"], body=draft["body"], start=False))
        except GitHubError as exc:  # the draft stays: Create ticket again retries
            return self._session_reply(f"Could not create the ticket: GitHub: {exc}. Your draft is kept. "
                                       "Tap Create ticket to retry.")
        except HTTPException as exc:  # runtime off, no GitHub: same, the buttons stay
            return self._session_reply(f"Could not create the ticket: {exc.detail}. Your draft is kept. "
                                       "Tap Create ticket to retry.")
        session.draft = None
        skill_session.save(self.hub.home, session)
        return self._session_reply(f"Created #{created.number} in {ctx.id} (in the backlog, not started).\n{created.url}".strip())

    async def _verify_action(self, kind: str, code: str, repo_id: str, ticket: str, seq: str) -> Reply:
        """Roll back now / Toggle off / Retry verify of a failed verify run: `k` asks, `y` (the confirmed button) does."""
        from ..runtime.engine import RecoveryRefused

        action = VERIFY_ACTIONS.get(code)
        number, run = _int(ticket), _int(seq)
        ctx = self.hub.get(repo_id)
        if action is None or number is None or run is None or ctx.runtime is None:
            return self._exit("That action is not available from here.")
        method, label, question = action
        if kind == "k":
            return self._exit(f"{label}\n\n#{number}: {question}",
                              [Button(f"Yes: {label}", f"y:{code}:{repo_id}:{ticket}:{seq}")])
        try:
            await getattr(ctx.runtime, method)(number, run)
        except RecoveryRefused as exc:
            return self._exit(f"{label}\n\nNot done: {exc}.")
        except LookupError as exc:
            return self._exit(f"{label}\n\nNot done: {exc}.")
        return self._exit(f"{label}\n\n#{number}: started. You get a message when it is done.")

    async def _approve_deploy(self, repo_id: str, ticket: str, seq: str) -> Reply:
        """An old Approve deploy button (one per ticket): it never deploys any more, the new list is one tap away."""
        return self._exit(
            "🚀 Deploys are not approved per ticket any more\n\nOpen the new list: one button ships everything merged, "
            "always the newest version.")

    async def _deploy_list(self, repo_id: str, expect: str | None) -> Reply:
        """The one deploy button of a repo (`dl`: show the list, `dm`: deploy what the list showed). A list that changed
        since it was shown is shown again and asked again; an unknown live version is never deployed from here."""
        from ..runtime.deploy_group import GroupError

        ctx = self.hub.get(repo_id)
        if ctx.runtime is None:
            return self._exit("Deploys are not available from here.")
        group = ctx.runtime.deploy_group  # type: ignore[attr-defined]
        group.settle_if_owner()
        view = await asyncio.to_thread(group.view)
        if not view.tickets:
            text = "🚀 Deploy all merged\n\nNothing waits for a deploy." if view.state != "running" else \
                "🚀 Deploy all merged\n\nA deploy is running."
            return self._exit(text)
        numbers = ", ".join(f"#{t.number}" for t in view.tickets)
        lines = [
            "🚀 Deploy all merged", f"{len(view.tickets)} merged tickets go live: {numbers}",
            f"Live now: {view.live.release or 'unknown'}" + (f" ({view.live.sha[:7]})" if view.live.sha else ""),
            f"New: {view.target.sha[:7] if view.target else '?'} · highest risk: {view.risk}",
        ]
        if view.needs_yes:
            lines.append('mifal cannot tell what is live. Open the Deploy page and type "yes" there.')
            return self._exit("\n".join(lines))
        if expect is not None and expect == view.expect:
            try:
                started = await ctx.runtime.deploy_merged(view.expect, "")  # type: ignore[attr-defined]
            except GroupError as exc:
                return self._exit(f"🚀 Deploy all merged\n\nNot started: {exc}")
            return self._exit(f"🚀 Deploy started\n\n{numbers} go live together." if started else "🚀 Deploy requested.")
        if expect is not None:
            lines.insert(1, "The list changed since the message was sent. Check it and press again.")
        data = f"dm:{repo_id}:{view.expect}"
        return self._exit("\n".join(lines), [Button("🚀 Deploy all merged", data)] if len(data.encode()) <= 64 else [])

    async def _repos_screen(self, msg: IncomingMessage, arg: str) -> Reply:
        repos = self.hub.summaries().repos
        index = _int(arg)
        if index is not None and index < len(repos):
            ctx = self.hub.get(repos[index].id)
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
        only = _int(arg)
        boards = await self._boards(ctx, only)
        if per_workflow and (only is None or not boards):  # one button per workflow
            note = "" if only is None else "That workflow is no longer active.\n\n"
            if only is not None:
                boards = await self._boards(ctx)
            rows = [[Button(_label(f"{name} ({summary})"), f"w:{i}")] for i, name, summary, _ in boards]
            return self._exit(f"{header}\n\n🔀 Workflows\n\n{note}Tap a workflow to see its tasks.", *rows)
        lines = [header, "", f"📊 {title}" if not per_workflow else f"🔀 {boards[0][1]}"]
        rows: list[list[Button]] = []
        shown = 0
        for _, name, summary, interesting in boards:
            lines += ["", f"{name}: {summary}"] if not per_workflow else ["", summary]
            for c in interesting[:MAX_LIST]:
                state = c.run.status if c.run else c.column
                back = f":{boards[0][0]}" if per_workflow else ""
                rows.append([Button(_label(f"#{c.number} {c.title} · {state}"), f"t:{c.number}{back}")])
                shown += 1
            if len(interesting) > MAX_LIST:
                lines.append(f"... and {len(interesting) - MAX_LIST} more")
        if shown:
            lines += ["", "Tap a task for its actions."]
        if per_workflow:
            rows.append([Button("🔀 Workflows", "w")])
        return self._exit("\n".join(lines), *rows)

    async def _task_screen(self, msg: IncomingMessage, number: int, back: int | None = None) -> Reply:
        ctx = self._ctx(msg)
        runs = ctx.runtime.index.list(ticket=str(number), limit=1) if ctx.runtime else []
        title = runs[0].issue.title if runs and runs[0].issue else ""
        text = _run_text(runs[0], with_title=False) if runs else "No runs yet."
        head = f"📋 Task #{number} {title}".strip()
        row1 = []
        if runs and is_failed_or_cancelled(runs[0].status):
            row1 = [Button("🔁 Retry", f"a:{number}:r"), Button("♻️ From scratch", f"c:{number}:s")]
        row2 = []
        if merge_manager.enabled(ctx.project):
            row2 = [Button("👀 Mark reviewed", f"a:{number}:v"), Button("🔗 Merge", f"c:{number}:g")]
        nav = [Button("🔀 Workflow", f"w:{back}")] if back is not None else [Button("📊 Status", "s")]
        row3 = [Button("🧩 Skills", f"z:*:{number}")] if self._skills_on() else []
        return self._exit(f"{head}\n\n{text}", row1, row2, row3, nav)

    async def _confirm(self, msg: IncomingMessage, number: int, act: str) -> Reply:
        if act == "s":
            text = f"♻️ Restart #{number}?\n\nThis starts over and discards the run's progress."
            yes, cancel = Button("Yes, restart", f"a:{number}:s"), Button("Cancel", f"t:{number}")
        elif act == "g":
            what = f"#{number}" if number else "every finished PR"
            text = f"🔗 Merge {what}?\n\nThe PR is merged and cannot be undone from here."
            yes = Button("Yes, merge", f"a:{number}:g")
            cancel = Button("Cancel", f"t:{number}" if number else "g")
        else:
            return await self._menu(msg)
        return self._exit(text, [yes, cancel])

    async def _action(self, msg: IncomingMessage, number: int, act: str) -> Reply:
        extra: list[Button] = []
        if act == "r":
            title, text = f"🔁 Retry #{number}", await self._retry(msg, f"{number}")
        elif act == "s":
            title, text = f"♻️ Restart #{number}", await self._retry(msg, f"{number} scratch")
            if text.startswith("This replaces the work"):
                extra = [Button("♻️ Yes, replace it", f"a:{number}:S")]
        elif act == "S":
            title, text = f"♻️ Restart #{number}", await self._retry(msg, f"{number} scratch confirm")
        elif act == "v":
            title, text = f"👀 Review #{number}", await self._reviewed(msg, str(number), hint=False)
            if "marked as reviewed" in text:
                extra = [Button(f"🔗 Merge #{number}", f"c:{number}:g")]
        elif act == "g":
            title = f"🔗 Merge #{number}" if number else "🔗 Merge all"
            text = await self._merge(msg, str(number) if number else "")
        else:
            return await self._menu(msg)
        back = [Button(f"📋 Task #{number}", f"t:{number}")] if number else []
        return self._exit(f"{title}\n\n{text}", extra, back)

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
            interesting = [c for c in board.cards if c.column == "failed" or (c.run and is_listed_active(c.run.status))]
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
        usage = "Usage: /retry <n> [scratch [confirm]]"
        if not parts or len(parts) > 3:
            return usage
        number = _number(parts[0])
        mode = "resume"
        confirm = False
        if len(parts) >= 2:
            if parts[1].lower() not in ("scratch", "resume"):
                return usage
            mode = parts[1].lower()
        if len(parts) == 3:
            if parts[2].lower() != "confirm" or mode != "scratch":
                return usage
            confirm = True
        return await self._retry_in(self._ctx(msg), number, mode, confirm)

    @staticmethod
    async def _retry_in(ctx: RepoContext, number: int, mode: str, confirm: bool = False) -> str:
        if ctx.runtime is None:
            return f"{ctx.id}: the runtime is disabled."
        try:
            with origin.acting("owner", "owner"):
                run = await ctx.runtime.retry_issue(number, mode, confirm_replace=confirm)  # type: ignore[arg-type]
        except MoveRefused as exc:
            if exc.code == "replaces_pr":
                return f"{exc}. Send /retry {number} scratch confirm to replace it."
            return str(exc)
        except LookupError as exc:
            return str(exc) or f"#{number} has no run to retry."
        except ValueError as exc:  # includes WorkflowInactive
            return str(exc)
        return f"Retrying #{number} ({mode}): run {run.seq} is {run.status}."

    # ---- merge manager -------------------------------------------------------------------------

    async def _merge(self, msg: IncomingMessage, arg: str) -> str:
        only = _number(arg) if arg.strip() else None
        return await self._merge_in(self._ctx(msg), only)

    @staticmethod
    async def _merge_in(ctx: RepoContext, only: int | None, workflow: str | None = None) -> str:
        """The merge manager on every active board (or just `workflow`), reported in words."""
        from ..api.deps import ApiError  # api imports hub: import late
        from ..api.workflow_routes import run_merge_manager

        if not merge_manager.enabled(ctx.project):
            return merge_manager.OFF_MESSAGE
        if ctx.runtime is None:
            return f"{ctx.id}: the runtime is disabled."
        active = [wf for wf in ctx.runtime.active_workflows() if workflow is None or wf.id == workflow]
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
            return (f"#{only} has no finished PR to merge on an active board." if only is not None
                    else "No PRs to merge.")
        return "\n".join(out)

    async def _reviewed(self, msg: IncomingMessage, arg: str, hint: bool = True) -> str:
        if not arg.strip():
            return "Usage: /reviewed <n>"
        number = _number(arg)
        return await self._reviewed_in(self._ctx(msg), number, hint)

    @staticmethod
    async def _reviewed_in(ctx: RepoContext, number: int, hint: bool = False) -> str:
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
        return f"#{number} is marked as reviewed." + (f" Send /merge {number} to merge it." if hint else "")


def _number(raw: str) -> int:
    raw = raw.strip().lstrip("#")
    if not raw.isdigit() or int(raw) < 1:
        raise HTTPException(422, f"'{raw}' is not an issue number")
    return int(raw)


def _run_text(run: RunSummary, with_title: bool = True) -> str:
    title = run.issue.title if run.issue else ""
    lines = [f"#{run.ticket} {title}".strip()] if with_title else []
    lines.append(f"Run {run.seq}: {run.status}")
    if run.current:
        lines.append("Now: " + ", ".join(run.current))
    if run.waiting_step:
        lines.append(f"Waiting at: {run.waiting_step}")
    if run.error:
        lines.append(f"Error: {run.error.message[:300]}")
    if run.pr:
        lines.append(f"PR: {run.pr.url}")
    return "\n".join(lines)
