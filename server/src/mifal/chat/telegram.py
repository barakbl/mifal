"""Telegram bot: long-polls getUpdates, sends via sendMessage. stdlib only (urllib in a worker thread)."""

from __future__ import annotations

import asyncio
import json
import logging
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from .base import ChatService, IncomingMessage, MessageHandler

log = logging.getLogger("mifal.chat.telegram")

API = "https://api.telegram.org"
POLL_TIMEOUT_S = 25
MAX_MESSAGE = 4096
BACKOFF_START_S = 2.0
BACKOFF_MAX_S = 60.0

#: transport(method, params, timeout_s) -> the decoded `result` of the API reply; raises on any failure
Transport = Callable[[str, dict[str, Any], float], Any]


class TelegramError(RuntimeError):
    pass


def split_message(text: str, limit: int = MAX_MESSAGE) -> list[str]:
    """Chunks of at most `limit` chars, cut at a newline when there is one."""
    text = text.strip() or "(empty)"
    out: list[str] = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut <= 0:
            cut = limit
        out.append(text[:cut].rstrip())
        text = text[cut:].lstrip("\n")
    if text:
        out.append(text)
    return out


def make_transport(token: str) -> Transport:
    def call(method: str, params: dict[str, Any], timeout: float) -> Any:
        req = urllib.request.Request(
            f"{API}/bot{token}/{method}", data=json.dumps(params).encode(),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - fixed https host
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise TelegramError(f"{method}: HTTP {exc.code}") from None  # no URL: it carries the token
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise TelegramError(f"{method}: {type(exc).__name__}") from None
        if not isinstance(data, dict) or not data.get("ok"):
            raise TelegramError(f"{method}: {str((data or {}).get('description', 'not ok'))[:200]}")
        return data.get("result")

    return call


class TelegramService(ChatService):
    name = "telegram"

    def __init__(self, token: str, *, transport: Transport | None = None, backoff_start: float = BACKOFF_START_S,
                 poll_timeout: int = POLL_TIMEOUT_S) -> None:
        self._transport = transport or make_transport(token)
        self._backoff_start = backoff_start
        self._poll_timeout = poll_timeout
        self._handler: MessageHandler | None = None
        self._task: asyncio.Task[None] | None = None
        self._offset = 0
        self.last_error: str | None = None

    async def start(self, handler: MessageHandler) -> None:
        if self._task is not None:
            return
        self._handler = handler
        self._task = asyncio.create_task(self._run(), name="mifal-chat-telegram")

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()  # the in-flight poll (a worker thread) ends on its own within the poll timeout
            await asyncio.gather(task, return_exceptions=True)

    async def send(self, chat_id: str, text: str) -> None:
        for chunk in split_message(text):
            await asyncio.to_thread(self._transport, "sendMessage", {"chat_id": chat_id, "text": chunk}, 15.0)

    async def _run(self) -> None:
        delay = self._backoff_start
        while True:
            try:
                updates = await asyncio.to_thread(
                    self._transport, "getUpdates",
                    {"offset": self._offset, "timeout": self._poll_timeout, "allowed_updates": ["message"]},
                    self._poll_timeout + 10.0,
                )
                self.last_error = None
                delay = self._backoff_start
                for upd in updates or []:
                    await self._dispatch(upd)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - the loop must survive; the message never holds the token
                self.last_error = str(exc)[:200]
                log.warning("telegram poll failed: %s (retry in %.0fs)", self.last_error, delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, BACKOFF_MAX_S)

    async def _dispatch(self, upd: Any) -> None:
        if not isinstance(upd, dict):
            return
        uid = upd.get("update_id")
        if isinstance(uid, int):
            self._offset = max(self._offset, uid + 1)  # advance first: a poison update is never replayed
        msg = upd.get("message")
        if not isinstance(msg, dict) or not isinstance(msg.get("text"), str):
            return
        sender, chat = msg.get("from"), msg.get("chat")
        if not isinstance(sender, dict) or not isinstance(chat, dict) or "id" not in sender or "id" not in chat:
            return
        incoming = IncomingMessage(self.name, str(chat["id"]), str(sender["id"]), msg["text"])
        assert self._handler is not None
        try:
            reply = await self._handler(incoming)
            if reply:
                await self.send(incoming.chat_id, reply)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - one bad message must not stop the bot
            log.warning("telegram message handling failed: %s", type(exc).__name__)
            try:
                await self.send(incoming.chat_id, "Something went wrong handling that. Try again.")
            except Exception:  # noqa: BLE001
                pass
