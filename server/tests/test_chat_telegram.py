"""TelegramService against a fake transport: parsing, offsets, splitting, backoff, no token in logs."""

from __future__ import annotations

import asyncio
import logging
import time

import pytest

from mifal.chat.base import IncomingMessage
from mifal.chat.telegram import MAX_MESSAGE, TelegramError, TelegramService, make_transport, split_message


def _update(uid: int, text: str, user: int = 7, chat: int = 7) -> dict:
    return {"update_id": uid, "message": {"text": text, "from": {"id": user}, "chat": {"id": chat}}}


class Fake:
    def __init__(self, batches):
        self.batches = list(batches)
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, method, params, timeout):
        self.calls.append((method, dict(params)))
        if method == "sendMessage":
            return {}
        if not self.batches:
            time.sleep(0.02)  # idle poll
            return []
        item = self.batches.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


async def _until(pred, timeout=3.0):
    for _ in range(int(timeout / 0.01)):
        if pred():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("timed out")


def test_split_message():
    assert split_message("hi") == ["hi"]
    chunks = split_message(("a" * 50 + "\n") * 200, 1000)
    assert all(len(c) <= 1000 for c in chunks) and len(chunks) > 1
    assert split_message("x" * (MAX_MESSAGE * 2 + 1))[0] == "x" * MAX_MESSAGE


def test_updates_are_dispatched_replied_and_offset_advances():
    asyncio.run(_updates_are_dispatched_replied_and_offset_advances())


async def _updates_are_dispatched_replied_and_offset_advances():
    # the third batch blocks forever so the loop idles once the first two are consumed
    t = Fake([[_update(10, "/help"), {"update_id": 11, "message": {"photo": []}}], [_update(12, "/repos")]])
    seen: list[IncomingMessage] = []

    async def handler(m):
        seen.append(m)
        return f"re:{m.text}"

    svc = TelegramService("tok", transport=t, backoff_start=0.01)
    await svc.start(handler)
    await _until(lambda: len(seen) == 2 and sum(c[0] == "sendMessage" for c in t.calls) == 2)
    await svc.stop()
    await svc.stop()  # twice is fine
    assert seen[0] == IncomingMessage("telegram", "7", "7", "/help")
    offsets = [p["offset"] for m, p in t.calls if m == "getUpdates"]
    assert offsets[:3] == [0, 12, 13]
    sent = [p for m, p in t.calls if m == "sendMessage"]
    assert sent[0] == {"chat_id": "7", "text": "re:/help"}


def test_errors_back_off_and_never_log_the_token(caplog):
    asyncio.run(_errors_back_off_and_never_log_the_token(caplog))


async def _errors_back_off_and_never_log_the_token(caplog):
    secret = "123456:SECRET-TOKEN"
    t = Fake([TelegramError("getUpdates: HTTP 502"), RuntimeError("boom"), [_update(1, "x")]])
    got: list[str] = []

    async def handler(m):
        got.append(m.text)
        return None

    caplog.set_level(logging.DEBUG)
    svc = TelegramService(secret, transport=t, backoff_start=0.01)
    await svc.start(handler)
    await _until(lambda: got == ["x"])
    await svc.stop()
    assert any("poll failed" in r.message for r in caplog.records)
    assert secret not in caplog.text and svc.last_error is None


def test_handler_crash_replies_generically_and_keeps_polling():
    asyncio.run(_handler_crash_replies_generically_and_keeps_polling())


async def _handler_crash_replies_generically_and_keeps_polling():
    t = Fake([[_update(1, "a"), _update(2, "b")]])
    calls: list[str] = []

    async def handler(m):
        calls.append(m.text)
        if m.text == "a":
            raise RuntimeError("bad")
        return "ok"

    svc = TelegramService("tok", transport=t, backoff_start=0.01)
    await svc.start(handler)
    await _until(lambda: sum(c[0] == "sendMessage" for c in t.calls) == 2)
    await svc.stop()
    texts = [p["text"] for m, p in t.calls if m == "sendMessage"]
    assert texts[0].startswith("Something went wrong") and texts[1] == "ok"


def test_real_transport_error_hides_the_token(monkeypatch):
    import urllib.error
    import urllib.request

    def boom(req, timeout):
        raise urllib.error.URLError(f"cannot reach {req.full_url}")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(TelegramError) as ei:
        make_transport("SECRET")("getMe", {}, 1)
    assert "SECRET" not in str(ei.value) and "SECRET" not in repr(ei.value.__cause__)
