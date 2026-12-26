"""Telegram bot: long-polls getUpdates, sends via sendMessage. stdlib only (urllib in a worker thread)."""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import html
import json
import logging
import math
import random
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Awaitable, Callable
from typing import Any

from .base import ChatService, IncomingMessage, MessageHandler, Reply

log = logging.getLogger("mifal.chat.telegram")

API = "https://api.telegram.org"
POLL_TIMEOUT_S = 25
MAX_MESSAGE = 4096
BACKOFF_START_S = 2.0
BACKOFF_MAX_S = 60.0

#: transport(method, params, timeout_s) -> the decoded `result` of the API reply; raises on any failure
Transport = Callable[[str, dict[str, Any], float], Any]


class TelegramError(RuntimeError):
    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


#: token hash -> time.monotonic() until which Telegram asked us to stay quiet. Module level so a rebuilt service
#: (settings save, reload) keeps waiting. Keyed by a hash: the token itself is never stored here.
_BLOCKED_UNTIL: dict[str, float] = {}


def _token_key(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()[:16]


def _retry_after_of(data: Any) -> float | None:
    params = data.get("parameters") if isinstance(data, dict) else None
    value = params.get("retry_after") if isinstance(params, dict) else None
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else None


def _describe(method: str, status: str, data: Any, retry_after: float | None) -> str:
    desc = str((data or {}).get("description", "")) if isinstance(data, dict) else ""
    desc = re.sub(r"https?://\S+", "<url>", desc)[:200]
    parts = f"{method}: {status}"
    if desc:
        parts += f": {desc}"
    if retry_after is not None:
        parts += f", retry after {retry_after:.0f}s"
    return parts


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


def _html(text: str) -> str:
    """Escaped text with the first line (the screen title) in bold."""
    head, sep, rest = text.partition("\n")
    return f"<b>{html.escape(head)}</b>{sep}{html.escape(rest)}"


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
            body: Any = None
            try:
                body = json.loads(exc.read().decode("utf-8", errors="replace"))
            except Exception:  # noqa: BLE001 - the body is a bonus; the status code is enough
                pass
            retry_after = _retry_after_of(body)
            # no URL in the message: it carries the token
            raise TelegramError(_describe(method, f"HTTP {exc.code}", body, retry_after), retry_after) from None
        except (urllib.error.URLError, OSError, ValueError) as exc:
            raise TelegramError(f"{method}: {type(exc).__name__}") from None
        if not isinstance(data, dict) or not data.get("ok"):
            retry_after = _retry_after_of(data)
            raise TelegramError(_describe(method, "not ok", data, retry_after), retry_after)
        return data.get("result")

    return call


def _media_of(msg: dict[str, Any]) -> tuple[str, str, int | None, int | None] | None:
    """(kind, file_id, duration, file_size) of a voice message or photo, else None."""
    def num(v: Any) -> int | None:
        return v if isinstance(v, int) and not isinstance(v, bool) else None

    voice = msg.get("voice")
    if isinstance(voice, dict) and isinstance(voice.get("file_id"), str):
        return "voice", voice["file_id"], num(voice.get("duration")), num(voice.get("file_size"))
    photos = msg.get("photo")
    if isinstance(photos, list):
        sizes = [p for p in photos if isinstance(p, dict) and isinstance(p.get("file_id"), str)]
        if sizes:
            best = max(sizes, key=lambda p: num(p.get("file_size")) or (num(p.get("width")) or 0) * (num(p.get("height")) or 0))
            return "photo", best["file_id"], None, num(best.get("file_size"))
    return None


def _keyboard(reply: Reply) -> dict[str, Any]:
    return {"inline_keyboard": [
        [{"text": b.label, "url": b.url} if b.url else {"text": b.label, "callback_data": b.data} for b in row]
        for row in reply.buttons
    ]}


def _body(reply: Reply) -> tuple[list[str], dict[str, Any]]:
    """(the chunks, the params of the last one) of a message with buttons, without the chat id."""
    chunks = split_message(reply.text, MAX_MESSAGE * 3 // 4)  # headroom: HTML escaping grows the text
    body = _html(chunks[-1]) if len(chunks) == 1 and not reply.plain else html.escape(chunks[-1])  # a title only on a single chunk
    params: dict[str, Any] = {"text": body, "parse_mode": "HTML", "reply_markup": _keyboard(reply)}
    if len(body) > MAX_MESSAGE:  # escaping pushed it over the limit: send it raw
        params["text"] = chunks[-1][:MAX_MESSAGE]
        del params["parse_mode"]
    return chunks, params


class TelegramService(ChatService):
    name = "telegram"

    def __init__(self, token: str, *, transport: Transport | None = None, backoff_start: float = BACKOFF_START_S,
                 poll_timeout: int = POLL_TIMEOUT_S, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 jitter: Callable[[], float] = lambda: random.uniform(0, 1.0)) -> None:
        self._transport = transport or make_transport(token)
        self._token = token
        self._key = _token_key(token)
        self._clock = clock
        self._sleep = sleep
        self._jitter = jitter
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
            task.cancel()  # the open poll runs on its own daemon thread (`_poll_call`): nobody waits for it, and its
            # updates come again because their offset was never confirmed
            await asyncio.gather(task, return_exceptions=True)

    async def send(self, chat_id: str, text: str) -> None:
        for chunk in split_message(text):
            await asyncio.to_thread(self._transport, "sendMessage", {"chat_id": chat_id, "text": chunk}, 15.0)

    async def download(self, file_id: str, max_bytes: int) -> tuple[bytes, str]:
        info = await asyncio.to_thread(self._transport, "getFile", {"file_id": file_id}, 15.0)
        path = info.get("file_path") if isinstance(info, dict) else None
        size = info.get("file_size") if isinstance(info, dict) else None
        if not isinstance(path, str) or not path:
            raise TelegramError("getFile: no file path")
        if isinstance(size, int) and size > max_bytes:
            raise TelegramError("getFile: file too large")
        return await asyncio.to_thread(self._fetch, path, max_bytes)

    def _fetch(self, path: str, max_bytes: int) -> tuple[bytes, str]:
        req = urllib.request.Request(f"{API}/file/bot{self._token}/{path}")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 - fixed https host
                data = resp.read(max_bytes + 1)
        except (urllib.error.URLError, OSError) as exc:
            raise TelegramError(f"file download: {type(exc).__name__}") from None  # the URL carries the token
        if len(data) > max_bytes:
            raise TelegramError("file download: file too large")
        ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
        mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "oga": "audio/ogg", "ogg": "audio/ogg"}.get(ext, "application/octet-stream")
        return data, mime

    async def send_typing(self, chat_id: str) -> None:
        try:
            await asyncio.to_thread(self._transport, "sendChatAction", {"chat_id": chat_id, "action": "typing"}, 10.0)
        except Exception as exc:  # noqa: BLE001 - cosmetic
            log.info("telegram typing indicator failed: %s", type(exc).__name__)

    async def send_buttons(self, chat_id: str, reply: Reply) -> None:
        await self.send_reply(IncomingMessage(self.name, chat_id, "", ""), reply)

    async def send_notification(self, chat_id: str, reply: Reply) -> str | None:
        """A message nobody asked for, with its buttons; returns its message id so it can be edited later."""
        chunks, body = _body(reply)
        for chunk in chunks[:-1]:
            await self.send(chat_id, chunk)
        result = await asyncio.to_thread(self._transport, "sendMessage", {"chat_id": chat_id, **body}, 15.0)
        mid = result.get("message_id") if isinstance(result, dict) else None
        return str(mid) if isinstance(mid, int) else None

    async def edit_notification(self, chat_id: str, message_id: str, text: str) -> None:
        """New text, no buttons. A message that is already like that or gone is not an error."""
        if not message_id.isdigit():
            return
        params = {"chat_id": chat_id, "message_id": int(message_id), "parse_mode": "HTML",
                  "text": _html(split_message(text, MAX_MESSAGE * 3 // 4)[0]),
                  "reply_markup": {"inline_keyboard": []}}
        try:
            await asyncio.to_thread(self._transport, "editMessageText", params, 15.0)
        except TelegramError as exc:
            if "not modified" in str(exc) or "not found" in str(exc):
                return
            raise

    async def edit_message(self, chat_id: str, message_id: str, reply: Reply) -> bool:
        """New text and buttons in place. False: the message is gone or too long to edit, send a new one."""
        chunks, body = _body(reply)
        if not message_id.isdigit() or len(chunks) != 1:
            return False
        try:
            await asyncio.to_thread(
                self._transport, "editMessageText", {"chat_id": chat_id, "message_id": int(message_id), **body}, 15.0)
        except TelegramError as exc:
            return "not modified" in str(exc)  # the same list again is fine; anything else: a new message
        return True

    async def send_reply(self, incoming: IncomingMessage, reply: Reply) -> None:
        """Text with an inline keyboard. A tapped button's message is edited in place (falls back to a new one)."""
        chunks, body = _body(reply)
        for chunk in chunks[:-1]:
            await self.send(incoming.chat_id, chunk)
        params: dict[str, Any] = {"chat_id": incoming.chat_id, **body}
        if incoming.callback is not None and incoming.message_id is not None and len(chunks) == 1:
            try:
                await asyncio.to_thread(
                    self._transport, "editMessageText", {**params, "message_id": incoming.message_id}, 15.0)
                return
            except TelegramError as exc:
                if "not modified" in str(exc):
                    return  # the same screen was tapped again
                log.info("telegram edit failed, sending a new message: %s", str(exc)[:80])
        await asyncio.to_thread(self._transport, "sendMessage", params, 15.0)

    def _blocked_for(self) -> float:
        """Seconds left of a rate-limit wait for this token (0 when none)."""
        until = _BLOCKED_UNTIL.get(self._key)
        if until is None:
            return 0.0
        left = until - self._clock()
        if left <= 0:
            _BLOCKED_UNTIL.pop(self._key, None)
            return 0.0
        return left

    def retry_after_s(self) -> int | None:
        left = self._blocked_for()
        return math.ceil(left) if left > 0 else None

    def _ok(self) -> None:
        self.last_error = None
        self.last_ok_at = time.time()
        _BLOCKED_UNTIL.pop(self._key, None)

    def _failed(self, exc: Exception) -> float | None:
        """Record a failure; returns the retry_after Telegram asked for, if any (and blocks the token for it)."""
        self.last_error = str(exc)[:200]
        retry_after = exc.retry_after if isinstance(exc, TelegramError) else None
        if retry_after is not None:
            _BLOCKED_UNTIL[self._key] = self._clock() + retry_after + self._jitter()
        return retry_after

    async def check(self) -> None:
        """`getMe`: confirms the token works and learns the bot's @username."""
        left = self._blocked_for()
        if left > 0:
            self.last_error = f"getMe: rate limited, retry after {math.ceil(left)}s"
            raise TelegramError(self.last_error, left)
        try:
            me = await asyncio.to_thread(self._transport, "getMe", {}, 15.0)
        except Exception as exc:
            self._failed(exc)
            raise
        username = me.get("username") if isinstance(me, dict) else None
        self.identity = f"@{username}" if isinstance(username, str) and username else None
        self._ok()

    async def _poll_call(self, params: dict[str, Any], timeout: float) -> Any:
        """`getUpdates` on a thread of its own, outside the loop's executor: a cancelled `to_thread` leaves its thread
        running, and the shutdown (asyncio.run, or Python's exit) waits for every executor thread, up to the poll
        timeout. A daemon thread is never waited for."""
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Any] = loop.create_future()
        ctx = contextvars.copy_context()

        def deliver(result: Any, exc: BaseException | None) -> None:
            if fut.done():  # cancelled at the stop
                return
            if exc is not None:
                fut.set_exception(exc)
            else:
                fut.set_result(result)

        def work() -> None:
            result: Any = None
            exc: BaseException | None = None
            try:
                result = ctx.run(self._transport, "getUpdates", params, timeout)
            except BaseException as e:  # noqa: BLE001 - handed to the loop, which treats it like any poll failure
                exc = e
            try:
                loop.call_soon_threadsafe(deliver, result, exc)
            except RuntimeError:  # the loop is closed: the stop is over, nobody asks
                pass

        threading.Thread(target=work, daemon=True, name="mifal-telegram-poll").start()
        return await fut

    async def _run(self) -> None:
        delay = self._backoff_start
        while True:
            try:
                left = self._blocked_for()
                if left > 0:  # a rate-limit wait outlives a reload: do not poll until it is over
                    log.info("telegram rate-limited, waiting %.0fs before polling", left)
                    await self._sleep(left)
                    continue
                updates = await self._poll_call(
                    {"offset": self._offset, "timeout": self._poll_timeout, "allowed_updates": ["message", "callback_query"]},
                    self._poll_timeout + 10.0,
                )
                self._ok()
                delay = self._backoff_start
                log.debug("telegram poll ok: %d update(s)", len(updates or []))
                for upd in updates or []:
                    await self._dispatch(upd)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - the loop must survive; the message never holds the token
                retry_after = self._failed(exc)
                wait = delay
                if retry_after is not None:
                    wait = max(delay, self._blocked_for())
                log.warning("telegram poll failed: %s (retry in %.0fs)", self.last_error, wait)
                await self._sleep(wait)
                delay = min(delay * 2, BACKOFF_MAX_S)

    async def _dispatch(self, upd: Any) -> None:
        if not isinstance(upd, dict):
            return
        uid = upd.get("update_id")
        if isinstance(uid, int):
            self._offset = max(self._offset, uid + 1)  # advance first: a poison update is never replayed
        cq = upd.get("callback_query")
        if isinstance(cq, dict):
            await self._dispatch_callback(cq)
            return
        msg = upd.get("message")
        if not isinstance(msg, dict):
            return
        media = _media_of(msg)
        if not isinstance(msg.get("text"), str) and media is None:
            return
        sender, chat = msg.get("from"), msg.get("chat")
        if not isinstance(sender, dict) or not isinstance(chat, dict) or "id" not in sender or "id" not in chat:
            return
        log.info("telegram update from sender %s", sender["id"])  # the id only, never the text
        if media is not None:
            kind, file_id, duration, size = media
            caption = msg.get("caption")
            await self._handle(IncomingMessage(
                self.name, str(chat["id"]), str(sender["id"]), caption if isinstance(caption, str) else "",
                media=kind, file_id=file_id, duration=duration, file_size=size))
            return
        await self._handle(IncomingMessage(self.name, str(chat["id"]), str(sender["id"]), msg["text"]))

    async def _dispatch_callback(self, cq: dict[str, Any]) -> None:
        sender, msg = cq.get("from"), cq.get("message")
        data = cq.get("data")
        try:
            if cq.get("id") is not None:  # always stop the button's spinner, even when the rest fails
                answer: dict[str, Any] = {"callback_query_id": cq["id"]}
                if isinstance(data, str) and data.startswith("a:"):  # an action can take a while
                    answer["text"] = "Working…"
                await asyncio.to_thread(self._transport, "answerCallbackQuery", answer, 15.0)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.info("telegram answerCallbackQuery failed: %s", type(exc).__name__)
        chat = msg.get("chat") if isinstance(msg, dict) else None
        if (not isinstance(sender, dict) or not isinstance(chat, dict) or "id" not in sender or "id" not in chat
                or not isinstance(data, str)):
            return
        log.info("telegram button from sender %s", sender["id"])  # the id only, never the data
        mid = msg.get("message_id")
        await self._handle(IncomingMessage(
            self.name, str(chat["id"]), str(sender["id"]), "", callback=data,
            message_id=mid if isinstance(mid, int) else None,
        ))

    async def _handle(self, incoming: IncomingMessage) -> None:
        assert self._handler is not None
        try:
            reply = await self._handler(incoming)
            if isinstance(reply, Reply):
                await self.send_reply(incoming, reply)
            elif reply:
                await self.send(incoming.chat_id, reply)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - one bad message must not stop the bot
            log.warning("telegram message handling failed: %s", type(exc).__name__)
            try:
                await self.send(incoming.chat_id, "Something went wrong handling that. Try again.")
            except Exception:  # noqa: BLE001
                pass
