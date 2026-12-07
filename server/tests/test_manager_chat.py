"""The manager's items on Telegram (#411): the analysis, one button per option with the recommended one starred, and a
Dismiss button; the buttons call the same code as the app's."""

from __future__ import annotations

from manager_helpers import decision, patch_action
from test_attention import ctx  # noqa: F401  (fixture)
from test_chat_notify import ALLOWED, env  # noqa: F401  (fixture)
from test_manager_agent import SONNET, state_of, switch_on, waiting

from mifal.chat.notify import _buttons
from mifal.runtime.manager import apply
from mifal.schemas import AttentionItem, AttentionOption


def push_one(env, ctx, monkeypatch, result="Resumed #1."):
    switch_on(ctx.project)
    calls = []

    async def resume(c, row, params, label):
        calls.append(row.ticket)
        return result

    patch_action(monkeypatch, "resume", resume)
    key = waiting(ctx)
    env.push()
    return key, calls


def test_a_manager_item_is_pushed_with_its_options_and_dismiss(env, ctx, monkeypatch):
    key, _ = push_one(env, ctx, monkeypatch)
    (msg,) = env.fake.sent(ALLOWED)
    assert decision()["analysis"] in msg["text"]
    assert "1. ⭐ Resume the run: Continues at the failed step." in msg["text"] and "2. Start again" in msg["text"]
    assert [b["text"] for b in env.buttons(msg)] == ["⭐ Resume the run", "Start again", "🚫 Dismiss"]
    assert all(len(b["callback_data"].encode()) <= 64 for b in env.buttons(msg))
    assert key not in msg["text"]


def test_the_option_button_applies_it(env, ctx, monkeypatch):
    key, calls = push_one(env, ctx, monkeypatch)
    reply = env.tap(env.data_of(env.fake.sent(ALLOWED)[0], "Resume"))
    assert calls == [1] and "Resumed #1." in reply.text
    assert state_of(ctx.engine, key) == "handling"
    assert "Nothing to do" in env.tap(env.data_of(env.fake.sent(ALLOWED)[0], "Resume")).text  # no longer waits


def test_the_dismiss_button_ignores_the_problem(env, ctx, monkeypatch):
    key, calls = push_one(env, ctx, monkeypatch)
    reply = env.tap(env.data_of(env.fake.sent(ALLOWED)[0], "Dismiss"))
    assert "Dismissed" in reply.text and calls == []
    assert state_of(ctx.engine, key) == "ignored"


def test_a_refused_option_says_why(env, ctx, monkeypatch):
    key, _ = push_one(env, ctx, monkeypatch)

    async def refuse(c, row, params, label):
        raise apply.ApplyError(409, "The run is active")

    patch_action(monkeypatch, "resume", refuse)
    reply = env.tap(env.data_of(env.fake.sent(ALLOWED)[0], "Resume"))
    assert "Not done: The run is active" in reply.text
    assert state_of(ctx.engine, key) == "open"  # the ticket has no run, which resume does not accept: it asks again (#495)


def test_the_buttons_are_the_options_then_dismiss():
    item = AttentionItem(id="x", kind="manager", repo="r", repo_name="r", summary="s", action="manager_apply", link="/",
                         problem_key="k", options=[AttentionOption(index=0, label="A", action="resume")])
    assert [b.label for row in _buttons(item, None) for b in row] == ["A", "🚫 Dismiss"]


# ---- one message for every automatic action (#414) -----------------------------------------------


def auto_action(ctx, key="c1", action="resume", undoable=True, text="Manager did: Resume the run. Resumed #1."):
    from datetime import datetime, timezone

    from mifal.runtime.manager import store

    return store.add_event(
        ctx.engine, "action", text, at=datetime(2026, 12, 5, 12, tzinfo=timezone.utc), problem_key=key, ticket=1,
        data={"auto": True, "action": action, "label": "Resume the run", "undo": {"undoable": undoable}},
    )


def test_an_auto_action_sends_one_message_with_undo(env, ctx):
    switch_on(ctx.project)
    event_id = auto_action(ctx)
    env.push()
    env.push()  # a second pass tells nothing new
    (msg,) = env.fake.sent(ALLOWED)
    assert "🧭 Manager did: Resume the run. Resumed #1." in msg["text"]
    assert [b["text"] for b in env.buttons(msg)] == ["↩️ Undo"]
    data = env.buttons(msg)[0]["callback_data"]
    assert data == f"mu:test:{event_id}" and len(data.encode()) <= 64


def test_an_action_that_cannot_be_undone_has_no_button(env, ctx):
    switch_on(ctx.project)
    auto_action(ctx, undoable=False)
    env.push()
    (msg,) = env.fake.sent(ALLOWED)
    assert env.buttons(msg) == []


def test_the_same_cause_and_action_is_told_once(env, ctx):
    switch_on(ctx.project)
    auto_action(ctx, key="c1")
    env.push()
    auto_action(ctx, key="c1")  # the retry of the same cause: not news
    env.push()
    assert len(env.fake.sent(ALLOWED)) == 1
    auto_action(ctx, key="c1", action="send_back")  # another action on it, and another cause: told
    auto_action(ctx, key="c2")
    env.push()
    assert len(env.fake.sent(ALLOWED)) == 3


def test_what_was_there_when_the_pushes_started_is_not_news_and_a_restart_repeats_nothing(env, ctx):
    from mifal.chat.notify import ACTIONS_KEY
    from mifal.home import home_engine
    from mifal.settings import set_setting

    switch_on(ctx.project)
    set_setting(home_engine(env.hub.home), ACTIONS_KEY, None)  # as on the first start with this feature
    auto_action(ctx, key="old")
    env.push()
    assert env.fake.sent() == []
    auto_action(ctx, key="new")
    env.push()
    assert len(env.fake.sent(ALLOWED)) == 1
    env.push()  # the stored mark, not memory, says what was told
    assert len(env.fake.sent(ALLOWED)) == 1


def test_the_switch_for_failures_silences_it(env, ctx):
    switch_on(ctx.project)
    env.settings(notify_run_failed=False)
    auto_action(ctx)
    env.push()
    assert env.fake.sent() == []
    env.settings(notify_run_failed=True)
    env.push()  # told nothing later either: it passed
    assert env.fake.sent() == []


def test_the_undo_button_takes_the_action_back(env, ctx, monkeypatch):
    switch_on(ctx.project)
    event_id = auto_action(ctx)
    env.push()
    calls = []

    async def undo(c, eid):
        calls.append(eid)
        return "Cancelled run 2."

    monkeypatch.setattr(apply, "undo_event", undo)
    reply = env.tap(env.data_of(env.fake.sent(ALLOWED)[0], "Undo"))
    assert calls == [event_id] and "Cancelled run 2." in reply.text


def test_a_refused_undo_says_why_and_a_bad_button_is_handled(env, ctx, monkeypatch):
    switch_on(ctx.project)
    auto_action(ctx)
    env.push()

    async def refuse(c, eid):
        raise apply.ApplyError(409, "This was undone already")

    monkeypatch.setattr(apply, "undo_event", refuse)
    assert "Not done: This was undone already" in env.tap(env.data_of(env.fake.sent(ALLOWED)[0], "Undo")).text
    assert "Nothing to do" in env.tap("mu:test:notanumber").text
