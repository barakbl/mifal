"""TelegramService against a fake transport: parsing, offsets, splitting, backoff, no token in logs."""

from __future__ import annotations

import asyncio
import logging
import threading
import time

import pytest

from mifal.chat.base import Button, IncomingMessage, Reply
from mifal.chat.telegram import MAX_MESSAGE, TelegramError, TelegramService, make_transport, split_message


def _update(uid: int, text: str, user: int = 7, chat: int = 7) -> dict:
    return {"update_id": uid, "message": {"text": text, "from": {"id": user}, "chat": {"id": chat}}}


class Fake:
    def __init__(self, batches):
        self.batches = list(batches)
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, method, params, timeout):
        self.calls.append((method, dict(params)))
        if method in ("sendMessage", "editMessageText", "answerCallbackQuery", "sendChatAction"):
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
    # after the two batches the Fake returns [] (an idle poll) so the loop keeps polling
    t = Fake([[_update(10, "/help"), {"update_id": 11, "message": {"photo": []}}], [_update(12, "/repos")]])
    seen: list[IncomingMessage] = []

    async def handler(m):
        seen.append(m)
        return f"re:{m.text}"

    svc = TelegramService("tok", transport=t, backoff_start=0.01)
    await svc.start(handler)
    # also wait for the poll after the last batch (offset 13): stopping earlier can cancel the loop before it is issued
    await _until(
        lambda: len(seen) == 2
        and sum(c[0] == "sendMessage" for c in t.calls) == 2
        and any(m == "getUpdates" and p["offset"] == 13 for m, p in t.calls)
    )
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


@pytest.fixture(autouse=True)
def _clear_blocks():
    from mifal.chat import telegram as tg

    tg._BLOCKED_UNTIL.clear()
    yield
    tg._BLOCKED_UNTIL.clear()


def test_real_transport_parses_a_429_body_without_the_url(monkeypatch):
    import io
    import json
    import urllib.error
    import urllib.request

    body = json.dumps({"ok": False, "error_code": 429, "description": "Too Many Requests: retry after 32",
                       "parameters": {"retry_after": 32}}).encode()

    def boom(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {}, io.BytesIO(body))

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(TelegramError) as ei:
        make_transport("SECRET")("getUpdates", {}, 1)
    assert ei.value.retry_after == 32
    assert "HTTP 429" in str(ei.value) and "retry after 32s" in str(ei.value)
    assert "SECRET" not in str(ei.value) and "api.telegram.org" not in str(ei.value)


def test_real_transport_http_error_without_a_body(monkeypatch):
    import io
    import urllib.error
    import urllib.request

    def boom(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 502, "Bad Gateway", {}, io.BytesIO(b"<html>"))

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(TelegramError) as ei:
        make_transport("SECRET")("getUpdates", {}, 1)
    assert str(ei.value) == "getUpdates: HTTP 502" and ei.value.retry_after is None


class _Clock:
    """A fake monotonic clock that the fake sleep advances."""

    def __init__(self):
        self.now = 1000.0
        self.slept: list[float] = []

    def __call__(self):
        return self.now

    async def sleep(self, s):
        self.slept.append(s)
        self.now += s
        await asyncio.sleep(0)


def _rate_limited(secs=32):
    return TelegramError(f"getUpdates: HTTP 429, retry after {secs}s", secs)


def test_retry_after_is_honoured_and_status_recovers():
    asyncio.run(_retry_after_is_honoured_and_status_recovers())


async def _retry_after_is_honoured_and_status_recovers():
    clock = _Clock()
    t = Fake([_rate_limited(32), [_update(1, "x")]])
    got: list[str] = []

    async def handler(m):
        got.append(m.text)

    seen: list[tuple[str | None, int | None]] = []

    async def sleep(s):  # what the status would show while the poller waits
        seen.append((svc.last_error, svc.retry_after_s()))
        await clock.sleep(s)

    svc = TelegramService("tok-a", transport=t, backoff_start=2.0, clock=clock, sleep=sleep, jitter=lambda: 0.5)
    await svc.start(handler)
    await _until(lambda: got == ["x"])
    await svc.stop()
    assert clock.slept[0] >= 32  # not the 2s backoff
    assert "429" in seen[0][0] and seen[0][1] in (32, 33)
    assert svc.last_error is None and svc.last_ok_at is not None and svc.retry_after_s() is None


def test_a_rebuilt_service_keeps_waiting_for_the_rate_limit():
    asyncio.run(_a_rebuilt_service_keeps_waiting_for_the_rate_limit())


async def _a_rebuilt_service_keeps_waiting_for_the_rate_limit():
    clock = _Clock()
    async def never(_s):  # the first service is still waiting when the settings are saved
        await asyncio.sleep(3600)

    first = TelegramService("tok-b", transport=Fake([_rate_limited(30)]), clock=clock, sleep=never, jitter=lambda: 0)

    async def handler(m):
        return None

    await first.start(handler)
    await _until(lambda: first.last_error is not None)
    await first.stop()
    # a settings save builds a new service for the same token: it must not poll before the block is over
    t2 = Fake([[_update(1, "x")]])
    clock2 = _Clock()
    clock2.now = clock.now  # same timeline, nothing elapsed
    second = TelegramService("tok-b", transport=t2, clock=clock2, sleep=clock2.sleep, jitter=lambda: 0)
    assert second.retry_after_s() is not None
    await second.start(handler)
    await _until(lambda: any(c[0] == "getUpdates" for c in t2.calls))
    await second.stop()
    assert clock2.slept and clock2.slept[0] > 20  # waited the remainder, not 2s
    other = TelegramService("tok-other", transport=Fake([]), clock=clock2)
    assert other.retry_after_s() is None  # another token is unaffected


def test_check_learns_the_username_and_reports_failures():
    asyncio.run(_check_learns_the_username_and_reports_failures())


async def _check_learns_the_username_and_reports_failures():
    def ok(method, params, timeout):
        assert method == "getMe"
        return {"id": 1, "username": "my_bot"}

    svc = TelegramService("tok-c", transport=ok)
    await svc.check()
    assert svc.identity == "@my_bot" and svc.last_error is None and svc.last_ok_at is not None

    def limited(method, params, timeout):
        raise _rate_limited(10)

    bad = TelegramService("tok-d", transport=limited)
    with pytest.raises(TelegramError):
        await bad.check()
    assert "429" in bad.last_error and bad.retry_after_s() is not None
    calls: list[str] = []

    def spy(method, params, timeout):
        calls.append(method)
        return {}

    again = TelegramService("tok-d", transport=spy)
    with pytest.raises(TelegramError):
        await again.check()  # still blocked: no call to Telegram
    assert calls == [] and "rate limited" in again.last_error


def test_updates_are_logged_by_sender_id_only(caplog):
    asyncio.run(_updates_are_logged_by_sender_id_only(caplog))


async def _updates_are_logged_by_sender_id_only(caplog):
    caplog.set_level(logging.INFO)
    t = Fake([[_update(1, "my secret text", user=4242)]])
    done = []

    async def handler(m):
        done.append(1)

    svc = TelegramService("tok-e", transport=t)
    await svc.start(handler)
    await _until(lambda: done)
    await svc.stop()
    assert "4242" in caplog.text and "my secret text" not in caplog.text


def _callback(uid: int, data: str, mid: int = 55) -> dict:
    return {"update_id": uid, "callback_query": {
        "id": "cb1", "from": {"id": 7}, "data": data, "message": {"message_id": mid, "chat": {"id": 7}}}}


def test_button_tap_is_answered_and_edits_the_message_with_a_keyboard():
    asyncio.run(_button_tap())


async def _button_tap():
    t = Fake([[_callback(20, "w")]])
    seen: list[IncomingMessage] = []

    async def handler(m):
        seen.append(m)
        return Reply("Title <b>\nA <task>", ((Button("One", "w:0"), Button("Two", "w:1")), (Button("Exit", "m"),)))

    svc = TelegramService("tok", transport=t, backoff_start=0.01)
    await svc.start(handler)
    await _until(lambda: any(c[0] == "editMessageText" for c in t.calls))
    await svc.stop()
    assert seen[0] == IncomingMessage("telegram", "7", "7", "", callback="w", message_id=55)
    assert [p["allowed_updates"] for m, p in t.calls if m == "getUpdates"][0] == ["message", "callback_query"]
    assert ("answerCallbackQuery", {"callback_query_id": "cb1"}) in t.calls
    edit = next(p for m, p in t.calls if m == "editMessageText")
    assert edit["message_id"] == 55 and edit["parse_mode"] == "HTML"
    assert edit["text"] == "<b>Title &lt;b&gt;</b>\nA &lt;task&gt;"
    assert edit["reply_markup"]["inline_keyboard"] == [
        [{"text": "One", "callback_data": "w:0"}, {"text": "Two", "callback_data": "w:1"}],
        [{"text": "Exit", "callback_data": "m"}]]


def test_reply_to_a_message_sends_and_long_text_puts_the_keyboard_on_the_last_chunk():
    asyncio.run(_long_reply())


async def _long_reply():
    t = Fake([])
    svc = TelegramService("tok", transport=t)
    await svc.send_reply(IncomingMessage("telegram", "7", "7", "/start"),
                         Reply("T\n" + ("x" * 100 + "\n") * 80, ((Button("Exit", "m"),),)))
    sent = [p for m, p in t.calls if m == "sendMessage"]
    assert len(sent) >= 2 and all("reply_markup" not in p for p in sent[:-1]) and "reply_markup" in sent[-1]
    assert "<b>" not in sent[-1]["text"]  # a split reply has no title in its last chunk
    assert not any(m == "editMessageText" for m, _ in t.calls)


def test_escaping_never_pushes_a_chunk_over_the_limit():
    async def run():
        t = Fake([])
        svc = TelegramService("tok", transport=t)
        await svc.send_reply(IncomingMessage("telegram", "7", "7", "/start"),
                             Reply("T\n" + "&" * 3000, ((Button("Exit", "m"),),)))
        return [p for m, p in t.calls if m == "sendMessage"]

    sent = asyncio.run(run())
    assert len(sent) == 1 and len(sent[0]["text"]) <= 4096 and "parse_mode" not in sent[0]


def test_send_typing_calls_send_chat_action_and_swallows_errors():
    asyncio.run(_typing())


async def _typing():
    t = Fake([])
    svc = TelegramService("tok", transport=t)
    await svc.send_typing("7")
    assert ("sendChatAction", {"chat_id": "7", "action": "typing"}) in t.calls

    def boom(method, params, timeout):
        raise TelegramError("sendChatAction: HTTP 502")

    await TelegramService("tok", transport=boom).send_typing("7")  # cosmetic: no exception


def test_plain_reply_has_no_bold_title_and_is_split_at_the_limit():
    asyncio.run(_plain_reply())


async def _plain_reply():
    t = Fake([])
    svc = TelegramService("tok", transport=t)
    await svc.send_reply(IncomingMessage("telegram", "7", "7", "hi"),
                         Reply("First <line>\nrest", ((Button("End", "ze"),),), plain=True))
    [one] = [p for m, p in t.calls if m == "sendMessage"]
    assert one["text"] == "First &lt;line&gt;\nrest" and "<b>" not in one["text"]
    t.calls.clear()
    await svc.send_reply(IncomingMessage("telegram", "7", "7", "hi"),
                         Reply("word " * 2000, ((Button("End", "ze"),),), plain=True))
    sent = [p for m, p in t.calls if m == "sendMessage"]
    assert len(sent) >= 3 and all(len(p["text"]) <= MAX_MESSAGE for p in sent)
    assert "reply_markup" in sent[-1] and all("reply_markup" not in p for p in sent[:-1])


def test_a_link_button_has_a_url_and_a_notification_returns_its_message_id():
    asyncio.run(_notification_roundtrip())


async def _notification_roundtrip():
    class Ids(Fake):
        def __call__(self, method, params, timeout):
            super().__call__(method, params, timeout)
            return {"message_id": 41} if method == "sendMessage" else {}

    t = Ids([])
    svc = TelegramService("tok", transport=t)
    reply = Reply("Title\nbody", ((Button("Mark", "i:a:v"), Button("Open PR", url="https://github.com/o/r/pull/3")),))
    assert await svc.send_notification("7", reply) == "41"
    params = next(p for m, p in t.calls if m == "sendMessage")
    assert params["reply_markup"]["inline_keyboard"] == [[
        {"text": "Mark", "callback_data": "i:a:v"}, {"text": "Open PR", "url": "https://github.com/o/r/pull/3"}]]
    await svc.edit_notification("7", "41", "Title\n\nHandled")
    edit = next(p for m, p in t.calls if m == "editMessageText")
    assert edit["message_id"] == 41 and edit["reply_markup"] == {"inline_keyboard": []} and "Handled" in edit["text"]


@pytest.mark.parametrize("error", ["HTTP 400: Bad Request: message is not modified", "HTTP 400: message to edit not found"])
def test_editing_a_notification_swallows_not_modified_and_gone(error):
    def transport(method, params, timeout):
        raise TelegramError(f"{method}: {error}")

    asyncio.run(TelegramService("tok", transport=transport).edit_notification("7", "41", "x"))


def test_editing_a_notification_reports_other_errors():
    def transport(method, params, timeout):
        raise TelegramError("editMessageText: HTTP 500")

    with pytest.raises(TelegramError):
        asyncio.run(TelegramService("tok", transport=transport).edit_notification("7", "41", "x"))


def test_voice_and_photo_updates_carry_their_media_and_empty_ones_are_ignored():
    seen: list[IncomingMessage] = []

    async def handler(m):
        seen.append(m)

    async def go():
        svc = TelegramService("tok", transport=Fake([]))
        svc._handler = handler
        who = {"from": {"id": 7}, "chat": {"id": 7}}
        await svc._dispatch({"update_id": 1, "message": {**who, "voice": {"file_id": "v1", "duration": 12, "file_size": 99}}})
        await svc._dispatch({"update_id": 2, "message": {**who, "caption": "cap", "photo": [
            {"file_id": "small", "width": 90, "height": 60}, {"file_id": "big", "width": 1280, "height": 960}]}})
        await svc._dispatch({"update_id": 3, "message": {**who, "photo": []}})
        await svc._dispatch({"update_id": 4, "message": {**who, "sticker": {}}})

    asyncio.run(go())
    assert [(m.media, m.file_id, m.duration, m.file_size, m.text) for m in seen] == [
        ("voice", "v1", 12, 99, ""), ("photo", "big", None, None, "cap")]


def test_download_asks_get_file_and_refuses_a_file_over_the_limit():
    class T(Fake):
        def __call__(self, method, params, timeout):
            self.calls.append((method, dict(params)))
            return {"file_path": "photos/a.jpg", "file_size": 500}

    svc = TelegramService("tok", transport=T([]))
    with pytest.raises(TelegramError, match="too large"):
        asyncio.run(svc.download("f1", 100))
    assert svc._transport.calls == [("getFile", {"file_id": "f1"})]


# ---- stopping does not wait for the open poll (#1365) ----------------------------------------


def _poll_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name == "mifal-telegram-poll"]


def test_stop_and_the_end_of_the_loop_do_not_wait_for_the_open_poll():
    in_poll, release, done = threading.Event(), threading.Event(), threading.Event()

    def transport(method, params, timeout):
        if method == "getUpdates":
            in_poll.set()
            assert release.wait(30)
        return []

    async def main():
        svc = TelegramService("tok", transport=transport, backoff_start=0.01)
        await svc.start(lambda m: None)  # type: ignore[arg-type,return-value]
        await _until(in_poll.is_set)
        await svc.stop()

    def run_loop():
        asyncio.run(main())  # joins the default executor's threads when it ends
        done.set()

    loop_thread = threading.Thread(target=run_loop, name="test-telegram-loop")
    loop_thread.start()
    try:
        assert done.wait(10), "the end of the event loop waited for the open poll"
    finally:
        release.set()
        loop_thread.join(30)
        for t in _poll_threads():
            t.join(30)


class _Server:
    """Keeps an update until a poll asks for a higher offset (what Telegram does); holds the first poll on an event."""

    def __init__(self) -> None:
        self.updates: list[dict] = []
        self.hold_first = True
        self.in_poll, self.release, self.in_idle, self.park = (threading.Event() for _ in range(4))

    def __call__(self, method, params, timeout):
        if method != "getUpdates":
            return {}
        if self.hold_first:
            self.hold_first = False
            self.in_poll.set()
            assert self.release.wait(30)
        self.updates = [u for u in self.updates if u["update_id"] >= params["offset"]]
        if not self.updates:  # an idle poll waits (a real one would long-poll)
            self.in_idle.set()
            assert self.park.wait(30)
            return []
        return list(self.updates)


def test_an_update_from_the_poll_open_at_the_stop_is_handled_once_after_the_next_start():
    server = _Server()
    seen: list[str] = []

    async def handler(m):
        seen.append(m.text)
        return "ok"

    async def main():
        first = TelegramService("tok", transport=server, backoff_start=0.01)
        await first.start(handler)
        await _until(server.in_poll.is_set)
        server.updates.append(_update(5, "once"))  # arrives while the poll is open
        await first.stop()
        server.release.set()  # the old poll returns it now: nobody takes it, its offset is not confirmed
        for t in _poll_threads():
            await asyncio.to_thread(t.join, 30)
        assert seen == []
        second = TelegramService("tok", transport=server, backoff_start=0.01)
        await second.start(handler)
        await _until(lambda: seen == ["once"] and server.in_idle.is_set())  # offset 6 asked: the update is confirmed
        await second.stop()
        assert server.updates == []

    try:
        asyncio.run(main())
    finally:
        server.release.set()
        server.park.set()
        for t in _poll_threads():
            t.join(30)
    assert seen == ["once"]
