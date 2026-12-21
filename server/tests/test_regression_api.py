"""#1215: the routes of the cause of a bug: read, confirm, change, not a regression; 404 while the toggle is off."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from api_helpers import R, add_issue, ctx_of
from sqlmodel import Session

from mifal import challenges as ch
from mifal import features
from mifal.api import challenge_routes
from mifal.db import IssueRow, RegressionRow
from mifal.home import Home, home_dir

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
URL = f"{R}/challenges/regressions"


@pytest.fixture
def on(monkeypatch):
    features.set_feature(Home(home_dir()), ch.TOGGLE, "on", by="test")
    monkeypatch.setattr(challenge_routes, "_now", lambda: NOW)


def _seed(client, guess: bool = True) -> None:
    engine = ctx_of(client).engine
    add_issue(engine, 50, title="It crashes")
    add_issue(engine, 3, title="The ticket", state="closed")
    add_issue(engine, 4, title="Another", state="closed")
    with Session(engine) as s:
        s.add(RegressionRow(
            number=50, candidates_json=json.dumps([{"ticket": 3, "pr": 5, "sha": "a" * 40, "files": ["app.py"], "reason": "r"}]),
            guess_json=json.dumps({"ticket": 3, "why": "it changed the line", "cost_usd": 0.01}) if guess else None,
            computed_at=NOW.isoformat()))
        s.commit()


def test_the_read_shape(client, on):
    _seed(client)
    body = client.get(f"{URL}/50").json()
    assert set(body) == {"number", "caused_by", "source", "candidates", "guess", "blocked", "computed_at", "events"}
    assert body["caused_by"] is None and body["guess"]["ticket"] == 3 and body["candidates"][0]["pr"] == 5
    assert client.get(f"{URL}/999").status_code == 404


def test_confirm_change_and_not_a_regression_are_stored_and_evented(client, on):
    _seed(client)
    r = client.post(f"{URL}/50/confirm")
    assert r.status_code == 200 and r.json() == {"number": 50, "caused_by": 3, "source": "owner"}
    assert client.post(f"{URL}/50/change", json={"ticket": 4}).json()["caused_by"] == 4
    assert client.post(f"{URL}/50/change", json={"ticket": 50}).status_code == 422
    r = client.post(f"{URL}/50/not-regression")
    assert r.json() == {"number": 50, "caused_by": 0, "source": "owner"}
    body = client.get(f"{URL}/50").json()
    assert (body["caused_by"], body["source"]) == (0, "owner")
    assert [e["kind"] for e in body["events"]] == ["confirmed", "changed", "not_regression"]
    with Session(ctx_of(client).engine) as s:
        assert s.get(IssueRow, 50).caused_by == 0  # type: ignore[union-attr]


def test_a_bad_change_and_a_confirm_without_a_guess_are_refused_in_one_line(client, on):
    _seed(client, guess=False)
    r = client.post(f"{URL}/50/confirm")
    assert r.status_code == 409 and "error:" in r.json()["detail"] and "next:" in r.json()["detail"]
    assert client.post(f"{URL}/50/change", json={"ticket": 777}).status_code == 422


def test_every_route_is_a_404_while_the_toggle_is_off(client):
    _seed(client)
    for r in (client.get(f"{URL}/50"), client.post(f"{URL}/50/confirm"), client.post(f"{URL}/50/not-regression"),
              client.post(f"{URL}/50/change", json={"ticket": 3})):
        assert r.status_code == 404 and r.json()["reason"] == "feature_off"
