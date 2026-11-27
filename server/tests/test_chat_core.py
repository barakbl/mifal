"""ChatController: authorisation, repo selection, status, new, retry (fake GitHub, real hub)."""

from __future__ import annotations

import pytest
from api_helpers import R, ctx_of
from test_api_integration import live, wait_for  # noqa: F401  (fixture)

from mifal.chat.base import IncomingMessage, Reply
from mifal.chat.core import HELP

ALLOWED = "111"


@pytest.fixture
def chat(live, monkeypatch):
    monkeypatch.setenv("MIFAL_TELEGRAM_ALLOWED_IDS", f"{ALLOWED}, 222")
    hub = live.app.state.hub

    def say(text: str, user: str = ALLOWED) -> str | None:
        msg = IncomingMessage("telegram", "c1", user, text)
        return live.portal.call(hub.chat.controller.handle, msg)

    def tap(data: str, user: str = ALLOWED):
        msg = IncomingMessage("telegram", "c1", user, "", callback=data, message_id=1)
        return live.portal.call(hub.chat.controller.handle, msg)

    say.tap = tap
    return say


def test_unlisted_user_is_rejected_without_side_effects(live, chat):
    before = live.get(f"{R}/runs").json()
    reply = chat("/new sneaky task", user="999")
    assert reply and "Not authorized" in reply and "999" in reply
    assert live.get(f"{R}/runs").json() == before
    assert chat("/repos", user="999").startswith("Not authorized")


def test_empty_allow_list_denies_everyone(live, chat, monkeypatch):
    monkeypatch.setenv("MIFAL_TELEGRAM_ALLOWED_IDS", "")
    assert chat("/help").startswith("Not authorized")


def test_unknown_text_gets_help(chat):
    assert chat("hello there") == HELP
    assert chat("/help@mybot") == HELP


def test_repos_and_repo_selection_persist(live, chat):
    out = chat("/repos")
    assert "test" in out
    assert chat("/repo nope")  # unknown id: a message, not an exception
    assert "nope" not in (chat("/repos") or "").split("->")[0]
    assert chat("/repo test").startswith("Working on test")
    assert "-> test" in chat("/repos")
    # a second user has their own selection (auto-selected here: one repo)
    assert "test" in chat("/status", user="222")


def test_status_lists_counts_and_one_issue(live, chat):
    chat("/repo test")
    live.post(f"{R}/sync")
    out = chat("/status")
    assert out.startswith("test") and "Backlog 2" in out
    assert "no runs" in chat("/status 3")
    assert "not an issue number" in chat("/status abc")


def test_new_creates_and_starts_the_issue(live, chat):
    chat("/repo test")
    reply = chat("/new Add dark mode\nplease and thanks")
    assert reply.startswith("Created #")
    number = int(reply.split("#")[1].split()[0])
    wait_for(lambda: live.get(f"{R}/runs?ticket={number}").json())
    assert chat("/new") .startswith("Usage")


def test_new_without_a_chosen_repo_asks_for_one(live, chat, monkeypatch):
    hub = live.app.state.hub
    monkeypatch.setattr(hub, "ids", lambda: ["test", "other"])
    assert "No repo chosen" in chat("/new something")


def test_retry_failed_run_and_errors(live, chat):
    chat("/repo test")
    assert "no runs" in chat("/retry 3").lower() or "has no" in chat("/retry 3").lower()
    assert chat("/retry").startswith("Usage")
    assert chat("/retry 3 bogus").startswith("Usage")
    # a succeeded run cannot be retried
    live.post(f"{R}/issues/3/move", json={"to": "ready", "workflow": "default"})
    live.post(f"{R}/sync")
    wait_for(lambda: any(r["status"] == "succeeded" for r in live.get(f"{R}/runs?ticket=3").json()))
    assert "only failed or cancelled" in chat("/retry 3")
    assert "succeeded" in chat("/status 3")


def _data(reply: Reply) -> list[str]:
    return [b.data for row in reply.buttons for b in row]


def test_start_shows_the_main_menu_buttons(chat):
    reply = chat("/start")
    assert isinstance(reply, Reply) and reply.text.startswith("🏭 mifal")
    assert {"r", "w", "s", "n", "h"} <= set(_data(reply))
    assert _data(chat.tap("m")) == _data(reply)


def test_every_sub_screen_has_an_exit_button(live, chat):
    chat("/repo test")
    live.post(f"{R}/sync")
    for data in ("r", "w", "s", "n", "h", "t:1", "t:3", "w:0", "s:0"):
        reply = chat.tap(data)
        assert isinstance(reply, Reply), data
        assert "m" in _data(reply), data
        assert all(len(d.encode()) <= 64 for d in _data(reply))


def test_workflows_screen_has_a_button_per_workflow(live, chat):
    chat("/repo test")
    live.post(f"{R}/sync")
    reply = chat.tap("w")
    wf = [d for d in _data(reply) if d.startswith("w:")]
    assert wf == ["w:0"]
    assert "Backlog 2" in chat.tap("w:0").text


def test_repo_button_selects_the_repo_and_shows_the_menu(chat):
    reply = chat.tap("r")
    assert "r:0" in _data(reply)
    picked = chat.tap("r:0")
    assert "Working on test" in picked.text
    assert "no repo chosen" not in picked.text


def test_stale_button_falls_back_to_the_main_menu(chat):
    assert _data(chat.tap("zzz")) == _data(chat("/start"))


def test_unauthorised_tap_is_rejected(chat):
    assert chat.tap("m", user="999").startswith("Not authorized")


def test_retry_buttons_run_the_action(live, chat):
    chat("/repo test")
    reply = chat.tap("a:3:r")
    assert isinstance(reply, Reply) and "m" in _data(reply) and "has no" in reply.text.lower()
