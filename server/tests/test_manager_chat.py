"""The manager's items on Telegram (#411): the analysis, one button per option with the recommended one starred, and a
Dismiss button; the buttons call the same code as the app's."""

from __future__ import annotations

from manager_helpers import decision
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

    monkeypatch.setitem(apply.ACTIONS, "resume", resume)
    key = waiting(ctx)
    env.push()
    return key, calls


def test_a_manager_item_is_pushed_with_its_options_and_dismiss(env, ctx, monkeypatch):
    key, _ = push_one(env, ctx, monkeypatch)
    (msg,) = env.fake.sent(ALLOWED)
    assert decision()["analysis"] in msg["text"]
    assert "1. ⭐ Resume the run: Continues at the failed step." in msg["text"] and "2. Send back" in msg["text"]
    assert [b["text"] for b in env.buttons(msg)] == ["⭐ Resume the run", "Send back", "🚫 Dismiss"]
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

    monkeypatch.setitem(apply.ACTIONS, "resume", refuse)
    reply = env.tap(env.data_of(env.fake.sent(ALLOWED)[0], "Resume"))
    assert "Not done: The run is active" in reply.text
    assert state_of(ctx.engine, key) == "waiting_owner"


def test_the_buttons_are_the_options_then_dismiss():
    item = AttentionItem(id="x", kind="manager", repo="r", repo_name="r", summary="s", action="manager_apply", link="/",
                         problem_key="k", options=[AttentionOption(index=0, label="A", action="resume")])
    assert [b.label for row in _buttons(item, None) for b in row] == ["A", "🚫 Dismiss"]
