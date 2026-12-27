"""Starts and stops the enabled chat services from the global settings; the env file supplies secrets."""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from ..envvars import parse_dotenv
from ..home import load_global_settings
from ..settings import get_setting, set_setting
from ..schemas import AttentionList, ChatServiceStatus, ChatStatus, RunRecord
from . import telegram as telegram_mod
from .base import ChatService, register_service, registered_services
from .base import Reply
from .core import ChatController, approval_list_reply, verify_reply
from .notify import SWITCHES, Notifier

if TYPE_CHECKING:
    from ..hub import Hub

log = logging.getLogger("mifal.chat")

APPROVAL_SETTING = "deploy_approval_messages"  # in the repo's settings: {"<service>:<chat_id>": message id}
TELEGRAM_TOKEN_ENV = "MIFAL_TELEGRAM_BOT_TOKEN"
TELEGRAM_ALLOWED_ENV = "MIFAL_TELEGRAM_ALLOWED_IDS"
CHECK_TIMEOUT_S = 15.0


def parse_allowed_ids(raw: str | None) -> frozenset[str]:
    """'12, 34;56' -> {'12','34','56'}; anything that is not an integer is dropped."""
    out: set[str] = set()
    for part in (raw or "").replace(";", ",").replace(" ", ",").split(","):
        part = part.strip()
        if part.lstrip("-").isdigit():
            out.add(str(int(part)))
    return frozenset(out)


def load_chat_env(home_root: Path) -> dict[str, str]:
    """`<home>/.env` overlaid by the process env (the process wins). Re-read on every call."""
    try:
        merged = parse_dotenv((home_root / ".env").read_text(encoding="utf-8", errors="replace"))
    except OSError:
        merged = {}
    for name in (TELEGRAM_TOKEN_ENV, TELEGRAM_ALLOWED_ENV):
        if name in os.environ:
            merged[name] = os.environ[name]
    return merged


def _telegram_factory(env: dict[str, str]) -> ChatService | None:
    token = env.get(TELEGRAM_TOKEN_ENV, "").strip()
    return telegram_mod.TelegramService(token) if token else None


register_service("telegram", _telegram_factory)

_ALLOWED_ENV = {"telegram": TELEGRAM_ALLOWED_ENV}
_TOKEN_ENV = {"telegram": TELEGRAM_TOKEN_ENV}


class ChatManager:
    def __init__(self, hub: Hub) -> None:
        self.hub = hub
        self.controller = ChatController(hub, self._allowed)
        self.controller.typing = self._typing
        self.controller.download = self._download
        self._running: dict[str, ChatService] = {}
        self._errors: dict[str, str] = {}
        #: the connection test run once after a service starts (it learns the bot's @username)
        self._checks: dict[str, asyncio.Task[None]] = {}
        self.notifier = Notifier(hub)
        self._lock = asyncio.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        #: one lock per repo: two approval events close together give one message (the ids live in the repo's settings)
        self._approval_locks: dict[str, asyncio.Lock] = {}

    async def _typing(self, service: str, chat_id: str) -> None:
        svc = self._running.get(service)
        if svc is not None:
            await svc.send_typing(chat_id)

    async def _download(self, service: str, file_id: str, max_bytes: int) -> tuple[bytes, str]:
        svc = self._running.get(service)
        if svc is None:
            raise NotImplementedError(f"{service} is not running")
        return await svc.download(file_id, max_bytes)

    def _env(self) -> dict[str, str]:
        return load_chat_env(self.hub.home.root)

    def _allowed(self, service: str) -> frozenset[str]:
        name = _ALLOWED_ENV.get(service)
        return parse_allowed_ids(self._env().get(name)) if name else frozenset()

    def _enabled(self, service: str) -> bool:
        return bool(getattr(load_global_settings(self.hub.home).chat, f"{service}_enabled", False))

    async def reload(self) -> None:
        """Make the running services match the settings and env (start, stop or restart on a new token)."""
        async with self._lock:
            self._loop = asyncio.get_running_loop()
            env = self._env()
            self._errors.clear()
            for name, factory in registered_services().items():
                self._cancel_check(name)
                running = self._running.pop(name, None)
                if running is not None:
                    await running.stop()
                if not self._enabled(name):
                    continue
                try:
                    service = factory(env)
                    if service is None:
                        continue
                    await service.start(self.controller.handle)
                except Exception as exc:  # noqa: BLE001 - a broken bot must not stop the server
                    log.warning("chat service %s failed to start: %s", name, type(exc).__name__)
                    self._errors[name] = f"{type(exc).__name__}: {exc}"[:200]
                    continue
                self._running[name] = service
                # in the background, so a save or a server start does not wait for the service: the section then
                # shows the bot's @username without a click on Reload & test
                self._checks[name] = asyncio.create_task(self._check(name, service))

    def _cancel_check(self, name: str) -> None:
        task = self._checks.pop(name, None)
        if task is not None and not task.done():
            task.cancel()

    async def _check(self, name: str, service: ChatService) -> None:
        try:
            await asyncio.wait_for(service.check(), CHECK_TIMEOUT_S)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - reported through status(); never fails the caller
            if not service.last_error:
                service.last_error = f"{type(exc).__name__}: {exc}"[:200]
            log.warning("chat service %s check failed: %s", name, service.last_error)

    async def reload_and_check(self) -> ChatStatus:
        """Re-read the env, restart the services, then test each one (the result lands in `status()`)."""
        await self.reload()
        for name, service in list(self._running.items()):
            self._cancel_check(name)  # the background one: this request waits for its own
            await self._check(name, service)
        return self.status()

    async def stop(self) -> None:
        async with self._lock:
            for name in list(self._checks):
                self._cancel_check(name)
            for name, service in list(self._running.items()):
                try:
                    await service.stop()
                except Exception:  # noqa: BLE001
                    log.exception("chat service %s did not stop cleanly", name)
            self._running.clear()

    def notify_verify(self, repo_id: str, event: str, record: RunRecord) -> None:
        """A Prod verify message (deploy started / finished, verify passed / failed, approval request) to every allowed
        person on every running service. Callable from any thread; never raises."""
        loop = self._loop
        if loop is not None and event == "deploy_started":  # the next approval after a deploy is a message of its own
            loop.call_soon_threadsafe(lambda: loop.create_task(self._forget_approvals(repo_id)))
        if loop is None or not self._running:
            return
        try:
            reply = verify_reply(self.hub, repo_id, event, record)
        except Exception:  # noqa: BLE001 - a message that cannot be built is not worth failing a run
            log.exception("could not build the verify message")
            return
        if event == "approval":  # one message per repo, edited as the list changes (docs/prod.md)
            loop.call_soon_threadsafe(lambda: loop.create_task(self._approval(repo_id, reply)))
            return
        loop.call_soon_threadsafe(lambda: loop.create_task(self._broadcast(reply)))

    def _approval_lock(self, repo_id: str) -> asyncio.Lock:
        return self._approval_locks.setdefault(repo_id, asyncio.Lock())

    async def _forget_approvals(self, repo_id: str) -> None:
        async with self._approval_lock(repo_id):
            try:
                set_setting(self.hub.get(repo_id).engine, APPROVAL_SETTING, {})
            except Exception:  # noqa: BLE001 - an unknown repo has nothing to forget
                log.exception("could not forget the approval messages of %s", repo_id)

    async def _approval(self, repo_id: str, reply: Reply) -> None:
        """The deploy approval of a repo: edit the message already sent for it, else send one and keep its id in the
        repo's settings (a restart edits it too). One at a time per repo."""
        async with self._approval_lock(repo_id):
            try:
                ctx = self.hub.get(repo_id)
            except Exception:  # noqa: BLE001 - the message still goes out, without a remembered id
                log.exception("could not find the repo %s for the approval message", repo_id)
                ctx = None
            try:
                group = ctx.runtime.deploy_group if ctx is not None and ctx.runtime is not None else None  # type: ignore[attr-defined]
                if group is not None:
                    view = await asyncio.to_thread(group.view)
                    if view.tickets:
                        reply = approval_list_reply(repo_id, view, reply)
            except Exception:  # noqa: BLE001 - the plain message still goes out
                log.exception("could not build the deploy list for the approval message")
            ids: dict[str, str] = {}
            if ctx is not None:
                stored = get_setting(ctx.engine, APPROVAL_SETTING, {})
                ids = {str(k): str(v) for k, v in stored.items()} if isinstance(stored, dict) else {}
            for name, service in list(self._running.items()):
                for chat_id in sorted(self._allowed(name)):
                    key = f"{name}:{chat_id}"
                    try:
                        mid = ids.get(key)
                        if mid is not None and await service.edit_message(chat_id, mid, reply):
                            continue
                        sent = await service.send_notification(chat_id, reply)
                        if sent is not None:
                            ids[key] = sent
                            if ctx is not None:
                                set_setting(ctx.engine, APPROVAL_SETTING, dict(ids))
                    except Exception as exc:  # noqa: BLE001 - one unreachable chat must not stop the others
                        log.warning("chat %s: could not notify %s: %s", name, chat_id, type(exc).__name__)

    def notify_text(self, text: str) -> None:
        """A plain message to every allowed person on every running service. Callable from any thread; never raises."""
        loop = self._loop
        if loop is None or not self._running:
            return
        reply = Reply(text=text, plain=True)
        loop.call_soon_threadsafe(lambda: loop.create_task(self._broadcast(reply)))

    async def on_attention(self, lst: AttentionList) -> None:
        """A rebuilt attention list: push what is new, edit what was handled (chat/notify.py). Never raises."""
        if not self._running:
            return
        try:
            chat = load_global_settings(self.hub.home).chat
            switches = {kind: bool(getattr(chat, name, True)) for kind, name in SWITCHES.items()}
            await self.notifier.on_attention(lst, dict(self._running), self._allowed, switches)
            await self.notifier.on_manager_actions(dict(self._running), self._allowed, switches)
            await self.notifier.on_umbrella_notes(dict(self._running), self._allowed, switches)
        except Exception:  # noqa: BLE001 - a failed push must not stop the attention loop
            log.exception("chat: could not push the attention list")

    async def _broadcast(self, reply: Reply) -> None:
        for name, service in list(self._running.items()):
            for chat_id in sorted(self._allowed(name)):
                try:
                    await service.send_buttons(chat_id, reply)
                except Exception as exc:  # noqa: BLE001 - one unreachable chat must not stop the others
                    log.warning("chat %s: could not notify %s: %s", name, chat_id, type(exc).__name__)

    def status(self) -> ChatStatus:
        env = self._env()
        out: list[ChatServiceStatus] = []
        for name in registered_services():
            enabled = self._enabled(name)
            token = bool(env.get(_TOKEN_ENV.get(name, ""), "").strip())
            if not enabled:
                state = "disabled"
            elif name in self._errors:
                state = "error"
            elif name in self._running:
                # a rebuilt service still waiting out a rate limit has no error of its own yet: still an error
                busy = self._running[name]
                state = "error" if busy.last_error or busy.retry_after_s() else "running"
            elif not token:
                state = "missing_token"
            else:
                state = "error"
            service = self._running.get(name) if enabled else None
            last_ok = service.last_ok_at if service else None
            out.append(ChatServiceStatus(
                name=name, enabled=enabled, state=state, token_configured=token,
                allowed_count=len(parse_allowed_ids(env.get(_ALLOWED_ENV.get(name, "")))),
                error=self._errors.get(name) or (service.last_error if service else None)
                or ("Rate limited: waiting before polling again" if service and service.retry_after_s() else None),
                bot_username=service.identity if service else None,
                last_ok_at=datetime.fromtimestamp(last_ok, UTC).isoformat() if last_ok else None,
                retry_after_s=service.retry_after_s() if service else None,
            ))
        return ChatStatus(
            services=out, env_file=str(self.hub.home.root / ".env"),
            token_env=TELEGRAM_TOKEN_ENV, allowed_env=TELEGRAM_ALLOWED_ENV,
        )
