"""Telegram pushes for the attention list (#241): one message per item with buttons, once, edited when handled,
switches, burst, and the buttons doing what the app's buttons do. A fake transport; nothing touches ~/.mifal."""

from __future__ import annotations

import pytest
from api_helpers import step
from test_attention import ago, ctx, issue, merge_on, review_step, run  # noqa: F401  (ctx is a fixture)

from mifal import merge_manager as mm
from mifal.chat.base import IncomingMessage, Reply
from mifal.chat.manager import ChatManager
from mifal.chat.notify import BURST_MAX, HANDLED, MAX_ANSWER, STORE_KEY
from mifal.chat.telegram import TelegramError, TelegramService
from mifal.home import home_engine
from mifal.schemas import PlannerQuestion, QuestionOption, StepReview
from mifal.settings import get_setting

ALLOWED = "111"
OTHER = "222"


class Fake:
    """A Telegram transport that records every call and gives out message ids."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.next_id = 100
        self.fail_send_for: set[str] = set()
        self.edit_error: str | None = None

    def __call__(self, method, params, timeout):
        self.calls.append((method, dict(params)))
        if method == "sendMessage":
            if str(params["chat_id"]) in self.fail_send_for:
                raise TelegramError("sendMessage: HTTP 500")
            self.next_id += 1
            return {"message_id": self.next_id}
        if method == "editMessageText" and self.edit_error:
            raise TelegramError(f"editMessageText: {self.edit_error}")
        return {}

    def sent(self, chat: str | None = None) -> list[dict]:
        return [p for m, p in self.calls if m == "sendMessage" and (chat is None or str(p["chat_id"]) == chat)]

    def edits(self) -> list[dict]:
        return [p for m, p in self.calls if m == "editMessageText"]


class Env:
    def __init__(self, client, fake: Fake, hub, svc: TelegramService) -> None:
        self.client, self.fake, self.hub, self.svc = client, fake, hub, svc

    def push(self) -> None:
        self.client.portal.call(self.hub.chat.on_attention, self.hub.attention())

    def tap(self, data: str, user: str = ALLOWED):
        msg = IncomingMessage("telegram", user, user, "", callback=data, message_id=7)
        return self.client.portal.call(self.hub.chat.controller.handle, msg)

    def say(self, text: str, user: str = ALLOWED):
        return self.client.portal.call(self.hub.chat.controller.handle, IncomingMessage("telegram", user, user, text))

    def buttons(self, params: dict) -> list[dict]:
        return [b for row in params["reply_markup"]["inline_keyboard"] for b in row]

    def data_of(self, params: dict, label: str) -> str:
        return next(b["callback_data"] for b in self.buttons(params) if label in b["text"])

    def store(self) -> dict:
        return get_setting(home_engine(self.hub.home), STORE_KEY)

    def settings(self, **chat) -> None:
        body = self.client.get("/api/settings").json()
        body["chat"] = {"telegram_enabled": False, **chat}  # off: the save must not start a real bot
        assert self.client.put("/api/settings", json=body).status_code == 200
        self.hub.chat._running["telegram"] = self.svc  # the save restarted the manager's services


@pytest.fixture
def env(client, ctx, monkeypatch):  # noqa: F811
    monkeypatch.setenv("MIFAL_TELEGRAM_ALLOWED_IDS", f"{ALLOWED}, {OTHER}")
    hub = client.app.state.hub
    fake = Fake()
    svc = TelegramService("token", transport=fake)
    hub.chat._running["telegram"] = svc
    e = Env(client, fake, hub, svc)
    e.push()  # the baseline: what waits now is not news
    assert fake.sent() == []
    return e


def _question(ctx, number=5, seq=1, questions=("Which db?",), title="Add search"):  # noqa: F811
    issue(ctx, number, title=title)
    st = step(1, "n1", "Review plan", "review", status="waiting",
              review=StepReview(kind="questions", questions=list(questions)))
    run(ctx, number, seq, "waiting", steps=[st], waiting_step=st.id, waiting_since=ago(3))


# ---- each kind, with its buttons, once, to every allowed chat -------------------------------------


def test_question_is_pushed_once_to_every_allowed_chat(env, ctx):
    _question(ctx, questions=("Which db?", "Which port?"))
    env.push()
    env.push()  # a second pass: nothing new
    assert sorted(p["chat_id"] for p in env.fake.sent()) == [ALLOWED, OTHER]
    msg = env.fake.sent(ALLOWED)[0]
    assert "#5 Add search" in msg["text"] and "1. Which db?" in msg["text"] and "2. Which port?" in msg["text"]
    assert [b["text"] for b in env.buttons(msg)] == ["✍️ Answer"]
    assert env.data_of(msg, "Answer").startswith("i:") and len(env.data_of(msg, "Answer").encode()) <= 64


def test_environment_has_retry_and_answer(env, ctx):
    issue(ctx, 6)
    st = step(1, "n1", "Environment problem", "review", status="waiting",
              review=StepReview(kind="environment", diagnosis_md="No node installed", target="x"))
    run(ctx, 6, 1, "waiting", steps=[st], waiting_step=st.id, waiting_since=ago(2))
    env.push()
    msg = env.fake.sent(ALLOWED)[0]
    assert "No node installed" in msg["text"]
    assert [b["text"] for b in env.buttons(msg)] == ["🔁 Retry", "✍️ Answer"]


def test_failed_run_names_the_step_and_reason(env, ctx):
    issue(ctx, 7, title="Broken")
    bad = step(1, "n1", "Coder", "agent", status="failed")
    run(ctx, 7, 1, "failed", finished=ago(1), error="step_error", steps=[bad])
    env.push()
    msg = env.fake.sent(ALLOWED)[0]
    assert "Failed at: Coder" in msg["text"] and "#7 Broken" in msg["text"]
    assert [b["text"] for b in env.buttons(msg)] == ["🔁 Retry"]


def test_merge_failed_has_retry_merge(env, ctx, monkeypatch):
    merge_on(monkeypatch)
    issue(ctx, 14)
    run(ctx, 14, 1, "succeeded", finished=ago(30), pr=42)
    mm.remember_outcomes(ctx.engine, [mm.MergeOutcome(number=14, pr=42, outcome="merge_failed", detail="boom")])
    mm.write_stage(ctx.engine, 14, {"status": "failed", "pr": 42, "head": "h1", "n": 2, "run_seq": 1,
                                    "detail": "boom", "summary": "Tests failed on the merge",
                                    "finished_at": ago(10)})
    env.push()
    msg = env.fake.sent(ALLOWED)[0]
    assert "Tests failed on the merge" in msg["text"]
    assert [b["text"] for b in env.buttons(msg)] == ["🔗 Retry merge"]


def _red_main(ctx) -> str:
    """A settled red `main` in the repo's base-health snapshot (the attention list reads only this)."""
    from mifal import base_health

    from mifal.github.fake import FakeGitHub
    from mifal.runtime.ports import GhCheck

    hub = FakeGitHub()
    object.__setattr__(ctx.runtime.ports, "github", hub)
    sha = hub.get_ref_sha("main")
    hub.set_checks(sha, [GhCheck(name="test", state="failure", url="https://github.com/a/b/actions/runs/77/job/1")])
    health = base_health.BaseHealth(sha=sha, short_sha=sha[:7], branch="main", state="red", paused=True, settled=True,
                                    checks_failed=["test"], failed_tests=["tests/test_x.py::test_race"])
    mm.set_setting(ctx.engine, base_health.STATE_KEY, {"snapshot": health.model_dump(), "commits": {}})
    return sha


def test_red_main_is_pushed_once_with_its_two_buttons(env, ctx):
    sha = _red_main(ctx)
    env.push()
    env.push()  # a second pass: nothing more
    assert len(env.fake.sent(ALLOWED)) == 1
    msg = env.fake.sent(ALLOWED)[0]
    assert f"main is red at {sha[:7]}: tests/test_x.py::test_race; merging is paused" in msg["text"]
    assert "#None" not in msg["text"]
    assert [b["text"] for b in env.buttons(msg)] == ["🔁 Re-run failed jobs", "➡️ Merge anyway"]


def test_red_main_buttons_do_what_the_board_does(env, ctx):
    from mifal import base_health

    sha = _red_main(ctx)
    env.push()
    msg = env.fake.sent(ALLOWED)[0]
    reply = env.tap(env.data_of(msg, "Re-run"))
    assert "Re-running the failed jobs" in reply.text and ctx.runtime.ports.github._state.reruns == [77]
    reply = env.tap(env.data_of(msg, "Merge anyway"))
    assert "Merging goes on" in reply.text
    assert base_health.snapshot(ctx.engine).overridden is True and base_health.snapshot(ctx.engine).sha == sha


def test_the_red_main_switch_turns_the_push_off(env, ctx):
    env.settings(telegram_enabled=False, notify_base_red=False)
    _red_main(ctx)
    env.push()
    assert env.fake.sent() == []


def test_needs_review_shows_risk_and_links_to_the_pr(env, ctx):
    issue(ctx, 12, title="Dark mode")
    run(ctx, 12, 1, "succeeded", finished=ago(15), pr=40, risk="high")
    env.push()
    msg = env.fake.sent(ALLOWED)[0]
    assert "Risk: high" in msg["text"] and "PR #40" in msg["text"]
    buttons = env.buttons(msg)
    assert [b["text"] for b in buttons] == ["👀 Mark reviewed", "🔎 Open PR"]
    assert buttons[1]["url"] == "u" and "callback_data" not in buttons[1]


def test_a_fresh_hold_is_not_pushed_until_it_is_five_minutes_old(env, ctx):
    issue(ctx, 12, title="Dark mode")
    run(ctx, 12, 1, "succeeded", finished=ago(1), pr=40, risk="high")
    env.push()
    assert env.fake.sent(ALLOWED) == []  # too young: not recorded either
    from datetime import datetime, timezone

    later = datetime.now(timezone.utc).timestamp() + 6 * 60
    env.hub.chat.notifier._now = lambda: later
    env.push()
    env.push()
    assert len(env.fake.sent(ALLOWED)) == 1  # sent once, with the item's own text
    assert "PR #40 waits for you" in env.fake.sent(ALLOWED)[0]["text"]


# ---- once, also after a restart ------------------------------------------------------------------


def test_no_message_twice_after_a_restart(env, ctx, client):
    _question(ctx)
    env.push()
    assert len(env.fake.sent(ALLOWED)) == 1
    hub = env.hub
    hub.chat = ChatManager(hub)  # a restarted server: a new manager on the same home database
    hub.chat._running["telegram"] = env.svc
    env.push()
    assert len(env.fake.sent(ALLOWED)) == 1


def test_an_item_that_appeared_while_the_server_was_down_is_sent(env, ctx):
    env.hub.chat = ChatManager(env.hub)  # down: nothing ran while the item appeared
    _question(ctx)
    env.hub.chat._running["telegram"] = env.svc
    env.push()
    assert len(env.fake.sent(ALLOWED)) == 1


def test_first_start_is_a_baseline_not_a_flood(client, ctx, monkeypatch):  # noqa: F811
    monkeypatch.setenv("MIFAL_TELEGRAM_ALLOWED_IDS", ALLOWED)
    _question(ctx)
    hub = client.app.state.hub
    fake = Fake()
    hub.chat._running["telegram"] = TelegramService("t", transport=fake)
    client.portal.call(hub.chat.on_attention, hub.attention())
    assert fake.sent() == []


def test_a_failed_send_is_retried_for_that_chat_only(env, ctx):
    env.fake.fail_send_for = {OTHER}
    _question(ctx)
    env.push()
    assert len(env.fake.sent(ALLOWED)) == 1
    env.fake.fail_send_for = set()
    env.push()
    assert len(env.fake.sent(ALLOWED)) == 1 and len(env.fake.sent(OTHER)) == 2  # one failed attempt, one delivery
    env.push()
    assert len(env.fake.sent(OTHER)) == 2


def test_a_chat_that_is_not_allowed_gets_nothing_and_triggers_nothing(env, ctx):
    _question(ctx)
    env.push()
    assert env.fake.sent("999") == []
    data = env.data_of(env.fake.sent(ALLOWED)[0], "Answer")
    reply = env.tap(data, user="999")
    assert "Not authorized" in reply
    assert env.say("hello", user="999").startswith("Not authorized")


# ---- switches ------------------------------------------------------------------------------------


def test_a_switch_that_is_off_sends_nothing_until_it_is_turned_on(env, ctx):
    env.settings(notify_question=False)
    _question(ctx)
    env.push()
    assert env.fake.sent() == []
    env.settings(notify_question=True)
    env.push()
    assert len(env.fake.sent(ALLOWED)) == 1


def test_every_kind_has_its_own_switch(env, ctx):
    env.settings(notify_run_failed=False)
    issue(ctx, 7)
    run(ctx, 7, 1, "failed", finished=ago(1), error="step_error")
    _question(ctx, number=8)
    env.push()
    assert len(env.fake.sent(ALLOWED)) == 1 and "#8" in env.fake.sent(ALLOWED)[0]["text"]


# ---- resolved elsewhere --------------------------------------------------------------------------


def test_a_handled_item_is_edited_after_two_passes_and_loses_its_buttons(env, ctx):
    _question(ctx)
    env.push()
    data = env.data_of(env.fake.sent(ALLOWED)[0], "Answer")
    run(ctx, 5, 1, "running")  # answered in the app
    env.push()
    assert env.fake.edits() == []  # one pass: a source may be briefly unreadable
    env.push()
    edits = env.fake.edits()
    assert sorted(e["chat_id"] for e in edits) == [ALLOWED, OTHER]
    assert "Handled: this no longer waits for you." in edits[0]["text"] and "#5 Add search" in edits[0]["text"]
    assert edits[0]["reply_markup"] == {"inline_keyboard": []} and edits[0]["message_id"] == 101
    env.push()
    assert len(env.fake.edits()) == 2  # once
    reply = env.tap(data)
    assert isinstance(reply, Reply) and reply.text == HANDLED


def test_an_item_that_comes_back_within_one_pass_is_not_edited(env, ctx):
    _question(ctx)
    env.push()
    st = ctx.runtime.index.load("5", 1).steps[0]
    run(ctx, 5, 1, "running")  # one unreadable pass
    env.push()
    run(ctx, 5, 1, "waiting", steps=[st], waiting_step=st.id, waiting_since=ago(3))  # the same item again
    env.push()
    env.push()
    run(ctx, 5, 1, "running")
    env.push()
    assert env.fake.edits() == [] and len(env.fake.sent(ALLOWED)) == 1


def test_an_edit_the_service_refuses_does_not_break_the_pass(env, ctx):
    _question(ctx)
    env.push()
    env.fake.edit_error = "HTTP 400: message is not modified"
    run(ctx, 5, 1, "running")
    env.push()
    env.push()
    assert env.store()["items"]


# ---- the buttons ---------------------------------------------------------------------------------


def test_retry_a_failed_run_resumes_it(env, ctx, monkeypatch):
    issue(ctx, 7, title="Broken")
    run(ctx, 7, 1, "failed", finished=ago(1), error="step_error")
    env.push()
    calls = []

    async def fake_retry(number, mode, *a, **kw):
        calls.append((number, mode))
        return type("R", (), {"seq": 2, "status": "queued"})()

    monkeypatch.setattr(ctx.runtime, "retry_issue", fake_retry)
    reply = env.tap(env.data_of(env.fake.sent(ALLOWED)[0], "Retry"))
    assert calls == [(7, "resume")] and "Retrying #7 (resume)" in reply.text


def test_retry_refusal_is_in_plain_words(env, ctx):
    issue(ctx, 7)
    run(ctx, 7, 1, "failed", finished=ago(1), error="step_error")
    env.push()
    data = env.data_of(env.fake.sent(ALLOWED)[0], "Retry")
    run(ctx, 7, 2, "running")  # someone retried meanwhile, so the item is gone: handled
    assert env.tap(data).text == HANDLED


def test_environment_retry_sends_an_empty_answer(env, ctx):
    issue(ctx, 6)
    st = step(1, "n1", "Environment problem", "review", status="waiting",
              review=StepReview(kind="environment", diagnosis_md="No node", target="x"))
    run(ctx, 6, 1, "waiting", steps=[st], waiting_step=st.id, waiting_since=ago(2))
    env.push()
    reply = env.tap(env.data_of(env.fake.sent(ALLOWED)[0], "Retry"))
    assert "Sent" in reply.text
    rec = ctx.runtime.index.load("6", 1)
    assert rec.status == "queued" and rec.steps[0].review.answers == [] and rec.steps[0].review.answered_at


def test_retry_merge_runs_the_merge_manager_on_the_items_board(env, ctx, monkeypatch):
    merge_on(monkeypatch)
    issue(ctx, 14)
    run(ctx, 14, 1, "succeeded", finished=ago(30), pr=42)
    mm.remember_outcomes(ctx.engine, [mm.MergeOutcome(number=14, pr=42, outcome="merge_failed")])
    mm.write_stage(ctx.engine, 14, {"status": "failed", "pr": 42, "head": "h", "n": 1, "run_seq": 1,
                                    "summary": "Tests failed", "finished_at": ago(5)})
    env.push()
    seen = []

    async def fake_merge(c, workflow, only=None):
        seen.append((workflow, only))
        return type("M", (), {"outcomes": [mm.MergeOutcome(number=14, pr=42, outcome="merging", detail="started")]})()

    monkeypatch.setattr("mifal.api.workflow_routes.run_merge_manager", fake_merge)
    reply = env.tap(env.data_of(env.fake.sent(ALLOWED)[0], "Retry merge"))
    assert seen == [("default", 14)] and "#14 PR #42: merging - started" in reply.text


def test_mark_reviewed_is_the_reviewed_command(env, ctx, monkeypatch):
    merge_on(monkeypatch)
    issue(ctx, 12)
    run(ctx, 12, 1, "succeeded", finished=ago(15), pr=40)
    env.push()
    marked = []
    monkeypatch.setattr(mm, "mark_reviewed", lambda engine, gh, n, wf, on: marked.append((n, wf, on)))
    reply = env.tap(env.data_of(env.fake.sent(ALLOWED)[0], "Mark reviewed"))
    assert marked == [(12, "default", True)] and "#12 is marked as reviewed" in reply.text


def test_mark_reviewed_refusal_when_merging_is_off(env, ctx, monkeypatch):
    issue(ctx, 12)
    run(ctx, 12, 1, "succeeded", finished=ago(15), pr=40)
    env.push()
    reply = env.tap(env.data_of(env.fake.sent(ALLOWED)[0], "Mark reviewed"))
    assert mm.OFF_MESSAGE in reply.text


# ---- answering ----------------------------------------------------------------------------------


def test_answer_one_question_asks_first_then_resumes_the_run(env, ctx):
    _question(ctx)
    env.push()
    data = env.data_of(env.fake.sent(ALLOWED)[0], "Answer")
    assert "Send your answer" in env.tap(data).text
    confirm = env.say("Use Postgres")
    assert "Use Postgres" in confirm.text and [b.label for r in confirm.buttons for b in r] == ["✅ Send", "Cancel"]
    assert ctx.runtime.index.load("5", 1).status == "waiting"  # nothing is sent before the confirmation
    reply = env.tap(confirm.buttons[0][0].data)
    assert "Sent" in reply.text
    rec = ctx.runtime.index.load("5", 1)
    review = rec.steps[0].review
    assert rec.status == "queued" and review.answers == ["Use Postgres"] and review.note == ""
    assert review.answer_source == "ui"
    assert env.tap(confirm.buttons[0][0].data).text == HANDLED  # pressed twice


def _options_question(ctx, items):  # noqa: F811
    """A waiting question step whose Planner questions carry options (issue #623)."""
    issue(ctx, 5, title="Add search")
    st = step(1, "n1", "Review plan", "review", status="waiting",
              review=StepReview(kind="questions", questions=[q.question for q in items], question_items=items))
    run(ctx, 5, 1, "waiting", steps=[st], waiting_step=st.id, waiting_since=ago(3))


def _q(qid, text, labels, recommended=None):
    opts = [QuestionOption(id=f"{qid}{i}", label=label) for i, label in enumerate(labels)]
    return PlannerQuestion(id=qid, question=text, options=opts, recommended=recommended)


def test_one_question_gets_a_button_per_option_and_a_tap_answers_it(env, ctx):
    _options_question(ctx, [_q("a", "Which db?", ["SQLite", "Postgres"], recommended="a1")])
    env.push()
    msg = env.fake.sent(ALLOWED)[0]
    assert [b["text"] for b in env.buttons(msg)] == ["SQLite", "⭐ Postgres", "⭐ Accept all recommended", "✍️ Answer"]
    assert all(len(b["callback_data"].encode()) <= 64 for b in env.buttons(msg))
    assert "Sent" in env.tap(env.data_of(msg, "SQLite")).text
    rec = ctx.runtime.index.load("5", 1)
    assert rec.status == "queued" and rec.steps[0].review.answers == ["SQLite"]


def test_accept_all_recommended_answers_every_question(env, ctx):
    _options_question(ctx, [
        _q("a", "Which db?", ["SQLite", "Postgres"], recommended="Postgres"),
        _q("b", "Which port?", ["80", "8080"], recommended="b0"),
    ])
    env.push()
    msg = env.fake.sent(ALLOWED)[0]
    assert [b["text"] for b in env.buttons(msg)] == ["⭐ Accept all recommended", "✍️ Answer"]  # several questions: no option rows
    assert "Sent" in env.tap(env.data_of(msg, "Accept all")).text
    assert ctx.runtime.index.load("5", 1).steps[0].review.answers == ["Postgres", "80"]


def test_no_accept_all_when_a_question_has_no_recommendation(env, ctx):
    _options_question(ctx, [_q("a", "Which db?", ["SQLite", "Postgres"], recommended="a1"), _q("b", "Port?", ["80", "8080"])])
    env.push()
    assert [b["text"] for b in env.buttons(env.fake.sent(ALLOWED)[0])] == ["✍️ Answer"]


def test_answer_to_several_questions_is_the_note(env, ctx):
    _question(ctx, questions=("a?", "b?"))
    env.push()
    env.tap(env.data_of(env.fake.sent(ALLOWED)[0], "Answer"))
    confirm = env.say("Both: yes")
    env.tap(confirm.buttons[0][0].data)
    review = ctx.runtime.index.load("5", 1).steps[0].review
    assert review.note == "Both: yes" and not any(review.answers)


def test_cancel_and_other_buttons_send_nothing(env, ctx):
    _question(ctx)
    env.push()
    data = env.data_of(env.fake.sent(ALLOWED)[0], "Answer")
    env.tap(data)
    confirm = env.say("draft")
    assert "Cancelled" in env.tap(confirm.buttons[0][1].data).text
    assert ctx.runtime.index.load("5", 1).status == "waiting"
    env.tap(data)
    env.tap("m")  # Exit
    reply = env.say("just chatting")
    assert isinstance(reply, Reply) and "didn't understand" in reply.text  # no longer an answer
    assert ctx.runtime.index.load("5", 1).status == "waiting"


def test_a_command_ends_answering(env, ctx):
    _question(ctx)
    env.push()
    env.tap(env.data_of(env.fake.sent(ALLOWED)[0], "Answer"))
    env.say("/help")
    assert "didn't understand" in env.say("hello").text


def test_an_answer_that_is_too_long_is_refused_and_still_pending(env, ctx):
    _question(ctx)
    env.push()
    env.tap(env.data_of(env.fake.sent(ALLOWED)[0], "Answer"))
    assert "too long" in env.say("x" * (MAX_ANSWER + 1)).text
    assert "Send this as the answer" in env.say("short").text


def test_answering_an_item_already_answered_elsewhere(env, ctx):
    _question(ctx)
    env.push()
    env.tap(env.data_of(env.fake.sent(ALLOWED)[0], "Answer"))
    run(ctx, 5, 1, "running")
    assert env.say("late answer").text == HANDLED


# ---- burst ---------------------------------------------------------------------------------------


def _failed(ctx, n):  # noqa: F811
    issue(ctx, n, title=f"Task {n}")
    run(ctx, n, 1, "failed", finished=ago(1), error="step_error")


def test_five_items_are_five_messages(env, ctx):
    for n in range(20, 20 + BURST_MAX):
        _failed(ctx, n)
    env.push()
    assert len(env.fake.sent(ALLOWED)) == BURST_MAX


def test_more_than_five_items_are_one_summary(env, ctx):
    for n in range(20, 20 + BURST_MAX + 1):
        _failed(ctx, n)
    env.push()
    [summary] = env.fake.sent(ALLOWED)
    assert "6 items need you" in summary["text"] and "#20 Task 20" in summary["text"]
    assert env.buttons(summary) == []
    env.push()
    assert len(env.fake.sent(ALLOWED)) == 1  # the summarised items are not sent again


@pytest.mark.quarantine  # flaky: races the hub's attention loop (red main on 4 Dec); fix and unmark in #380
def test_a_burst_over_two_passes_within_a_minute_is_summarised(client, ctx, monkeypatch):  # noqa: F811
    monkeypatch.setenv("MIFAL_TELEGRAM_ALLOWED_IDS", ALLOWED)
    hub = client.app.state.hub
    fake = Fake()
    hub.chat._running["telegram"] = TelegramService("t", transport=fake)
    now = [1000.0]
    hub.chat.notifier._clock = lambda: now[0]
    push = lambda: client.portal.call(hub.chat.on_attention, hub.attention())  # noqa: E731
    push()
    for n in (20, 21, 22):
        _failed(ctx, n)
    push()
    assert len(fake.sent()) == 3
    for n in (23, 24, 25):
        _failed(ctx, n)
    now[0] += 30
    push()
    assert len(fake.sent()) == 4 and "3 items need you" in fake.sent()[-1]["text"]
    for n in (26, 27):
        _failed(ctx, n)
    now[0] += 120  # the window has passed
    push()
    assert len(fake.sent()) == 6


# ---- wiring --------------------------------------------------------------------------------------


def test_the_hub_pushes_on_every_refresh(env, ctx):
    env.hub.mode = "ui"
    _question(ctx)
    env.client.portal.call(env.hub.refresh_attention)
    env.client.portal.call(env.hub.flush_chat_push)
    assert len(env.fake.sent(ALLOWED)) == 1
    env.client.portal.call(env.hub.refresh_attention)  # unchanged list: still passes (retries, switches)
    env.client.portal.call(env.hub.flush_chat_push)
    assert len(env.fake.sent(ALLOWED)) == 1


def test_a_slow_chat_does_not_delay_the_attention_refresh(env, ctx, monkeypatch):
    env.hub.mode = "ui"
    _question(ctx)
    gate = {}

    async def slow(lst):
        import asyncio

        gate["started"] = True
        await asyncio.Event().wait()  # a chat that never answers

    monkeypatch.setattr(env.hub.chat, "on_attention", slow)

    async def go():
        await env.hub.refresh_attention()  # returns while the push is still stuck
        assert env.hub._chat_push_task is not None and not env.hub._chat_push_task.done()
        env.hub._chat_push_task.cancel()
        await env.hub.flush_chat_push()

    env.client.portal.call(go)


def test_nothing_is_sent_when_no_service_runs(client, ctx):  # noqa: F811
    hub = client.app.state.hub
    _question(ctx)
    client.portal.call(hub.chat.on_attention, hub.attention())
    assert get_setting(home_engine(hub.home), STORE_KEY) is None


# ---- the Claude usage limit (#398): one start message, one end message ------------------------------------


def _limit_on(env, minutes: int = 30) -> None:
    from datetime import datetime, timedelta, timezone

    env.hub.usage_limit.hit(datetime.now(timezone.utc) + timedelta(minutes=minutes))


def test_the_usage_limit_is_one_attention_item_with_its_time(env, ctx):
    assert [i for i in env.hub.attention().items if i.kind == "usage_limit"] == []
    _limit_on(env)
    _limit_on(env)  # a second hit in the same window
    found = [i for i in env.hub.attention().items if i.kind == "usage_limit"]
    assert len(found) == 1 and found[0].summary.startswith("mifal paused until ") and found[0].summary.endswith("Claude usage limit")
    assert found[0].issue_number is None


def test_one_start_and_one_end_message_per_limit_window(env, ctx):
    _limit_on(env)
    env.push()
    env.push()
    start = env.fake.sent(ALLOWED)
    assert len(start) == 1 and "Claude usage limit" in start[0]["text"] and "paused until" in start[0]["text"]
    assert "reply_markup" not in start[0] or env.buttons(start[0]) == []
    env.hub.usage_limit.until = None  # the window is over
    env.push()
    assert len(env.fake.sent(ALLOWED)) == 1  # one pass: a source may be briefly unreadable
    env.push()
    sent = env.fake.sent(ALLOWED)
    assert len(sent) == 2 and "resumed" in sent[1]["text"]
    env.push()
    env.push()
    assert len(env.fake.sent(ALLOWED)) == 2  # the end is told once


# ---- #782: dedupe on the cause, summary pointer, buttons kept, board refresh ---------------------------


def _as_manager(plain):
    from mifal.runtime.manager.detect import attention_cause_key
    from mifal.schemas import AttentionItem, AttentionOption

    data = plain.model_dump()
    data.update(id=f"mgr:{plain.id}", kind="manager", problem_key=attention_cause_key(plain),
                options=[AttentionOption(index=0, label="Retry it", action="retry", recommended=True)])
    return AttentionItem.model_validate(data)


def _push_list(env, items) -> None:
    from mifal.schemas import AttentionList

    env.client.portal.call(env.hub.chat.on_attention, AttentionList(items=items))


def test_a_manager_item_and_its_plain_item_are_one_push(env, ctx):
    _failed(ctx, 20)
    env.push()
    plain = next(i for i in env.hub.attention().items if i.issue_number == 20)
    base = len(env.fake.sent(ALLOWED))
    manager = _as_manager(plain)
    _push_list(env, [manager])  # the manager item replaces the plain one
    _push_list(env, [manager])
    assert len(env.fake.sent(ALLOWED)) == base
    _push_list(env, [plain])  # after Dismiss the plain item is back
    assert len(env.fake.sent(ALLOWED)) == base


def test_a_manager_item_first_then_the_plain_item_is_one_push(env, ctx):
    _failed(ctx, 20)
    plain = next(i for i in env.hub.attention().items if i.issue_number == 20)
    _push_list(env, [_as_manager(plain)])
    _push_list(env, [plain])
    assert len([m for m in env.fake.sent(ALLOWED) if "#20" in m["text"]]) == 1


def test_a_new_cause_is_still_pushed(env, ctx):
    _failed(ctx, 20)
    env.push()
    _failed(ctx, 21)
    env.push()
    assert len(env.fake.sent(ALLOWED)) == 2


def test_the_summary_says_how_to_see_the_items(env, ctx):
    for n in range(20, 20 + BURST_MAX + 1):
        _failed(ctx, n)
    env.push()
    [summary] = env.fake.sent(ALLOWED)
    assert summary["text"].rstrip().endswith("Send /status to see them.")


def test_cancel_and_the_answer_prompt_keep_the_items_buttons(env, ctx):
    _question(ctx)
    env.push()
    data = env.data_of(env.fake.sent(ALLOWED)[0], "Answer")
    prompt = env.tap(data)
    assert "Send your answer" in prompt.text and [b.data for r in prompt.buttons for b in r] == [data]
    confirm = env.say("draft")
    cancelled = env.tap(confirm.buttons[0][1].data)
    assert "Cancelled" in cancelled.text and [b.data for r in cancelled.buttons for b in r] == [data]


def test_rerun_failed_jobs_refreshes_the_board(env, ctx):
    _red_main(ctx)
    env.push()
    msg = env.fake.sent(ALLOWED)[0]
    seen: list[int] = []
    real = ctx.bus.board
    ctx.bus.board = lambda: (seen.append(1), real())[1]  # type: ignore[method-assign]
    env.tap(env.data_of(msg, "Re-run"))
    assert seen == [1]


# ---- #1066: "Send back with Opus" -----------------------------------------------------------------------------


def _manager_not_done(ctx, number: int, cause: str) -> None:  # noqa: F811
    """A "not done" review that waits, and a manager problem about it that names `cause`."""
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from mifal.runtime.manager import store
    from mifal.schemas import ManagerSettings, RepoSettings
    from mifal.settings import save_repo_settings

    save_repo_settings(ctx.project, RepoSettings(manager=ManagerSettings(enabled=True)))
    issue(ctx, number, title="Fix the scraper")
    st = step(1, "n1", "Not done?", "review", status="waiting", review=StepReview(kind="not_done"))
    run(ctx, number, 1, "waiting", steps=[st], waiting_step=st.id, waiting_since=ago(3))
    now = datetime.now(timezone.utc)
    options = [{"action": "send_back", "params": {"note": "Try again"}, "label": "Send back", "why": "the finding is open"}]
    eid = store.add_event(ctx.engine, "decision", "d", at=now, problem_key=f"nd{number}", ticket=number,
                          data={"analysis": "Stuck at the review", "options": options, "recommended": 0, "cause": cause})
    store.upsert_problem(ctx.engine, SimpleNamespace(key=f"nd{number}", kind="run_failed", ticket=number, summary="stuck",
                                                    link="", detail={"options": options}), now)
    store.set_state(ctx.engine, f"nd{number}", "waiting_owner", last_decision_id=eid)


def _manager_message(env) -> dict:
    """The push of the manager item (the one with a Dismiss button)."""
    return next(m for m in env.fake.sent(ALLOWED) if any("Dismiss" in b["text"] for b in env.buttons(m)))


def test_a_stronger_preset_adds_the_opus_button_and_it_gives_the_same_answer(env, ctx):
    from mifal import model_override as mo

    _manager_not_done(ctx, 8, "skill")
    env.push()
    msg = _manager_message(env)
    assert "Send back with Opus" in [b["text"] for b in env.buttons(msg)][-2]  # next to the options, before Dismiss
    reply = env.tap(env.data_of(msg, "Send back with Opus"))
    assert "Sent" in reply.text
    assert mo.get_ticket(ctx.engine, 8) == ("opus", "high")
    rec = ctx.runtime.index.load("8", 1)
    assert rec.status == "queued" and rec.steps[0].review.answers == ["coder"]
    [change] = mo.take_pending(ctx.engine, 8)
    assert change.by == "owner" and change.to.model == "opus"


def test_no_opus_button_when_the_preset_is_not_stronger(env, ctx):
    _manager_not_done(ctx, 9, "missing_input")  # a stronger model would not help
    env.push()
    msg = _manager_message(env)
    assert not any("Opus" in b["text"] for b in env.buttons(msg))


# ---- #1474: a question with the new shape ---------------------------------------------------------------------


def _shaped(qid="a", question="What should count when a side runs out of turns?", **kw):
    from test_question_shape import full

    return full(id=qid, question=question, **kw)


def test_a_full_question_is_one_message_with_the_parts_in_order_and_no_star_on_answers(env, ctx):
    _options_question(ctx, [_shaped()])
    env.push()
    (msg,) = env.fake.sent(ALLOWED)
    text = msg["text"]
    order = ["Where we are:", "What:", "Why it matters:", "What should count", "- Count it as a result", "You get:", "The catch:", "Easy to change later", "mifal would pick:"]
    at = [text.index(x) for x in order]
    assert at == sorted(at) and len(text) <= 3000
    assert [b["text"] for b in env.buttons(msg)] == ["Count it as a result", "Leave the ticket out, as today", "✅ Accept all recommended", "✍️ Answer"]
    assert "Sent" in env.tap(env.data_of(msg, "Leave the ticket")).text
    assert ctx.runtime.index.load("5", 1).steps[0].review.answers == ["Leave the ticket out, as today"]


def test_an_old_question_keeps_its_text_and_its_stars(env, ctx):
    _options_question(ctx, [_q("a", "Which db?", ["SQLite", "Postgres"], recommended="a1")])
    env.push()
    msg = env.fake.sent(ALLOWED)[0]
    assert "1. Which db?" in msg["text"] and "Where we are" not in msg["text"]
    assert [b["text"] for b in env.buttons(msg)] == ["SQLite", "⭐ Postgres", "⭐ Accept all recommended", "✍️ Answer"]


def test_several_questions_over_the_limit_drop_where_we_are_first_and_never_an_answer(env, ctx):
    pad = {"what": "w" * 200, "where_we_are": "Where I am. " + "x" * 100, "why_matters": "y" * 120, "recommended_why": "z" * 100}
    _options_question(ctx, [_shaped(f"q{i}", f"Question number {i}?", **pad) for i in range(1, 5)])
    env.push()
    (msg,) = env.fake.sent(ALLOWED)  # one message
    text = msg["text"]
    assert len(text) <= 3000
    assert "Where we are:" not in text and text.count("You get:") == 8 and text.count("The catch:") == 8
    assert "What:" in text and "more question" not in text
    assert "Accept all recommended" in " ".join(b["text"] for b in env.buttons(msg))


def test_questions_that_still_do_not_fit_are_cut_whole_and_accept_all_is_not_offered(env, ctx):
    big = {"what": "w" * 200, "why_matters": "y" * 120, "recommended_why": "z" * 140, "change_note": "c" * 100}
    long_opts = [
        {"id": f"o{i}", "label": "L" * 60, "you_get": "g" * 90, "catch": "c" * 90} for i in range(4)
    ]
    qs = [_shaped(f"q{i}", f"Question number {i}?", options=long_opts, recommended="o0", **big) for i in range(1, 8)]
    _options_question(ctx, qs)
    env.push()
    (msg,) = env.fake.sent(ALLOWED)
    text = msg["text"]
    shown = text.count("You get:") // 4
    assert len(text) <= 3000 and 0 < shown < 7
    assert f"{7 - shown} more question" in text and "open the run in mifal" in text
    assert text.count("The catch:") == shown * 4  # whole questions: every shown one keeps all its answers
    assert [b["text"] for b in env.buttons(msg)] == ["✍️ Answer"]  # nobody accepts what was not shown


def test_a_manager_item_with_questions_shows_them_first_and_cuts_the_managers_text(env, ctx):
    from mifal.chat.notify import MANAGER_TEXT_MAX, build_message
    from mifal.schemas import AttentionItem, AttentionOption

    item = AttentionItem(
        id="m1", kind="manager", repo=ctx.id, repo_name="proj", issue_number=5, title="Add search", run_seq=1,
        summary="The manager says: " + "long " * 400, action="manager_apply", link="/r/test", problem_key="k",
        options=[AttentionOption(index=0, label="Answer for me", action="answer", recommended=True)], questions=[_shaped()],
    )
    reply = build_message(env.hub, item)
    assert len(reply.text) <= 3000
    assert reply.text.index("Where we are:") < reply.text.index("mifal would pick:") < reply.text.index("The manager says:")
    assert len(reply.text) - reply.text.index("The manager says:") <= MANAGER_TEXT_MAX + 50  # (the options line comes with it)
    assert [b.label for row in reply.buttons for b in row][0] == "⭐ Answer for me"  # the manager's own buttons stay


# ---- #1473 answer first ---------------------------------------------------------------------------------------


def _blind_question(ctx, *, recommended="a1", count=1):
    import random

    from mifal import blind_pick
    from mifal.runtime.paths import RuntimePaths
    from mifal.runtime.runindex import save_record

    def make(qid: str, text: str) -> PlannerQuestion:
        return PlannerQuestion(
            id=qid, question=text, recommended=recommended, recommended_why="It can be undone.",
            options=[QuestionOption(id=f"a{i}", label=label) for i, label in enumerate(["SQLite", "Postgres", "Other db"])],
            where_we_are="W.", what="X.", why_matters="Y.", reversible=True,
        )

    qs = [make("a", "Which db?"), make("b", "Which cache?")][:count]
    review = StepReview(kind="questions", questions=[q.question for q in qs], question_items=qs)
    review.picks = blind_pick.start_round(review, "2026-12-26T10:00:00+00:00", random.Random(2))
    issue(ctx, 5, title="Add search")
    st = step(1, "n1", "Review plan", "review", status="waiting", review=review)
    run(ctx, 5, 1, "waiting", steps=[st], waiting_step=st.id, waiting_since=ago(3))
    sent: list[list[str]] = []
    rt = ctx.runtime

    async def answer_picks(number, op, body, *, source="ui"):
        rec = rt.index.load("5", 1)
        r = rec.steps[0].review
        pairs = [(p["question"], p.get("option"), p.get("text")) for p in body.get("picks") or []]
        if op == "first":
            blind_pick.put_first(r, body["round"], pairs, "2026-12-26T10:01:00+00:00", source=source)
        elif op == "reveal":
            blind_pick.reveal(r, body["round"], body["question"], body.get("reason"), "2026-12-26T10:01:00+00:00")
        elif op == "final" and r.picks.state == "sent":
            sent.append(blind_pick.resend(r, body["round"], pairs, "2026-12-26T10:02:00+00:00", first=False))
        elif op == "final":
            sent.append(blind_pick.put_final(r, body["round"], pairs, "2026-12-26T10:02:00+00:00"))
        save_record(RuntimePaths(ctx.project), rec)
        rt.index.upsert(rec)
        return r

    def picks_review(number):
        rec = rt.index.load("5", 1)
        return rec, rec.steps[0]

    rt.answer_picks, rt.picks_review = answer_picks, picks_review
    return review, sent


def test_answer_first_the_message_has_no_pick_no_star_no_accept_all_and_a_not_sure_button(env, ctx):
    review, _ = _blind_question(ctx)
    env.push()
    msg = env.fake.sent(ALLOWED)[0]
    labels = [b["text"] for b in env.buttons(msg)]
    assert "mifal would pick" not in msg["text"] and "Postgres" not in msg["text"].split("\n")[0]
    assert not any("⭐" in t or "Accept all" in t for t in labels)
    assert "🤔 Not sure, show me" in labels
    assert [t for t in labels if t in ("SQLite", "Postgres", "Other db")] == [
        o.label for o in sorted(review.question_items[0].options, key=lambda o: review.picks.questions[0].order.index(o.id))
    ]
    assert all(len(b["callback_data"].encode()) <= 64 for b in env.buttons(msg))


def test_answer_first_not_sure_shows_the_pick_stores_it_and_the_reason_is_optional(env, ctx):
    _blind_question(ctx)
    env.push()
    msg = env.fake.sent(ALLOWED)[0]
    reply = env.tap(env.data_of(msg, "Not sure"))
    assert "mifal would pick: Postgres, because It can be undone." in reply.text
    assert [b.label for r in reply.buttons for b in r][-4:] == ["I don't understand the question", "I understand it, but can't choose", "It doesn't matter to me", "✍️ Answer"]
    reason = env.tap(reply.buttons[-3][0].data)
    assert "mifal would pick" in reason.text
    qp = ctx.runtime.index.load("5", 1).steps[0].review.picks.questions[0]
    assert qp.not_sure and qp.reason == "cant_choose" and qp.first is None


def test_answer_first_a_different_pick_gets_a_second_message_with_equal_keep_and_switch(env, ctx):
    _, sent = _blind_question(ctx)
    env.push()
    msg = env.fake.sent(ALLOWED)[0]
    second = env.tap(env.data_of(msg, "SQLite"))
    assert "mifal's picks:" in second.text and "Why: It can be undone." in second.text
    assert [b.label for r in second.buttons for b in r] == ["Keep mine", "Switch"]
    assert ctx.runtime.index.load("5", 1).status == "waiting" and not sent
    assert "Sent" in env.tap(second.buttons[1][0].data).text
    assert sent == [["Postgres"]]


def test_answer_first_several_questions_are_asked_one_at_a_time_with_not_sure_on_each(env, ctx):
    _, sent = _blind_question(ctx, count=2)
    env.push()
    msg = env.fake.sent(ALLOWED)[0]
    assert "Not sure" in " ".join(b["text"] for b in env.buttons(msg)) and all(len(b["callback_data"].encode()) <= 64 for b in env.buttons(msg))
    nxt = env.tap(env.data_of(msg, "SQLite"))
    assert nxt.text.startswith("Question 2 of 2") and "Which cache?" in nxt.text and not sent
    labels = [b.label for r in nxt.buttons for b in r]
    assert "🤔 Not sure, show me" in labels and all(len(b.data.encode()) <= 64 for r in nxt.buttons for b in r)
    shown = env.tap(next(b.data for r in nxt.buttons for b in r if "Not sure" in b.label))
    assert "mifal would pick" in shown.text and shown.text.startswith("Question 2 of 2")
    reason = env.tap(next(b.data for r in shown.buttons for b in r if "doesn't matter" in b.label))
    final = env.tap(next(b.data for r in reason.buttons for b in r if b.label == "Postgres"))
    assert "mifal's picks:" in final.text
    qs = ctx.runtime.index.load("5", 1).steps[0].review.picks.questions
    assert qs[0].first.option == "a0" and qs[1].not_sure and qs[1].reason == "dont_care" and qs[1].first.option == "a1"


def test_answer_first_question_two_can_be_answered_in_own_words(env, ctx):
    _blind_question(ctx, count=2)
    env.push()
    nxt = env.tap(env.data_of(env.fake.sent(ALLOWED)[0], "SQLite"))
    answer = next(b.data for r in nxt.buttons for b in r if "Answer" in b.label)
    env.tap(answer)
    confirm = env.say("Redis please")
    env.tap(confirm.buttons[0][0].data)
    qs = ctx.runtime.index.load("5", 1).steps[0].review.picks.questions
    assert qs[1].first.text == "Redis please"


def test_answer_first_the_same_pick_is_not_a_second_screen(env, ctx):
    _blind_question(ctx)
    env.push()
    reply = env.tap(env.data_of(env.fake.sent(ALLOWED)[0], "Postgres"))
    assert "mifal picked the same" in reply.text


def test_answer_first_a_typed_answer_is_the_first_pick_and_shows_the_picks(env, ctx):
    _, sent = _blind_question(ctx)
    env.push()
    data = env.data_of(env.fake.sent(ALLOWED)[0], "Answer")
    env.tap(data)
    confirm = env.say("Something else entirely")
    reply = env.tap(confirm.buttons[0][0].data)
    assert "mifal's picks:" in reply.text and "Something else entirely" in reply.text
    assert [b.label for r in reply.buttons for b in r] == ["Keep mine", "Switch"]
    rec = ctx.runtime.index.load("5", 1)
    qp = rec.steps[0].review.picks.questions[0]
    assert rec.status == "waiting" and qp.first.text == "Something else entirely" and rec.steps[0].review.picks.measured and not sent
    # on the second screen a typed answer is the final one
    env.tap(data)
    env.tap(env.say("Final words").buttons[0][0].data)
    assert sent == [["Final words"]]


# ---- agents stopped from outside (#1490) ----------------------------------------------------------------


def test_agents_stopped_together_are_one_message_without_buttons(env, ctx):
    import time

    from mifal.runtime import killed_outside as ko
    from mifal.runtime.paths import RuntimePaths

    for i, ticket in enumerate(("11", "12", "13")):
        ko.record(RuntimePaths(ctx.project).root, ko.Death(
            at=time.time() - 30 + i, repo="x", ticket=ticket, seq=1, step="04-coder", agent=None, signal=15, continued=True,
            role="coder", command='pkill -f "playwright test"', by="Coder of #9",
        ))
    env.push()
    env.push()  # a second pass: nothing more
    sent = env.fake.sent(ALLOWED)
    assert len(sent) == 1
    assert "🛑" in sent[0]["text"] and "Agents stopped from outside" in sent[0]["text"] and "#11, #12 and #13" in sent[0]["text"]
    assert env.buttons(sent[0]) == []  # nothing to mark reviewed: it only tells


# ---- #1471: a ticket of another author waits for the owner's OK ---------------------------------


def test_author_ok_item_is_pushed_once_without_a_button(env, ctx):
    from mifal import ticket_ok

    issue(ctx, 9, author="mallory", labels=["mifal:ready"], title="Add search")
    env.push()
    env.push()  # a second pass: nothing new
    sent = env.fake.sent(ALLOWED)
    assert len(sent) == 1 and "Waiting for your OK" in sent[0]["text"] and "#9" in sent[0]["text"]
    assert env.buttons(sent[0]) == []
    assert ticket_ok  # imported to make a missing module fail here, not in the push


def test_every_switch_kind_has_an_emoji_and_a_label():
    from mifal.chat import notify

    missing = [k for k in notify.SWITCHES if k not in notify._EMOJI or k not in notify._LABEL]
    assert missing == []
    assert "lab" in notify._EMOJI and "lab" in notify._LABEL


# ---- #1529: the start and 80% messages of an autonomous umbrella ---------------------------------------


def test_the_notes_of_an_autonomous_umbrella_are_sent_once_each(env, ctx):  # noqa: F811
    from mifal.runtime import umbrella_money as money

    money._add_note(ctx.engine, 7, "start", "9 tickets, about $62, limit $150, 43 promises")  # noqa: SLF001
    env.push()
    env.push()  # a second pass: nothing new
    assert sorted(p["chat_id"] for p in env.fake.sent()) == [ALLOWED, OTHER]
    assert "💵 Umbrella #7: 9 tickets, about $62, limit $150, 43 promises" in env.fake.sent(ALLOWED)[0]["text"]
    money._add_note(ctx.engine, 7, "p80:150", "$120 of $150 spent (80% of the limit). At 85% no new work ticket starts")  # noqa: SLF001
    env.push()
    env.push()
    texts = [p["text"] for p in env.fake.sent(ALLOWED)]
    assert len(texts) == 2 and "80% of the limit" in texts[1]


def test_the_notes_follow_the_switch_of_the_stuck_umbrella(env, ctx):  # noqa: F811
    from mifal.runtime import umbrella_money as money

    env.settings(notify_run_failed=False)
    money._add_note(ctx.engine, 8, "start", "1 ticket, about $5, limit $150, 1 promise")  # noqa: SLF001
    env.push()
    assert env.fake.sent() == []


def _fail_next_pick(ctx, exc: Exception) -> None:
    """The next `answer_picks` does its write and then fails with `exc` (as when the run cannot take the answer)."""
    real, left = ctx.runtime.answer_picks, [1]

    async def failing(number, op, body, *, source="ui"):
        out = await real(number, op, body, source=source)
        if left[0]:
            left[0] = 0
            raise exc
        return out

    ctx.runtime.answer_picks = failing


def test_answer_first_a_tap_the_run_cannot_take_still_gets_a_reply_and_the_answer_can_be_sent_again(env, ctx):
    _, sent = _blind_question(ctx)
    env.push()
    msg = env.fake.sent(ALLOWED)[0]
    _fail_next_pick(ctx, OSError("disk full"))
    reply = env.tap(env.data_of(msg, "Postgres"))  # mifal picked the same: the round is sent, the run does not get it
    assert "Not sent: disk full" in reply.text and "did not get it" in reply.text
    assert [b.label for r in reply.buttons for b in r] == ["Send again"] and not sent
    again = env.tap(reply.buttons[0][0].data)
    assert "Sent your final answers." in again.text and sent == [["Postgres"]]


def test_answer_first_a_refused_or_late_tap_gets_a_reply_too(env, ctx):
    _blind_question(ctx)
    env.push()
    msg = env.fake.sent(ALLOWED)[0]
    _fail_next_pick(ctx, ValueError("another mifal process runs this repo; use it"))
    reply = env.tap(env.data_of(msg, "SQLite"))
    assert "Not done: another mifal process runs this repo" in reply.text
    labels = [b.label for r in reply.buttons for b in r]
    assert labels and "Send again" not in labels  # the item keeps its own buttons


def test_answer_first_a_tap_on_a_question_that_is_no_longer_waiting_says_it_was_handled(env, ctx):
    from mifal.runtime.engine import NotWaiting

    _blind_question(ctx)
    env.push()
    _fail_next_pick(ctx, NotWaiting(5))
    assert "already handled" in env.tap(env.data_of(env.fake.sent(ALLOWED)[0], "SQLite")).text
