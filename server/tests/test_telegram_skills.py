"""Telegram skill sessions (#140): menu, start, turns, inline answers, End, expiry, Create ticket, access, usage."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest
from api_helpers import ctx_of, R, set_features
from engine_stubs import wait_for_sync
from sqlmodel import Session, select
from test_api_integration import live  # noqa: F401  (fixture)
from test_skill_runner import WRITE, _add_skill, _home, _spy, _toggle, _usage

from mifal.chat import skill_session
from mifal.chat.base import IncomingMessage, Reply
from mifal.db import ChatSessionRow, IssueRow, SkillRuleRow, utcnow
from mifal.home import home_engine, load_global_settings, save_global_settings

ALLOWED = "111"


@pytest.fixture
def chat(live, monkeypatch):
    monkeypatch.setenv("MIFAL_TELEGRAM_ALLOWED_IDS", f"{ALLOWED}, 222")
    hub = live.app.state.hub
    controller = hub.chat.controller

    def say(text: str, user: str = ALLOWED):
        return live.portal.call(controller.handle, IncomingMessage("telegram", "c1", user, text))

    def tap(data: str, user: str = ALLOWED):
        return live.portal.call(controller.handle, IncomingMessage("telegram", "c1", user, "", callback=data, message_id=1))

    say.tap = tap
    say.typing = []

    async def typing(service, chat_id):
        say.typing.append((service, chat_id))

    controller.typing = typing
    say("/repo test")
    return say


def _on(live, **fields):
    home = _home(live)
    set_features(home, **{"skill_buttons": True, "telegram_skills": True, **fields})


def _setup(live, **kw):
    _add_skill(live, on="global", **kw)
    _on(live)


def _data(reply):
    return [b.data for row in reply.buttons for b in row]


def _rows(live):
    with Session(home_engine(_home(live))) as s:
        return list(s.exec(select(ChatSessionRow)).all())


def _idx(chat) -> str:
    """The button index of the `tidy` skill (the seeded Grill me is active too)."""
    listing = chat.tap("z")
    for row in listing.buttons:
        for b in row:
            if "Tidy" in b.label:
                return b.data.split(":")[1]
    raise AssertionError(listing.text)


def _begin(chat, target="0"):
    return chat.tap(f"z:{_idx(chat)}:{target}")


def test_menu_has_skills_only_with_the_toggle(live, chat):
    assert "z" not in _data(chat("/menu"))
    _add_skill(live, on="global")
    assert "z" not in _data(chat("/menu"))  # skill_buttons alone is not enough
    _on(live)
    assert "z" in _data(chat("/menu"))
    _on(live, telegram_skills=False)
    assert "z" not in _data(chat("/menu"))
    assert "Fake" not in str(chat.tap("z"))  # a stale button: just the menu
    assert not _rows(live)


def test_skills_list_shows_label_and_purpose_then_what_to_work_on(live, chat):
    _setup(live, purpose="Keeps things tidy")
    listing = chat.tap("z")
    i = _idx(chat)
    assert "Tidy" in listing.text and "Keeps things tidy" in listing.text and f"z:{i}" in _data(listing)
    pick = chat.tap(f"z:{i}")
    assert "What do you want to work on?" in pick.text and f"z:{i}:0" in _data(pick)
    started = chat.tap(f"z:{i}:0")
    assert "Send your first message" in started.text and _data(started) == ["ze"]
    [row] = _rows(live)
    assert (row.service, row.user_id, row.skill_id, row.skill_version, row.repo, row.issue) == ("telegram", ALLOWED, "tidy", 1, "test", None)


def test_no_active_skill_says_so(live, chat):
    _on(live)
    with Session(home_engine(_home(live))) as s:
        for r in s.exec(select(SkillRuleRow)).all():
            s.delete(r)  # the seeded Grill me rule
        s.commit()
    assert "No skill is active" in chat.tap("z").text


def test_a_turn_runs_the_skill_read_only_and_stores_the_history(live, chat):
    _setup(live)
    spy = _spy(live)
    _begin(chat)
    reply = chat("what is in this repo?")
    assert isinstance(reply, Reply) and reply.plain and "Fake skill reply" in reply.text and "[skill tidy]" in reply.text
    assert _data(reply) == ["zt", "ze"]
    req = spy.requests[0]
    assert "Skill" in req.tools and not WRITE & set(req.tools)
    assert "skill-scratch" in str(req.cwd) and ctx_of(live).project.root in req.read_dirs
    assert "what is in this repo?" in req.prompt
    assert chat.typing  # the typing indicator was shown
    [row] = _rows(live)
    assert row.messages.count('"role"') == 2
    # the second turn is a resume: the history is in the prompt
    chat("and the tests?")
    assert "what is in this repo?" in spy.requests[1].prompt and "and the tests?" in spy.requests[1].prompt


def test_history_is_capped_and_secrets_are_redacted(live, chat):
    _setup(live)
    _begin(chat)
    secret = "sk-ant-api03-" + "A" * 40
    chat(f"my key is {secret}")
    [row] = _rows(live)
    assert secret not in row.messages
    for i in range(20):
        chat(f"message {i}")
    session = skill_session.get(_home(live), "telegram", ALLOWED)
    assert len(session.messages) == skill_session.MAX_MESSAGES


def test_questions_become_buttons_and_a_tap_is_the_next_turn(live, chat):
    _setup(live)
    spy = _spy(live)
    _begin(chat)
    reply = chat("[fake:questions] help me")
    assert "zq:0:0" in _data(reply) and "zq:0:1" in _data(reply)
    answer = chat.tap("zq:0:1")
    assert isinstance(answer, Reply)
    assert "Which scope? → Large" in spy.requests[-1].prompt
    assert "Which scope?" in chat.tap("zq:0:1").text  # the fake asks again only when the prompt says so


def test_a_message_during_a_turn_is_refused(live, chat):
    _setup(live)
    _begin(chat)
    lock = skill_session.lock_for("telegram", ALLOWED)
    live.portal.call(lock.acquire)
    try:
        assert chat("hello") == "Still working on your last message."
    finally:
        lock.release()


def test_a_failing_turn_keeps_the_session(live, chat):
    _setup(live)
    _begin(chat)
    reply = chat("[fake:fail] go")
    assert "could not answer" in reply.text
    assert len(_rows(live)) == 1
    assert "Fake skill reply" in chat("try again").text


def test_end_deletes_the_session_and_text_gets_the_menu(live, chat):
    _setup(live)
    spy = _spy(live)
    _begin(chat)
    ended = chat.tap("ze")
    assert "session ended" in ended.text and not _rows(live)
    after = chat("hello")
    assert "didn't understand" in after.text and not spy.requests


def test_idle_sessions_expire_on_the_next_access(live, chat):
    _setup(live)
    spy = _spy(live)
    _begin(chat)
    with Session(home_engine(_home(live))) as s:
        row = s.exec(select(ChatSessionRow)).one()
        row.last_active_at = utcnow() - timedelta(hours=25)
        s.add(row)
        s.commit()
    assert "didn't understand" in chat("still there?").text
    assert not spy.requests and not _rows(live)


def _first_issue(live):
    """Sync, then wait (with a deadline) until the sync has loaded an issue; the sync finishes in the background."""
    live.post(f"{R}/sync")

    def load():
        with Session(ctx_of(live).engine) as s:
            row = s.exec(select(IssueRow).order_by(IssueRow.number)).first()
            return SimpleNamespace(number=row.number, title=row.title) if row else None

    return wait_for_sync(load, describe=lambda: "no issue loaded by /sync")


def test_starting_a_second_session_replaces_the_first(live, chat):
    _setup(live)
    _begin(chat)
    _begin(chat)
    assert len(_rows(live)) == 1


def test_a_session_on_a_task_carries_the_task(live, chat):
    _setup(live)
    spy = _spy(live)
    issue = _first_issue(live)
    started = chat.tap(f"z:{_idx(chat)}:{issue.number}")
    assert f"#{issue.number}" in started.text
    chat("explain")
    assert issue.title in spy.requests[0].prompt
    unknown = chat.tap(f"z:{_idx(chat)}:9999")
    assert "not a known task" in unknown.text


def test_the_task_screen_offers_skills(live, chat):
    _setup(live)
    issue = _first_issue(live)
    assert f"z:*:{issue.number}" in _data(chat.tap(f"t:{issue.number}"))
    pick = chat.tap(f"z:*:{issue.number}")
    assert f"z:{_idx(chat)}:{issue.number}" in _data(pick)


def test_create_ticket_drafts_then_creates_only_after_confirming(live, chat):
    _setup(live)
    _begin(chat)
    chat("we should add a dark mode")
    before = live.get(f"{R}/issues").json() if live.get(f"{R}/issues").status_code == 200 else None
    draft = chat.tap("zt")
    assert "Fake drafted ticket" in draft.text and _data(draft) == ["zy", "zn"]
    assert live.portal.call(lambda: skill_session.get(_home(live), "telegram", ALLOWED)).draft["title"] == "Fake drafted ticket"
    cancelled = chat.tap("zn")
    assert "no ticket was created" in cancelled.text
    assert chat.tap("zy").text.startswith("There is no draft")
    chat.tap("zt")
    done = chat.tap("zy")
    assert done.text.startswith("Created #") and "not started" in done.text and _data(done) == ["zt", "ze"]
    assert len(_rows(live)) == 1  # the session goes on
    assert before is None or live.get(f"{R}/issues").json() != before


def test_create_ticket_needs_a_conversation(live, chat):
    _setup(live)
    _begin(chat)
    assert "Nothing to draft" in chat.tap("zt").text


def test_a_skill_turned_off_mid_session_ends_it_with_a_note(live, chat):
    _setup(live)
    spy = _spy(live)
    _begin(chat)
    chat("first")
    with Session(home_engine(_home(live))) as s:
        for r in s.exec(select(SkillRuleRow)).all():
            r.state = "off"
            s.add(r)
        s.commit()
    n = len(spy.requests)
    reply = chat("second")
    assert "turned off" in reply.text and not _rows(live)
    assert len(spy.requests) == n


def test_the_toggle_turned_off_mid_session_ends_it(live, chat):
    _setup(live)
    _begin(chat)
    _on(live, telegram_skills=False)
    assert "turned off" in chat("hello").text and not _rows(live)


def test_non_allow_listed_users_are_refused(live, chat):
    _setup(live)
    spy = _spy(live)
    assert "Not authorized" in chat("hello", user="999")
    assert "Not authorized" in chat.tap("z", user="999")
    assert "Not authorized" in chat.tap("z:1:0", user="999")
    assert "Not authorized" in chat.tap("zt", user="999")
    assert not _rows(live) and not spy.requests


def test_sessions_are_per_user(live, chat):
    _setup(live)
    _begin(chat)
    chat.tap(f"z:{_idx(chat)}:0", user="222")
    assert len(_rows(live)) == 2
    chat.tap("ze", user="222")
    assert [r.user_id for r in _rows(live)] == [ALLOWED]


def test_every_turn_writes_a_telegram_usage_row(live, chat):
    _setup(live)
    _begin(chat)
    chat("one")
    chat("two")
    chat.tap("zt")
    rows = _usage(live)
    assert len(rows) == 3 and {r.chat_type for r in rows} == {"telegram"}
    assert {(r.skill_id, r.version, r.repo) for r in rows} == {("tidy", 1, "test")}


def test_the_menu_names_the_skill_by_its_label(live, chat):
    _setup(live)
    _begin(chat)
    text = chat("/menu").text
    assert "A skill session is open (Tidy" in text and "(tidy)" not in text


def test_starting_a_skill_says_it_replaced_the_open_session(live, chat):
    _setup(live)
    first = _begin(chat)
    assert "Replaced" not in first.text
    assert "Replaced your open session (Tidy" in _begin(chat).text


def test_a_failed_create_keeps_the_draft_and_the_session_buttons(live, chat, monkeypatch):
    from mifal.api import workflow_routes
    from mifal.runtime.ports import GitHubError

    _setup(live)
    _begin(chat)
    chat("we should add a dark mode")
    chat.tap("zt")
    real = workflow_routes.create_ticket

    async def boom(*a, **k):
        raise GitHubError("rate limited")

    monkeypatch.setattr(workflow_routes, "create_ticket", boom)
    failed = chat.tap("zy")
    assert "rate limited" in failed.text and "Tap Create ticket to retry" in failed.text
    assert _data(failed) == ["zt", "ze"]
    assert live.portal.call(lambda: skill_session.get(_home(live), "telegram", ALLOWED)).draft["title"]
    monkeypatch.setattr(workflow_routes, "create_ticket", real)
    assert chat.tap("zy").text.startswith("Created #")


def test_an_http_failure_on_create_keeps_the_draft_and_the_session_buttons(live, chat, monkeypatch):
    from fastapi import HTTPException

    from mifal.api import workflow_routes

    _setup(live)
    _begin(chat)
    chat("we should add a dark mode")
    chat.tap("zt")

    async def off(*a, **k):
        raise HTTPException(503, "the runtime is off")

    monkeypatch.setattr(workflow_routes, "create_ticket", off)
    failed = chat.tap("zy")
    assert "the runtime is off" in failed.text and "Tap Create ticket to retry" in failed.text
    assert _data(failed) == ["zt", "ze"]
    assert live.portal.call(lambda: skill_session.get(_home(live), "telegram", ALLOWED)).draft["title"]


def test_an_expired_session_is_announced_once(live, chat):
    _setup(live)
    _begin(chat)
    with Session(home_engine(_home(live))) as s:
        row = s.exec(select(ChatSessionRow)).one()
        row.last_active_at = utcnow() - timedelta(hours=25)
        s.add(row)
        s.commit()
    assert "Your skill session expired after 24 hours idle." in chat("still there?").text
    assert "expired" not in chat("again").text


def test_another_users_read_does_not_erase_an_expired_note(live, chat):
    _setup(live)
    _begin(chat)
    with Session(home_engine(_home(live))) as s:
        row = s.exec(select(ChatSessionRow)).one()
        row.last_active_at = utcnow() - timedelta(hours=25)
        s.add(row)
        s.commit()
    assert live.portal.call(lambda: skill_session.get(_home(live), "telegram", "222")) is None
    assert "expired" in chat("still there?").text
