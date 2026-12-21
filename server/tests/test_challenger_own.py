"""`GET /api/dashboard/challenger/own` (#1203): the Challenger's own numbers over the selected repos, the oldest card
waiting and the gains kept apart. Rows are written straight into the stores; the clock is the query's own `now`."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from api_helpers import app_client, ctx_of
from cli_helpers import make_git_repo
from sqlmodel import Session

from mifal import challenger_numbers, features
from mifal.config import load_project
from mifal.db import ChallengeEffectRow, ChallengeRow
from mifal.schemas import AddRepoRequest

TOGGLE = "mifal-1204-challenger"
NOW = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)


def card(ctx, *, state: str, outcome: str | None = None, days_ago: int = 1, cost: float | None = None,
         unit: str = "$ a week", effect: str | None = None) -> None:
    at = (NOW - timedelta(days=days_ago)).isoformat()
    with Session(ctx.engine) as s:
        row = ChallengeRow(target="brain", kind="B1", subject=f"n{days_ago}{state}", title="Q?", state=state,
                           outcome=outcome, cost_amount=cost, cost_unit=unit, created_at=at, updated_at=at)
        s.add(row)
        s.commit()
        s.refresh(row)
        if effect is not None:
            s.add(ChallengeEffectRow(challenge_id=row.id, status=effect, applied_at=at, due_at=at))
            s.commit()


@pytest.fixture
def on(tmp_path, web_dist):
    project = load_project(make_git_repo(tmp_path / "repo", origin=True))
    with app_client(project, web_dist) as c:
        features.set_feature(ctx_of(c).project.home, TOGGLE, "on")
        yield c


def test_off_is_404_feature_off(tmp_path, web_dist):
    project = load_project(make_git_repo(tmp_path / "repo", origin=True))
    with app_client(project, web_dist) as c:
        r = c.get("/api/dashboard/challenger/own")
        assert r.status_code == 404 and r.json()["reason"] == "feature_off"


def test_bad_days_is_422(on):
    assert on.get("/api/dashboard/challenger/own", params={"days": 0}).status_code == 422


def test_empty_has_no_oldest_and_no_gains(on):
    body = on.get("/api/dashboard/challenger/own").json()
    assert body["opened"] == 0 and body["oldest_waiting_days"] is None
    assert body["gains"] == {"measured_usd_week": 0.0, "estimated_usd_week": 0.0}


def test_gains_are_kept_apart_and_oldest_waiting(on):
    ctx = ctx_of(on)
    card(ctx, state="closed", outcome="worked", cost=40.0, effect="worked", days_ago=3)
    card(ctx, state="applied", cost=10.0, effect="pending", days_ago=2)
    card(ctx, state="applied", cost=2.0, unit="$ a day", days_ago=5)
    card(ctx, state="applied", cost=9.0, unit="tokens a run", days_ago=6)
    card(ctx, state="your_call", days_ago=4)
    card(ctx, state="your_call", days_ago=1)
    body = challenger_numbers.own(on.app.state.hub, [], 30, NOW).model_dump()
    assert body["gains"] == {"measured_usd_week": 40.0, "estimated_usd_week": 24.0}
    assert body["oldest_waiting_days"] == 4 and body["opened"] == 6


def test_sums_over_two_repos_and_filters_by_repo(on, tmp_path):
    other = load_project(make_git_repo(tmp_path / "b", origin=True))
    on.portal.call(on.app.state.hub.add, AddRepoRequest(path=str(other.root), id="b", explore=False))
    card(ctx_of(on), state="your_call", days_ago=2)
    card(ctx_of(on, "b"), state="your_call", days_ago=6)
    hub = on.app.state.hub
    assert challenger_numbers.own(hub, [], 30, NOW).opened == 2
    assert challenger_numbers.own(hub, [], 30, NOW).oldest_waiting_days == 6
    mine = challenger_numbers.own(hub, ["test"], 30, NOW)
    assert mine.opened == 1 and mine.oldest_waiting_days == 2
    http = on.get("/api/dashboard/challenger/own", params={"repo": "b"}).json()
    assert http["opened"] == 1 and set(http) >= {"hit_rate", "gains", "oldest_waiting_days"}
