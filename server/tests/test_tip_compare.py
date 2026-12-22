"""Issue #1309: the Inbox reminder when the effort comparison has 40 finished runs in each hard group."""

from __future__ import annotations

import pytest
from api_helpers import R, ctx_of
from tip_helpers import make_run

from mifal import dashboard_effort


@pytest.fixture(autouse=True)
def _fresh_cache():
    dashboard_effort.clear_cache()
    yield
    dashboard_effort.clear_cache()


def reminders(client) -> list[dict]:
    r = client.get("/api/attention", params={"repo": "test"})
    assert r.status_code == 200
    return [i for i in r.json()["items"] if i["kind"] == "tip_compare"]


def fill(client, high: int, medium: int, start: int = 1) -> None:
    ctx = ctx_of(client)
    for n in range(start, start + high):
        make_run(ctx, n, tip=("opus", "high"), group="high", ran="high")
    for n in range(start + 1000, start + 1000 + medium):
        make_run(ctx, n, tip=("opus", "high"), group="medium", ran="medium")


def test_the_item_comes_at_40_runs_in_each_group_and_not_at_39(client):
    fill(client, 40, 39)
    assert reminders(client) == []
    make_run(ctx_of(client), 5000, tip=("opus", "high"), group="medium", ran="medium")
    items = reminders(client)
    assert len(items) == 1
    item = items[0]
    assert item["summary"] == "The effort comparison has enough runs: look at the result."
    assert item["link"] == "/dashboard?repo=test#model-tips" and item["repo"] == "test"
    assert reminders(client)[0]["id"] == item["id"]  # one item, the same one on every call


def test_the_other_group_counts_too(client):
    fill(client, 39, 40)
    assert reminders(client) == []


def test_it_stays_away_after_it_was_dismissed_even_with_more_runs(client):
    fill(client, 40, 40)
    assert len(reminders(client)) == 1
    assert client.post(f"{R}/tip-compare/dismiss").status_code == 204
    assert reminders(client) == []
    fill(client, 5, 5, start=3000)
    assert reminders(client) == []
    assert client.post(f"{R}/tip-compare/dismiss").status_code == 204  # dismissing again is harmless
    assert reminders(client) == []


def test_easy_runs_and_owner_changes_do_not_count(client):
    ctx = ctx_of(client)
    fill(client, 39, 39)
    for n in range(2000, 2010):
        make_run(ctx, n, tip=("sonnet", "medium"), group="easy", ran="medium")
        make_run(ctx, n + 100, tip=("opus", "high"), group="high", ran="high", changed=True)
    assert reminders(client) == []
