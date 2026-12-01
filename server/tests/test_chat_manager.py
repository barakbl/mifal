"""ChatManager: enable/disable via settings, missing token, status never leaks secrets."""

from __future__ import annotations

import asyncio

import pytest
from api_helpers import R  # noqa: F401
from fastapi.testclient import TestClient

from mifal import chat as chat_pkg
from mifal.chat import base as chat_base
from mifal.chat.base import ChatService
from mifal.chat.manager import parse_allowed_ids
from mifal.schemas import GlobalSettings


class Dummy(ChatService):
    name = "telegram"

    def __init__(self):
        self.started = False
        self.stopped = False
        self.last_error = None
        self.last_ok_at = None
        self.identity = None
        self.token = None
        self.blocked: int | None = None  # seconds of a rate-limit wait left (a rebuilt TelegramService)

    def retry_after_s(self):
        return self.blocked

    async def start(self, handler):
        self.started = True

    async def stop(self):
        self.stopped = True

    async def send(self, chat_id, text):
        pass

    async def check(self):
        self.identity = f"@bot_{self.token}"


@pytest.fixture
def dummy(monkeypatch):
    made: list[Dummy] = []

    def factory(env):
        if not env.get("MIFAL_TELEGRAM_BOT_TOKEN"):
            return None
        made.append(Dummy())
        made[-1].token = env["MIFAL_TELEGRAM_BOT_TOKEN"]
        return made[-1]

    monkeypatch.setitem(chat_base._REGISTRY, "telegram", factory)
    return made


def _put(client: TestClient, enabled: bool):
    body = client.get("/api/settings").json()
    body["chat"] = {"telegram_enabled": enabled}
    res = client.put("/api/settings", json=body)
    assert res.status_code == 200, res.text
    return res.json()


def test_parse_allowed_ids():
    assert parse_allowed_ids("1, 2;3 x 4,-5") == {"1", "2", "3", "4", "-5"}
    assert parse_allowed_ids(None) == frozenset()


def test_old_settings_json_without_chat_loads():
    chat = GlobalSettings.model_validate({"poll_interval_s": 30}).chat
    assert chat.telegram_enabled is False
    assert chat.notify_question and chat.notify_environment and chat.notify_run_failed
    assert chat.notify_merge_failed and chat.notify_needs_review  # the pushes are on by default


def test_disabled_does_nothing(client, dummy, monkeypatch):
    monkeypatch.setenv("MIFAL_TELEGRAM_BOT_TOKEN", "t")
    st = client.get("/api/chat/status").json()["services"][0]
    assert st["state"] == "disabled" and not st["enabled"] and dummy == []


def test_enabled_without_token_is_missing_token(client, dummy, monkeypatch):
    monkeypatch.delenv("MIFAL_TELEGRAM_BOT_TOKEN", raising=False)
    _put(client, True)
    st = client.get("/api/chat/status").json()["services"][0]
    assert st["state"] == "missing_token" and st["enabled"] and not st["token_configured"]


def test_toggle_starts_and_stops_the_service_and_never_leaks(client, dummy, monkeypatch):
    monkeypatch.setenv("MIFAL_TELEGRAM_BOT_TOKEN", "SECRET-TOKEN")
    monkeypatch.setenv("MIFAL_TELEGRAM_ALLOWED_IDS", "5,6")

    async def named(self):  # the Dummy's default name embeds its token; a real bot's comes from Telegram
        self.identity = "@my_bot"

    monkeypatch.setattr(Dummy, "check", named)
    _put(client, True)
    res = client.get("/api/chat/status")
    st = res.json()["services"][0]
    assert st["state"] == "running" and st["token_configured"] and st["allowed_count"] == 2
    assert "SECRET-TOKEN" not in res.text and "5,6" not in res.text
    assert dummy[0].started
    _put(client, False)
    assert dummy[0].stopped
    assert client.get("/api/chat/status").json()["services"][0]["state"] == "disabled"


def test_home_dotenv_supplies_the_token_and_env_wins(client, dummy, monkeypatch):
    monkeypatch.delenv("MIFAL_TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("MIFAL_TELEGRAM_ALLOWED_IDS", raising=False)
    hub = client.app.state.hub
    (hub.home.root / ".env").write_text("MIFAL_TELEGRAM_BOT_TOKEN=abc\nMIFAL_TELEGRAM_ALLOWED_IDS=1,2,3\n")
    _put(client, True)
    st = client.get("/api/chat/status").json()["services"][0]
    assert st["state"] == "running" and st["allowed_count"] == 3
    monkeypatch.setenv("MIFAL_TELEGRAM_ALLOWED_IDS", "9")
    assert client.get("/api/chat/status").json()["services"][0]["allowed_count"] == 1


def test_a_service_that_fails_to_start_reports_error(client, monkeypatch):
    def factory(env):
        raise RuntimeError("nope")

    monkeypatch.setitem(chat_base._REGISTRY, "telegram", factory)
    _put(client, True)
    st = client.get("/api/chat/status").json()["services"][0]
    assert st["state"] == "error" and "nope" in st["error"]


def test_a_failing_poll_is_reported_as_error_and_clears(client, dummy, monkeypatch):
    monkeypatch.setenv("MIFAL_TELEGRAM_BOT_TOKEN", "t")
    _put(client, True)
    dummy[0].last_error = "getUpdates: HTTP 429, retry after 32s"
    st = client.get("/api/chat/status").json()["services"][0]
    assert st["state"] == "error" and st["error"] == "getUpdates: HTTP 429, retry after 32s"
    dummy[0].last_error = None
    assert client.get("/api/chat/status").json()["services"][0]["state"] == "running"


def test_reload_rereads_the_env_and_reports_the_bot(client, dummy, monkeypatch):
    monkeypatch.delenv("MIFAL_TELEGRAM_BOT_TOKEN", raising=False)
    env = client.app.state.hub.home.root / ".env"
    env.write_text("MIFAL_TELEGRAM_BOT_TOKEN=old\n")
    _put(client, True)
    before = client.get("/api/settings").json()
    env.write_text("MIFAL_TELEGRAM_BOT_TOKEN=new\n")
    res = client.post("/api/chat/reload")
    assert res.status_code == 200, res.text
    st = res.json()["services"][0]
    assert st["state"] == "running" and st["bot_username"] == "@bot_new"
    assert len(dummy) == 2 and dummy[0].stopped and dummy[1].started
    assert "new" not in res.text.replace("@bot_new", "")
    assert client.get("/api/settings").json() == before  # no setting touched


def test_reload_reports_a_failed_check_and_a_disabled_service(client, dummy, monkeypatch):
    monkeypatch.setenv("MIFAL_TELEGRAM_BOT_TOKEN", "t")
    assert client.post("/api/chat/reload").json()["services"][0]["state"] == "disabled"
    _put(client, True)

    async def bad_check(self=None):
        raise RuntimeError("getMe: HTTP 429")

    monkeypatch.setattr(Dummy, "check", lambda self: bad_check())
    st = client.post("/api/chat/reload").json()["services"][0]
    assert st["state"] == "error" and "HTTP 429" in st["error"]


def _status(client):
    return client.get("/api/chat/status").json()["services"][0]


def _eventually(fn, timeout=3.0):
    import time

    deadline = time.monotonic() + timeout
    while not fn():
        if time.monotonic() > deadline:
            raise AssertionError("timed out")
        time.sleep(0.01)


def test_a_save_shows_the_bot_username_without_a_reload(client, dummy, monkeypatch):
    """The service checks itself once it starts (in the background), so Settings names the bot right away."""
    monkeypatch.setenv("MIFAL_TELEGRAM_BOT_TOKEN", "t")
    _put(client, True)
    _eventually(lambda: _status(client)["bot_username"] == "@bot_t")
    assert _status(client)["state"] == "running"


def test_a_rebuilt_service_still_rate_limited_is_an_error(client, dummy, monkeypatch):
    """A save during a 429 builds a new service: it waits out the block without a poll error of its own, and the
    badge must not say Connected meanwhile."""
    monkeypatch.setenv("MIFAL_TELEGRAM_BOT_TOKEN", "t")
    _put(client, True)
    dummy[0].blocked = 20
    st = _status(client)
    assert st["state"] == "error" and st["retry_after_s"] == 20 and "Rate limited" in st["error"]
    dummy[0].last_error = "getUpdates: HTTP 429, retry after 20s"
    assert _status(client)["error"] == "getUpdates: HTTP 429, retry after 20s"  # the real error wins
    dummy[0].blocked, dummy[0].last_error = None, None
    st = _status(client)
    assert st["state"] == "running" and st["error"] is None


def test_turning_the_service_off_cancels_its_startup_check(client, dummy, monkeypatch):
    started: list[bool] = []

    async def slow_check(self):
        started.append(True)
        await asyncio.sleep(3600)

    monkeypatch.setattr(Dummy, "check", slow_check)
    monkeypatch.setenv("MIFAL_TELEGRAM_BOT_TOKEN", "t")
    _put(client, True)
    _eventually(lambda: started == [True])
    chat = client.app.state.hub.chat
    task = chat._checks["telegram"]
    _put(client, False)
    _eventually(task.done)
    assert task.cancelled() and chat._checks == {} and _status(client)["state"] == "disabled"
