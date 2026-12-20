"""Telegram captures ideas: /idea, the 💡 button, voice and photo (docs/ideas.md, "Capture channels")."""

from __future__ import annotations

import pytest
from api_helpers import R
from test_api_integration import live  # noqa: F401  (fixture)

from mifal import ideas
from mifal.chat.base import IncomingMessage, Reply

ALLOWED = "111"


@pytest.fixture
def chat(live, monkeypatch):
    monkeypatch.setenv("MIFAL_TELEGRAM_ALLOWED_IDS", ALLOWED)
    controller = live.app.state.hub.chat.controller
    downloads: list[tuple[str, str, int]] = []

    async def download(service, file_id, max_bytes):
        downloads.append((service, file_id, max_bytes))
        if file_id == "broken":
            raise RuntimeError("boom")
        return b"bytes-of-" + file_id.encode(), "image/jpeg" if file_id.startswith("p") else "audio/ogg"

    controller.download = download

    def send(msg: IncomingMessage):
        return live.portal.call(controller.handle, msg)

    def say(text: str, user: str = ALLOWED):
        return send(IncomingMessage("telegram", "c1", user, text))

    def tap(data: str):
        return send(IncomingMessage("telegram", "c1", ALLOWED, "", callback=data, message_id=1))

    def media(kind: str, file_id: str, text: str = "", **kw):
        return send(IncomingMessage("telegram", "c1", ALLOWED, text, media=kind, file_id=file_id, **kw))

    say.tap, say.media, say.downloads = tap, media, downloads
    return say


def _ideas(live) -> list[dict]:
    return live.get(f"{R}/ideas").json()["ideas"]


def test_idea_command_saves_with_the_telegram_source(live, chat):
    reply = chat("/idea let the board show a dark mode")
    assert reply.startswith("💡 Saved idea #1: let the board show a dark mode")
    [idea] = _ideas(live)
    assert idea["source_kind"] == "telegram"
    detail = live.get(f"{R}/ideas/{idea['id']}").json()
    assert detail["source_detail"] == "message" and detail["notes"][0]["text"] == "let the board show a dark mode"


def test_idea_alone_arms_the_next_message_only(live, chat):
    assert "next message" in chat("/idea")
    assert chat("one more thought").startswith("💡 Saved idea #1")
    again = chat("plain text")
    assert isinstance(again, Reply) and "didn't understand" in again.text  # the flag is spent
    assert len(_ideas(live)) == 1


def test_the_menu_button_arms_the_next_message(live, chat):
    menu = chat("/start")
    assert "id" in [b.data for row in menu.buttons for b in row]
    assert "Idea" in chat.tap("id").text
    assert chat("from the button").startswith("💡 Saved idea #1")


def test_another_button_cancels_the_armed_idea(live, chat):
    chat.tap("id")
    chat.tap("m")
    reply = chat("not an idea now")
    assert isinstance(reply, Reply)
    assert _ideas(live) == []


def test_unauthorised_users_save_nothing(live, chat):
    assert chat("/idea sneaky", user="999").startswith("Not authorized")
    assert all(i["title"] != "sneaky" for i in _ideas(live))


def test_voice_is_saved_with_its_audio(live, chat):
    reply = chat.media("voice", "v1", duration=12)
    assert "Saved idea #1" in reply and "audio is attached" in reply
    assert chat.downloads == [("telegram", "v1", ideas.MAX_FILE_BYTES)]
    detail = live.get(f"{R}/ideas/1").json()
    assert detail["title"] == "Voice note (12 s)" and detail["source_detail"] == "voice note"
    assert [f["mime"] for f in detail["files"]] == ["audio/ogg"]


def test_photo_uses_the_caption_and_attaches_the_image(live, chat):
    reply = chat.media("photo", "p1", "a sketch of the board")
    assert "Saved idea #1: a sketch of the board" in reply
    detail = live.get(f"{R}/ideas/1").json()
    assert detail["source_detail"] == "photo"
    assert [(f["name"], f["is_image"]) for f in detail["files"]] == [("photo.jpg", True)]
    assert chat.media("photo", "p2").count("Photo") >= 1


def test_a_failed_download_keeps_the_idea(live, chat):
    reply = chat.media("photo", "broken")
    assert reply == "💡 Saved idea #1, but the file could not be attached."
    assert live.get(f"{R}/ideas/1").json()["files"] == []


def test_an_oversize_file_is_not_downloaded(live, chat):
    reply = chat.media("voice", "v1", file_size=ideas.MAX_FILE_BYTES + 1)
    assert "Saved idea #1" in reply and "limit" in reply
    assert chat.downloads == []


def test_no_repo_chosen_gives_a_hint(live, chat, monkeypatch):
    controller = live.app.state.hub.chat.controller
    monkeypatch.setattr(controller, "_selected_id", lambda msg: None)
    assert chat.media("voice", "v1") == "Choose a repo first: /repos"
    assert _ideas(live) == []
