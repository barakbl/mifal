"""The manager's activity log API (#414, docs/manager.md, "Visibility"): filters, paging, what an entry shows and the
per-day summary. Events are written straight to the store; a fixed clock; no agent."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from api_helpers import ctx_of, save_workflow
from test_manager_agent import SONNET, switch_on, waiting

from mifal.runtime.manager import store
from mifal.settings import load_repo_settings

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
URL = "/api/repos/test/manager"


@pytest.fixture
def ctx(client):
    c = ctx_of(client)
    save_workflow(c.project, c.engine, "default", activate=True)
    c.runtime.manager_clock = lambda: NOW
    return c


def add(ctx, kind, *, at=NOW, key="k1", ticket=1, text="x", **data) -> int:
    return store.add_event(ctx.engine, kind, text, at=at, problem_key=key, ticket=ticket, data=data)


def ids(client, query="") -> list[int]:
    res = client.get(f"{URL}/events{query}")
    assert res.status_code == 200
    return [e["id"] for e in res.json()]


def test_the_default_is_newest_first_and_the_filters_narrow(client, ctx):
    a = add(ctx, "detected")
    b = add(ctx, "decision", cost_usd=0.1, model=SONNET)
    c = add(ctx, "action", auto=True, action="resume")
    d = add(ctx, "action", auto=False, action="resume", key="k2", ticket=2)
    e = add(ctx, "owner_choice", key="k2", ticket=2)
    assert ids(client) == [e, d, c, b, a]
    assert ids(client, "?kind=action") == [d, c]
    assert ids(client, "?auto=true") == [c]
    assert ids(client, "?auto=false") == [e, d, b, a]
    assert ids(client, "?ticket=2") == [e, d]
    assert ids(client, "?kind=action&ticket=1") == [c]


def test_needs_me_keeps_the_events_of_problems_that_wait_for_the_owner(client, ctx):
    switch_on(ctx.project)
    key = waiting(ctx, key="waits", ticket=5)  # a detected + a decision event, state waiting_owner
    other = add(ctx, "detected", key="elsewhere", ticket=6)
    mine = ids(client, "?needs_me=true")
    assert mine and other not in mine
    assert {e["problem_key"] for e in client.get(f"{URL}/events?needs_me=true").json()} == {key}


def test_before_id_pages_without_a_gap_or_a_repeat(client, ctx):
    made = [add(ctx, "detected", text=f"e{i}") for i in range(5)]
    first = ids(client, "?limit=2")
    second = ids(client, f"?limit=2&before_id={first[-1]}")
    third = ids(client, f"?limit=2&before_id={second[-1]}")
    assert first + second + third == list(reversed(made))
    assert ids(client, f"?before_id={made[0]}") == []


def test_an_action_shows_the_model_and_cost_of_its_decision(client, ctx):
    d = add(ctx, "decision", model=SONNET, cost_usd=0.25)
    add(ctx, "action", auto=True, decision=d, action="resume")
    body = client.get(f"{URL}/events?kind=action").json()[0]
    assert body["data"]["model"] == SONNET and body["data"]["cost_usd"] == 0.25


def test_the_summary_counts_each_day(client, ctx):
    yesterday = NOW - timedelta(days=1)
    add(ctx, "decision", at=yesterday, cost_usd=0.2)
    add(ctx, "decision", at=yesterday, cost_usd=0.05, key="k2")
    add(ctx, "action", at=yesterday, auto=True)
    add(ctx, "action", at=yesterday, auto=True, undone=7)  # taken back: not handled
    add(ctx, "action", at=yesterday, auto=False)  # the owner's click: not "alone"
    add(ctx, "decision", cost_usd=0.1)
    add(ctx, "action", auto=True, key="k3")
    add(ctx, "action", auto=True, key="k4")
    switch_on(ctx.project)
    waiting(ctx, key="waits", ticket=5)  # decided "now" by the fixture clock
    res = client.get(f"{URL}/summary?days=7")
    assert res.status_code == 200
    days = {d["day"]: d for d in res.json()}
    assert [d["day"] for d in res.json()] == ["2026-12-05", "2026-12-04"]
    assert days["2026-12-04"] == {"day": "2026-12-04", "handled_alone": 1, "waiting": 0, "cost_usd": 0.25}
    assert days["2026-12-05"]["handled_alone"] == 2 and days["2026-12-05"]["waiting"] == 1
    assert days["2026-12-05"]["cost_usd"] == pytest.approx(0.1)


def test_the_summary_leaves_out_old_days_and_always_has_today(client, ctx):
    add(ctx, "decision", at=NOW - timedelta(days=30), cost_usd=1.0)
    body = client.get(f"{URL}/summary?days=7").json()
    assert body == [{"day": "2026-12-05", "handled_alone": 0, "waiting": 0, "cost_usd": 0.0}]


def test_the_digest_setting_is_off_by_default_and_survives_a_save(client, ctx):
    from mifal.settings import load_manager

    assert load_repo_settings(ctx.project).manager.digest is None  # a repo override: empty inherits
    assert load_manager(ctx.project).digest is False
    switch_on(ctx.project)
    from mifal.schemas import RepoSettings
    from mifal.schemas.settings import ManagerSettings
    from mifal.settings import save_repo_settings

    save_repo_settings(ctx.project, RepoSettings(manager=ManagerSettings(digest=True)))
    assert load_repo_settings(ctx.project).manager.digest is True  # a lone `digest: true` is an override, not dropped

<<<<<<< HEAD
=======


def test_a_digest_row_is_not_counted_as_waiting_nor_listed_under_needs_me(client, ctx):
    from sqlmodel import Session

    from mifal.db import ManagerProblemRow

    eid = add(ctx, "digest", key="digest:2026-12-05")
    with Session(ctx.engine) as s:
        s.merge(ManagerProblemRow(
            key="digest:2026-12-05", kind=store.DIGEST_KIND, first_seen=store.stamp(NOW), last_seen=store.stamp(NOW),
            state="waiting_owner", last_decision_id=eid, summary="d",
        ))
        s.commit()
    assert eid not in ids(client, "?needs_me=true")
    assert client.get(f"{URL}/status").json()["waiting"] == 0


def test_the_summary_is_a_503_when_the_runtime_is_disabled(client, ctx):
    ctx.runtime = None
    assert client.get(f"{URL}/summary").status_code == 503
>>>>>>> origin/main
