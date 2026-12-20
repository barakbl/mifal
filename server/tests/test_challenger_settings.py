"""The Challenger's contract (#1205): its toggle and its global settings. No sleep, no runtime loop."""

from __future__ import annotations

import pytest
from api_helpers import ctx_of
from pydantic import ValidationError

from mifal import features
from mifal.schemas import ChallengerSettings, GlobalSettings
from mifal.settings import load_global_settings

NAME = "mifal-1204-challenger"


def test_the_defaults_are_the_contract_values():
    c = GlobalSettings().challenger
    assert (c.weekly_cap_usd, c.look_max_usd, c.model, c.effort) == (25.0, 1.0, "claude-opus-5-5", "high")
    assert (c.own_actions_per_week, c.owner_cards_open_max) == (5, 3)


def test_the_toggle_is_declared():
    assert NAME in {f.name for f in features.FEATURES}


@pytest.mark.parametrize("bad", [{"weekly_cap_usd": -1}, {"look_max_usd": -0.5}, {"own_actions_per_week": -1},
                                 {"owner_cards_open_max": -1}])
def test_a_negative_amount_is_refused_in_the_error_next_form(bad):
    with pytest.raises(ValidationError) as e:
        ChallengerSettings(**bad)
    assert "error:" in str(e.value) and "next:" in str(e.value)


def test_a_look_above_the_cap_is_refused_and_equal_is_allowed():
    with pytest.raises(ValidationError) as e:
        ChallengerSettings(weekly_cap_usd=25, look_max_usd=30)
    assert "look_max_usd is above weekly_cap_usd" in str(e.value) and "next:" in str(e.value)
    assert ChallengerSettings(weekly_cap_usd=5, look_max_usd=5).look_max_usd == 5


def test_a_bad_model_is_refused():
    with pytest.raises(ValidationError):
        ChallengerSettings(model="not a model!")


def test_the_api_round_trips_the_settings(client):
    got = client.get("/api/settings").json()
    assert got["challenger"]["weekly_cap_usd"] == 25
    new = {**got["challenger"], "weekly_cap_usd": 40, "look_max_usd": 2, "effort": "medium", "own_actions_per_week": 2,
           "owner_cards_open_max": 1, "model": "claude-sonnet-5-5"}
    assert client.put("/api/settings", json={**got, "challenger": new}).status_code == 200
    assert client.get("/api/settings").json()["challenger"] == new
    assert load_global_settings(ctx_of(client).project.home).challenger.weekly_cap_usd == 40


@pytest.mark.parametrize("bad", [{"weekly_cap_usd": -1}, {"look_max_usd": 99}])
def test_the_api_answers_422_with_next(client, bad):
    got = client.get("/api/settings").json()
    r = client.put("/api/settings", json={**got, "challenger": {**got["challenger"], **bad}})
    assert r.status_code == 422 and "next:" in r.text
