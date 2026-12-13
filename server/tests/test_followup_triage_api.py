"""Follow-up triage API (#253): the "Closed by triage" list, reopen, the 7-day summary and the repo switch."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from api_helpers import R, app_client, ctx_of
from cli_helpers import make_git_repo
from sqlmodel import Session

from mifal import followup_triage as ft
from mifal.config import load_project
from mifal.db import FollowUp
from mifal.runtime.sync import Syncer
from mifal.settings import set_setting
from test_followup_triage import MON


@pytest.fixture
def client(tmp_path, web_dist, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.setenv("MIFAL_RUNTIME", "1")
    monkeypatch.setenv("MIFAL_POLL_INTERVAL_S", "5")

    async def keep_rows(*_a):
        return None

    monkeypatch.setattr(Syncer, "_refresh_closed", keep_rows)
    root = make_git_repo(tmp_path / "repo", origin=True)
    with app_client(load_project(root), web_dist) as c:
        yield c


def seed(c, summary, **kw) -> int:
    with Session(ctx_of(c).engine) as s:
        row = FollowUp(summary=summary, reviewer="Code review", run_ticket="7", run_seq=1, **kw)
        s.add(row)
        s.commit()
        s.refresh(row)
        return row.id


def test_triaged_rows_carry_the_closing_date(client):
    gone = seed(client, "gone", status="closed", closed_by="triage", closed_reason="file removed",
                closed_at=datetime(2026, 3, 4, 5, 6, 7, tzinfo=UTC))
    by_hand = seed(client, "by hand", status="closed", closed_at=datetime(2026, 3, 5, tzinfo=UTC))
    triaged = client.get(f"{R}/follow-ups?status=triaged").json()
    assert [(v["id"], v["closed_at"]) for v in triaged] == [(gone, "2026-03-04T05:06:07Z")]
    assert by_hand and client.post(f"{R}/follow-ups/{gone}/reopen").json()["closed_at"] is None


def test_triaged_filter_lists_closed_rows_with_the_reason_and_reopen_restores_them(client):
    gone = seed(client, "gone", status="closed", closed_by="triage", closed_reason="file removed", seen=3)
    manual = seed(client, "by hand", status="closed")
    pending = seed(client, "open")
    assert [v["id"] for v in client.get(f"{R}/follow-ups").json()] == [pending]
    triaged = client.get(f"{R}/follow-ups?status=triaged").json()
    assert [(v["id"], v["closed_reason"], v["seen"]) for v in triaged] == [(gone, "file removed", 3)]
    assert client.post(f"{R}/follow-ups/{manual}/reopen").status_code == 409
    assert client.post(f"{R}/follow-ups/999/reopen").status_code == 404
    resp = client.post(f"{R}/follow-ups/{gone}/reopen")
    assert resp.status_code == 200 and resp.json()["status"] == "pending" and resp.json()["closed_reason"] is None
    assert client.get(f"{R}/follow-ups?status=triaged").json() == []
    assert client.post(f"{R}/follow-ups/{gone}/reopen").status_code == 409


def test_triage_summary_and_high_badge(client):
    assert client.get(f"{R}/follow-ups/triage-summary").json() == {
        "duplicates_merged": 0, "closed_removed": 0, "closed_changed": 0, "cleanup_tickets": 0, "high_pending": 0,
    }
    seed(client, "important", impact="high")
    state: dict = {}
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    ft._record(state, now, "duplicates", 12)
    ft._record(state, now, "closed_changed", 31)
    set_setting(ctx_of(client).engine, ft.SETTING_KEY, state)
    body = client.get(f"{R}/follow-ups/triage-summary").json()
    assert (body["duplicates_merged"], body["closed_changed"], body["high_pending"]) == (12, 31, 1)


def test_cleanup_switch_and_weekday_round_trip(client):
    eff = client.get(f"{R}/settings").json()["effective"]
    assert eff["follow_up_cleanup"] is True and eff["follow_up_cleanup_day"] == "mon"
    put = client.put(f"{R}/settings", json={"follow_up_cleanup": False, "follow_up_cleanup_day": "fri"})
    assert put.status_code == 200, put.text
    eff = client.get(f"{R}/settings").json()["effective"]
    assert eff["follow_up_cleanup"] is False and eff["follow_up_cleanup_day"] == "fri"
    assert client.put(f"{R}/settings", json={"follow_up_cleanup_day": "someday"}).status_code == 422
