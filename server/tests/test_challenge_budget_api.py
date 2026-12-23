"""GET /challenges/budget (#1212): the shape the page reads, the refusal reason and the toggle."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from api_helpers import R, ctx_of

from mifal import challenge_budget as cb
from mifal import challenges as ch
from mifal import features
from mifal.api import challenge_routes
from mifal.home import Home, home_dir, load_global_settings

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
URL = f"{R}/challenges/budget"


@pytest.fixture
def on(monkeypatch):
    features.set_feature(Home(home_dir()), ch.TOGGLE, "on", by="test")
    monkeypatch.setattr(challenge_routes, "_now", lambda: NOW)


def test_the_budget_shape_and_types(client, on):
    body = client.get(URL).json()
    assert set(body) == {
        "week", "week_starts_at", "resets_at", "cap_usd", "spent_usd", "reserved_usd", "remaining_usd", "by_kind",
        "by_challenge", "by_billing", "kinds", "blocked", "weeks", "ledger", "cost_estimates",
    }
    assert body["week"] == "2026-W51" and body["cap_usd"] == 25.0 and body["spent_usd"] == 0
    assert body["remaining_usd"] == 25.0 and body["blocked"] is None
    assert body["resets_at"].startswith("2026-12-21T00:00:00")
    assert set(body["by_kind"]) == {"look", "fact_check", "guess", "other"} and body["by_challenge"] == []
    assert set(body["by_billing"]) == {"api", "subscription"}
    assert len(body["weeks"]) == 8 and body["weeks"][-1]["week"] == "2026-W51" and body["weeks"][0]["week"] == "2026-W44"
    assert set(body["weeks"][0]) == {"week", "starts_at", "spent_usd"}


def test_spend_by_kind_and_challenge_and_the_readable_block_at_the_cap(client, on):
    c = ctx_of(client)
    h = c.project.home
    cb.reserve(c.engine, "a", 1.0, 25.0, NOW, kind="look", challenge_id=3, home=h)
    cb.book(c.engine, "a", 0.5, NOW, home=h)
    cb.reserve(c.engine, "b", 24.5, 25.0, NOW, kind="guess", home=h)
    body = client.get(URL).json()
    assert body["spent_usd"] == 25.0 and body["reserved_usd"] == 24.5 and body["remaining_usd"] == 0
    assert body["by_kind"]["look"] == 0.5 and body["by_kind"]["guess"] == 24.5
    assert {(x["challenge_id"], x["spent_usd"]) for x in body["by_challenge"]} == {(3, 0.5), (None, 24.5)}
    assert body["blocked"]["reason"] == "budget_cap"
    assert body["blocked"]["message"].startswith("error: ") and "next:" in body["blocked"]["message"]
    assert body["weeks"][-1]["spent_usd"] == 25.0
    ledger = body["ledger"]
    assert len(ledger) == 2
    assert {(r["kind"], r["status"], r["amount_usd"], r["challenge_id"]) for r in ledger} == {
        ("look", "booked", 0.5, 3), ("guess", "reserved", 24.5, None)}
    assert set(ledger[0]) == {"at", "kind", "status", "billing", "amount_usd", "challenge_id", "title", "model"}
    assert {r["model"] for r in ledger} == {load_global_settings(ctx_of(client).project.home).challenger.model}  # #1312 D20: the model paid work runs on


def test_the_budget_is_404_feature_off_when_the_toggle_is_off(client):
    r = client.get(URL)
    assert r.status_code == 404 and r.json()["reason"] == "feature_off"
