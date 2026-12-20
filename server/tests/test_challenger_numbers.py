"""The five Challenger numbers of the dashboard (#1214): clean pass rate, rework share, cost per merged ticket, brain
weight, runs that needed help. Fixed `from`/`to`, no clock, no sleeps."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from api_helpers import app_client, ctx_of
from cli_helpers import make_git_repo
from sqlmodel import Session, select
from test_scorecard import clean_steps, run, seed, step

from mifal import brain, features
from mifal.config import load_project
from mifal.db import RunRow
from mifal.runtime.manager import store
from mifal.runtime.paths import BRAIN_JSON, RuntimePaths
from mifal.schemas import AddRepoRequest
from mifal.schemas.run_origin import RunActor
from mifal.settings import load_settings

TOGGLE = "mifal-1204-challenger"
FROM = "2026-12-07T00:00:00Z"
TO = "2026-12-21T00:00:00Z"


def utc(day: int, hour: int = 12, month: int = 12) -> datetime:
    return datetime(2026, month, day, hour, tzinfo=timezone.utc)


def put(ctx, ticket: int, at: datetime, *, seq: int = 1, merged: bool = True, steps=None, **kw):
    """One run of a ticket that finished at `at`; merged = its PR merged then."""
    paths = RuntimePaths(ctx.project)
    rec = run(steps or clean_steps(), ticket=str(ticket), seq=seq, status="succeeded" if merged else "failed", **kw)
    rec.created_at, rec.finished_at = (at - timedelta(minutes=30)).isoformat(), at.isoformat()
    seed(paths, ctx.engine, rec)
    if merged:
        with Session(ctx.engine) as s:
            row = s.exec(select(RunRow).where(RunRow.ticket == str(ticket), RunRow.seq == seq)).one()
            row.pr_state, row.pr_merged_at, row.pr_number = "merged", at.isoformat(), ticket
            s.add(row)
            s.commit()
    return rec


def brain_json(ctx, ticket: int, data: dict) -> None:
    d = RuntimePaths(ctx.project).step_dir(str(ticket), 1, "02-coder")
    d.mkdir(parents=True, exist_ok=True)
    (d / BRAIN_JSON).write_text(json.dumps(data))


def get(c, **params):
    return c.get("/api/dashboard/challenger", params={"from": FROM, "to": TO, **params})


def scope(body: dict, repo: str) -> dict:
    return next(s for s in body["scopes"] if s["repo"] == repo)


@pytest.fixture
def on(tmp_path, web_dist):
    project = load_project(make_git_repo(tmp_path / "repo", origin=True))
    with app_client(project, web_dist) as c:
        features.set_feature(ctx_of(c).project.home, TOGGLE, "on")
        yield c


def test_off_nothing_is_computed(tmp_path, web_dist):
    project = load_project(make_git_repo(tmp_path / "repo", origin=True))
    with app_client(project, web_dist) as c:
        r = get(c)
        assert r.status_code == 404 and r.json()["reason"] == "feature_off"


def test_bad_bucket_tz_and_window_are_422(on):
    assert get(on, bucket="month").status_code == 422
    assert get(on, tz="Nowhere/Land").status_code == 422
    assert on.get("/api/dashboard/challenger", params={"from": TO, "to": FROM}).status_code == 422


def test_the_five_numbers_for_one_repo_and_for_all(on, tmp_path):
    a = ctx_of(on)
    other = load_project(make_git_repo(tmp_path / "b", origin=True))
    on.portal.call(on.app.state.hub.add, AddRepoRequest(path=str(other.root), id="b", explore=False))
    b = ctx_of(on, "b")
    vault = brain.brain_dir(load_settings(a.project).brain_dir)
    vault.mkdir(parents=True, exist_ok=True)
    (vault / "one.md").write_text("# one\n")
    (vault / "two.md").write_text("# two\n")

    for n in range(1, 9):  # 8 clean passes
        put(a, n, utc(10))
    three_rounds = [step(1, "planner", "Planner"), step(2, "coder", "Coder"), step(3, "reviewer", "Code review"),
                    step(4, "coder", "Coder"), step(5, "reviewer", "Code review"),
                    step(6, "coder", "Coder"), step(7, "reviewer", "Code review")]
    for n in (9, 10):  # three review rounds: 7 spent, 4 of it rework
        put(a, n, utc(11), steps=three_rounds)
    put(a, 11, utc(9), merged=False)
    put(a, 11, utc(12), seq=2, started_by=RunActor(kind="owner", actor="me", action="retry"))
    put(a, 12, utc(1, month=11), seq=1, merged=False)  # outside the window, still counted in the cost
    put(a, 12, utc(8), seq=2, merged=False)
    put(a, 12, utc(13), seq=3)
    store.add_event(a.engine, "action", "reran the checks", at=utc(10, 12), ticket=3)  # run 3 needed help
    brain_json(a, 1, {"bytes": 1000, "injected": ["a", "b", "c"], "reasons": {"a": "failure", "b": "paths", "c": "x"}})
    brain_json(a, 2, {"bytes": 3000, "injected": ["d"]})
    for n in (101, 102, 103):  # the previous window: 3 merged tickets
        put(a, n, utc(1))
    for n in (201, 202, 203):  # another repo, 3 merged tickets
        put(b, n, utc(15))

    body = get(on).json()
    mine = scope(body, "test")
    cur = mine["current"]
    assert body["min_tickets"] == 10 and [s["repo"] for s in body["scopes"]] == ["all", "test", "b"]
    assert cur["state"] == "ok" and cur["merged_tickets"] == 12
    assert cur["clean_pass_rate"] == round(7 / 12, 4)  # tickets 1-8 but 3, which a manager action helped
    # every run of every ticket: 8*4 + 2*7 + (4+4) + (4+4+4)
    assert cur["cost_per_ticket_usd"] == round(66 / 12, 4)
    # rework: 2*4 for the review rounds, a rerun is all rework: 11/2 (4), 12/2 (4) and 12/3 (4); the failed first runs
    # are in the total, their rework is what the scorecard says
    cards = {(t, s): json.loads(r.data_json) for t, s, r in _cards(a)}
    rework = sum(c["rework"]["cost_usd"] for k, c in cards.items() if k[0] in {str(n) for n in range(1, 13)})
    assert cur["rework_share"] == round(rework / 66, 4) and rework >= 8 + 12
    assert cur["brain"] == {"notes": 2, "mean_bytes_per_prompt": 2000.0, "reasoned_share": 0.5}
    # finished in the window: 8 + 2 + (11: seq1 + seq2) + (12: seq2 + seq3) = 14 runs; ticket 3 and the owner rerun helped
    assert cur["runs"] == 14 and cur["needed_help_share"] == round(2 / 14, 4)
    prev = mine["previous"]
    assert prev["state"] == "not_enough_data" and prev["merged_tickets"] == 3 and prev["clean_pass_rate"] is None
    assert prev["brain"] == {"notes": None, "mean_bytes_per_prompt": None, "reasoned_share": None}

    everyone = scope(body, "all")["current"]
    assert everyone["merged_tickets"] == 15 and everyone["brain"]["notes"] == 2  # one shared vault counted once
    assert everyone["clean_pass_rate"] == round(10 / 15, 4)
    small = scope(body, "b")["current"]
    assert small["state"] == "not_enough_data" and small["merged_tickets"] == 3
    assert small["cost_per_ticket_usd"] is None and small["needed_help_share"] is None


def _cards(ctx):
    from mifal.db import ScorecardRow

    with Session(ctx.engine) as s:
        return [(r.ticket, r.seq, r) for r in s.exec(select(ScorecardRow)).all()]


@pytest.mark.parametrize("count,state", [(9, "not_enough_data"), (10, "ok")])
def test_ten_merged_tickets_is_the_least(on, count, state):
    a = ctx_of(on)
    for n in range(1, count + 1):
        put(a, n, utc(10))
    cur = scope(get(on).json(), "test")["current"]
    assert cur["state"] == state and cur["merged_tickets"] == count
    assert (cur["clean_pass_rate"] is None) == (state == "not_enough_data")


def test_the_cost_counts_every_run_of_the_ticket(on):
    a = ctx_of(on)
    for n in range(1, 11):
        put(a, n, utc(10))
    put(a, 1, utc(1, month=11), seq=1, merged=False)  # a failed first run, before the window (cost 4)
    put(a, 1, utc(10), seq=2)
    cur = scope(get(on).json(), "test")["current"]
    assert cur["merged_tickets"] == 10
    assert cur["cost_per_ticket_usd"] == round((9 * 4 + 4 + 4) / 10, 4)


def test_week_and_day_buckets_follow_the_time_zone(on):
    a = ctx_of(on)
    # Sunday 13 Dec 19:00 and Monday 14 Dec 01:00 in Los Angeles; both are Monday 14 Dec in UTC
    for n in range(1, 11):
        put(a, n, datetime(2026, 12, 14, 3, tzinfo=timezone.utc))
    for n in range(11, 21):
        put(a, n, datetime(2026, 12, 14, 9, tzinfo=timezone.utc))
    q = {"from": "2026-12-07T08:00:00Z", "to": "2026-12-21T07:00:00Z", "tz": "America/Los_Angeles"}
    week = scope(on.get("/api/dashboard/challenger", params=q).json(), "test")["series"]
    assert [p["merged_tickets"] for p in week] == [10, 10]
    assert [p["start"] for p in week] == ["2026-12-07T08:00:00+00:00", "2026-12-14T08:00:00+00:00"]
    day = scope(on.get("/api/dashboard/challenger", params={**q, "bucket": "day"}).json(), "test")["series"]
    assert len(day) == 14 and [p["merged_tickets"] for p in day if p["merged_tickets"]] == [10, 10]
    assert [i for i, p in enumerate(day) if p["merged_tickets"]] == [6, 7]
    assert all(p["state"] == "ok" for p in day if p["merged_tickets"])
    utc_week = scope(get(on).json(), "test")["series"]
    assert [p["merged_tickets"] for p in utc_week] == [0, 20]
