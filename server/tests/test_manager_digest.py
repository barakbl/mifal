"""The manager's optional daily digest (#414, docs/manager.md, "Visibility"): off by default; on, one inbox item and one
Telegram message a day with what was handled, what waits and the cost; nothing on a quiet day. A fake clock."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from manager_helpers import decision
from test_attention import ctx  # noqa: F401  (fixture)
from test_chat_notify import ALLOWED, env  # noqa: F401  (fixture)
from test_manager_agent import SONNET, state_of

from mifal.runtime.manager import apply, digest, store
from mifal.runtime.manager.sweep import sweep_once
from mifal.schemas import RepoSettings
from mifal.schemas.settings import ManagerSettings
from mifal.settings import save_repo_settings

TODAY = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)
YESTERDAY = TODAY - timedelta(days=1)


def configure(ctx, now=TODAY, digest_on=True):
    save_repo_settings(ctx.project, RepoSettings(manager=ManagerSettings(enabled=True, digest=digest_on)))
    clock = {"now": now}
    ctx.runtime.manager_clock = lambda: clock["now"]
    return clock


def busy_yesterday(ctx):
    d = store.add_event(ctx.engine, "decision", "a", at=YESTERDAY, problem_key="k1", ticket=1,
                        data={"model": SONNET, "cost_usd": 0.4, **decision()})
    store.add_event(ctx.engine, "action", "Manager did: Resume", at=YESTERDAY, problem_key="k1", ticket=1,
                    data={"auto": True, "decision": d})


def digest_items(env):
    return [i for i in env.hub.attention().items if i.problem_key and i.problem_key.startswith("digest:")]


def test_it_is_off_by_default_and_sends_nothing(env, ctx):
    configure(ctx, digest_on=False)
    busy_yesterday(ctx)
    assert digest.maybe_send(ctx.runtime) is False
    assert digest_items(env) == [] and not store.events_of(ctx.engine, kinds=["digest"])


def test_it_sends_one_inbox_item_and_one_message_with_the_counts(env, ctx):
    configure(ctx)
    busy_yesterday(ctx)
    assert digest.maybe_send(ctx.runtime) is True
    (item,) = digest_items(env)
    assert item.kind == "manager" and item.options == []
    assert item.summary == "Manager, 2026-12-04: handled alone 1 · waiting for you 0 · cost $0.40"
    env.push()
    (msg,) = [m for m in env.fake.sent(ALLOWED) if "handled alone" in m["text"]]  # the action itself has its own message
    assert "handled alone 1 · waiting for you 0 · cost $0.40" in msg["text"]
    assert [b["text"] for b in env.buttons(msg)] == ["🚫 Dismiss"]


def test_it_goes_out_once_a_day_and_not_before_eight(env, ctx):
    clock = configure(ctx, now=TODAY.replace(hour=7))
    busy_yesterday(ctx)
    assert digest.maybe_send(ctx.runtime) is False  # too early
    clock["now"] = TODAY
    assert digest.maybe_send(ctx.runtime) is True
    assert digest.maybe_send(ctx.runtime) is False  # already today
    assert len(store.events_of(ctx.engine, kinds=["digest"])) == 1
    clock["now"] = TODAY + timedelta(days=1)
    store.add_event(ctx.engine, "action", "Manager did: Resume", at=TODAY, problem_key="k2", ticket=2, data={"auto": True})
    assert digest.maybe_send(ctx.runtime) is True  # the next day has its own


def test_a_quiet_day_sends_nothing(env, ctx):
    configure(ctx)
    assert digest.maybe_send(ctx.runtime) is False
    assert digest_items(env) == []
    busy_yesterday(ctx)
    assert digest.maybe_send(ctx.runtime) is False  # the day is spent: it was checked and had nothing to say


def test_the_item_stays_until_dismissed_and_a_sweep_does_not_resolve_it(env, ctx):
    configure(ctx)
    busy_yesterday(ctx)
    digest.maybe_send(ctx.runtime)
    key = digest_items(env)[0].problem_key
    ctx.runtime.manager_attention = lambda: []
    sweep_once(ctx.runtime)
    assert state_of(ctx.engine, key) == "waiting_owner" and len(digest_items(env)) == 1
    assert apply.dismiss(ctx, key) == "Dismissed. The manager will not suggest this again for this cause."
    assert digest_items(env) == []
