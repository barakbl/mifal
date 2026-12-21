"""The cost estimate of a Challenger card (#1289): the median of a ticket's runs, the line of each proposal, what the click
keeps, the real cost stored at the merge, the Budget line and one estimate per board. A fake `now`, made-up run records, no sleeps."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from api_helpers import R, ctx_of
from fastapi.testclient import TestClient
from sqlmodel import Session, select
from test_api_integration import live  # noqa: F401  (fixture)

from mifal import challenger_cost as cc
from mifal import challenger_followthrough as ft
from mifal import challenges as ch
from mifal import features
from mifal.db import ChallengeRow, RunRow, create_tables, make_engine
from mifal.home import Home, home_dir

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def engine(tmp_path):
    e = make_engine(tmp_path / "repo.db")
    create_tables(e)
    yield e
    e.dispose()


def run(engine, ticket, cost, *, seq=1, status="succeeded", kind="issue", days_ago=1.0, now=NOW):
    with Session(engine) as s:
        s.add(RunRow(ticket=str(ticket), seq=seq, kind=kind, status=status, cost_usd=cost,
                     finished_at=(now - timedelta(days=days_ago)).isoformat()))
        s.commit()


def tickets(engine, costs, start=100):
    for i, c in enumerate(costs):
        run(engine, start + i, c)


# ---- the number ------------------------------------------------------------------------------------


def test_median_and_the_middle_half(engine):
    tickets(engine, [1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
    e = cc.ticket_estimate(engine, NOW)
    assert e == {"median": 5.5, "low": 3.25, "high": 7.75, "n": 10}


def test_a_ticket_with_several_runs_counts_once_with_the_sum(engine):
    tickets(engine, [1] * 9)
    run(engine, 500, 2.0, seq=1)
    run(engine, 500, 3.0, seq=2, status="failed")
    run(engine, 500, 5.0, seq=3, kind="feedback")
    e = cc.ticket_estimate(engine, NOW)
    assert e["n"] == 10 and e["median"] == 1.0 and e["high"] == 1.0  # the tenth is one number, 2 + 3 + 5, not three
    assert cc.Estimates(engine, NOW).ticket()["n"] == 10


def test_a_ticket_without_a_succeeded_run_is_left_out(engine):
    tickets(engine, [1] * 9)
    run(engine, 600, 50.0, status="failed")
    assert cc.ticket_estimate(engine, NOW) is None  # still 9
    run(engine, 601, 1.0)
    assert cc.ticket_estimate(engine, NOW)["n"] == 10


def test_a_ticket_older_than_30_days_is_left_out(engine):
    tickets(engine, [1] * 9)
    run(engine, 700, 9.0, days_ago=31)
    assert cc.ticket_estimate(engine, NOW) is None
    run(engine, 701, 9.0, days_ago=29)
    assert cc.ticket_estimate(engine, NOW)["n"] == 10


def test_nine_tickets_are_not_enough_and_ten_are(engine):
    tickets(engine, [2] * 9)
    assert cc.ticket_estimate(engine, NOW) is None
    run(engine, 800, 2.0)
    assert cc.ticket_estimate(engine, NOW)["n"] == 10


def test_librarian_and_explore_runs_are_not_tickets(engine):
    tickets(engine, [1] * 9)
    run(engine, "brain-acme/app", 5.0)
    run(engine, "explore", 5.0)
    assert cc.ticket_estimate(engine, NOW) is None


@pytest.mark.parametrize("x,shown", [(3.27, "$3"), (1.99, "$2"), (1.94, "$1.90"), (2.0, "$2"), (1.82, "$1.80"), (0.2, "$0.20"), (5.27, "$5"), (4.1, "$4")])
def test_rounding(x, shown):
    assert cc.money(x) == shown


# ---- the line of each proposal ---------------------------------------------------------------------


def card(**kw) -> ChallengeRow:
    base = {"target": "brain", "kind": "B1", "state": "your_call", "proposal_kind": "ticket_draft"}
    return ChallengeRow(**(base | kw))


def est_of(engine, ticket=True, rewrite=None):
    e = cc.Estimates(engine, NOW)
    if rewrite is not None:
        e._rewrite = (rewrite,)  # noqa: SLF001
    return e


def test_a_ticket_card_says_about_and_the_range(engine):
    tickets(engine, [2, 3, 3, 3, 3, 3, 4, 4, 5, 5])
    assert cc.text_for(card(), cc.Estimates(engine, NOW)) == "About $3, usually $3 to $4. Based on 10 finished tickets in this repo."


def test_a_ticket_card_with_few_tickets_does_not_estimate(engine):
    tickets(engine, [3] * 9)
    assert cc.text_for(card(), cc.Estimates(engine, NOW)) == cc.NOT_ENOUGH


def test_a_rewrite_says_the_median_or_that_it_cannot(engine):
    c = card(proposal_kind="own_action", action="queue_rewrite")
    assert cc.text_for(c, est_of(engine, rewrite={"median": 0.2, "low": 0.1, "high": 0.3, "n": 6})) == "About $0.20, when the librarian rewrites it."
    assert cc.text_for(c, cc.Estimates(engine, NOW)) == cc.REWRITE_UNRECORDED  # the cost of a rewrite is not recorded


@pytest.mark.parametrize("action", ["retire_note", "filler_on", "filler_off"])
def test_an_own_action_without_a_model_is_free(engine, action):
    assert cc.text_for(card(proposal_kind="own_action", action=action), cc.Estimates(engine, NOW)) == "Free."


def test_a_setting_change_is_free_to_change(engine):
    assert cc.text_for(card(proposal_kind="setting_change"), cc.Estimates(engine, NOW)) == "Free to change. It may change what later runs cost."


def test_a_card_about_the_owner_or_without_a_proposal_has_no_line(engine):
    assert cc.text_for(card(target="owner"), cc.Estimates(engine, NOW)) is None
    assert cc.text_for(card(proposal_kind="none"), cc.Estimates(engine, NOW)) is None


def test_a_card_that_is_not_open_has_no_line_but_a_summary(engine):
    c = card(state="applied", estimate_json=cc.stamp({"median": 3.2, "low": 2.1, "high": 5.0, "n": 12}, NOW))
    v = cc.view(c, cc.Estimates(engine, NOW))
    assert v["text"] is None and v["summary"] == "Estimated about $3 ($2 to $5)." and v["real_usd"] is None
    c.real_cost_usd = 4.1
    assert cc.view(c, cc.Estimates(engine, NOW))["summary"] == "Estimated about $3 ($2 to $5), it cost $4.10."


# ---- keeping it ------------------------------------------------------------------------------------


def seed_card(engine, **kw) -> int:
    with Session(engine) as s:
        row = card(**kw)
        s.add(row)
        s.commit()
        return row.id


def test_the_click_stores_the_estimate_and_later_runs_do_not_change_it(engine):
    tickets(engine, [3] * 10)
    cid = seed_card(engine)
    stamp = cc.stamp(cc.Estimates(engine, NOW).for_card(card()), NOW)
    ch.accept(engine, cid, NOW, "owner", None, stamp)
    kept = json.loads(ch.get_challenge(engine, cid).estimate_json)
    assert kept == {"median": 3.0, "low": 3.0, "high": 3.0, "n": 10, "at": NOW.isoformat()}
    tickets(engine, [20] * 30, start=900)  # runs that arrive later
    assert cc.Estimates(engine, NOW).ticket()["median"] != 3.0
    assert json.loads(ch.get_challenge(engine, cid).estimate_json) == kept


def test_an_estimate_is_not_stored_when_there_was_none(engine):
    cid = seed_card(engine, proposal_kind="setting_change")
    ch.accept(engine, cid, NOW, "owner", None, cc.stamp(None, NOW))
    assert ch.get_challenge(engine, cid).estimate_json == "{}"


def test_the_merge_of_the_linked_ticket_stores_the_real_cost(engine):
    home = Home(home_dir())
    features.set_feature(home, ch.TOGGLE, "on", by="test")
    tickets(engine, [3] * 10)
    cid = seed_card(engine, linked_ticket=1300)
    ch.accept(engine, cid, NOW, "owner", None, cc.stamp(cc.Estimates(engine, NOW).ticket(), NOW))
    run(engine, 1300, 1.5, seq=1, status="failed")
    run(engine, 1300, 2.6, seq=2, status="running")
    ft.link(engine, NOW, ticket=1300, note_id="", source="card", challenge_id=cid, home=home)
    assert ft.on_merged(engine, 1300, NOW, home) is True
    ft.store_real_costs(engine)
    assert ch.get_challenge(engine, cid).real_cost_usd is None  # merged, but a run is still going: not closed
    with Session(engine) as s:
        r = s.exec(select(RunRow).where(RunRow.ticket == "1300", RunRow.seq == 2)).one()
        r.status, r.pr_state = "succeeded", "merged"
        s.add(r)
        s.commit()
    assert ft.store_real_costs(engine) == [1300]
    row = ch.get_challenge(engine, cid)
    assert row.real_cost_usd == pytest.approx(4.1)
    assert cc.view(row, cc.Estimates(engine, NOW))["summary"] == "Estimated about $3, it cost $4.10."


def test_a_card_without_a_linked_ticket_shows_only_the_estimate(engine):
    tickets(engine, [3] * 10)
    cid = seed_card(engine)
    ch.accept(engine, cid, NOW, "owner", None, cc.stamp(cc.Estimates(engine, NOW).ticket(), NOW))
    row = ch.get_challenge(engine, cid)
    assert row.real_cost_usd is None
    v = cc.view(row, cc.Estimates(engine, NOW))
    assert v["real_usd"] is None and v["summary"] == "Estimated about $3."


# ---- the Budget line -------------------------------------------------------------------------------


def with_both(engine, n, real=4.0):
    for _ in range(n):
        seed_card(engine, state="closed", estimate_json=cc.stamp({"median": 3.0, "low": 2.0, "high": 5.0, "n": 12}, NOW),
                  real_cost_usd=real)


def test_the_budget_line_needs_five_cards(engine):
    with_both(engine, 4)
    assert cc.budget_line(engine) is None
    with_both(engine, 1)
    line = cc.budget_line(engine)
    assert line["cards"] == 5 and line["inside_range"] == 5


def test_the_budget_line_counts_the_range_and_the_ratio(engine):
    with_both(engine, 6, real=3.6)  # inside, 1.2 times
    with_both(engine, 2, real=7.2)  # outside, 2.4 times
    line = cc.budget_line(engine)
    assert line["cards"] == 8 and line["inside_range"] == 6 and line["median_ratio"] == 1.2
    assert line["text"] == "Cost estimates: 6 of 8 were inside the range. Real costs were 1.2 times the estimate."


# ---- the API ---------------------------------------------------------------------------------------


def _seed_api(live, n_cards):
    ctx = ctx_of(live)
    features.set_feature(Home(home_dir()), ch.TOGGLE, "on", by="test")
    now = datetime.now(timezone.utc)
    tickets_n = 12
    for i in range(tickets_n):
        run(ctx.engine, 100 + i, 3.0, now=now)
    ids = []
    with Session(ctx.engine) as s:
        for i in range(n_cards):
            r = card(subject=f"n{i}")
            s.add(r)
            s.commit()
            ids.append(r.id)
    return ctx, ids


def test_a_board_of_40_cards_computes_the_estimate_once(live: TestClient, monkeypatch) -> None:  # noqa: F811
    ctx, _ids = _seed_api(live, 40)
    calls = []
    real = cc.ticket_estimate
    monkeypatch.setattr(cc, "ticket_estimate", lambda *a, **k: calls.append(1) or real(*a, **k))
    body = live.get(f"{R}/challenges").json()
    assert len(body) == 40 and len(calls) == 1
    assert all(c["cost_estimate"]["text"].startswith("About $3") for c in body)


def test_the_click_stores_the_estimate_through_the_api(live: TestClient) -> None:  # noqa: F811
    ctx, ids = _seed_api(live, 1)
    r = live.post(f"{R}/challenges/{ids[0]}/accept")
    assert r.status_code == 200, r.text
    ce = r.json()["cost_estimate"]
    assert ce["text"] is None and ce["stored"]["n"] == 12 and ce["stored"]["median"] == 3.0
    assert ce["summary"] == "Estimated about $3."
    shown = live.get(f"{R}/challenges/{ids[0]}").json()
    assert shown["cost_estimate"]["stored"] == ce["stored"] and shown["cost_estimate"]["real_usd"] is None


def test_the_budget_route_carries_the_line_only_from_five_cards(live: TestClient) -> None:  # noqa: F811
    ctx = ctx_of(live)
    features.set_feature(Home(home_dir()), ch.TOGGLE, "on", by="test")
    with_both(ctx.engine, 4)
    assert live.get(f"{R}/challenges/budget").json()["cost_estimates"] is None
    with_both(ctx.engine, 1)
    assert live.get(f"{R}/challenges/budget").json()["cost_estimates"]["cards"] == 5


def test_a_ticket_closed_without_a_merge_stores_the_real_cost(engine):
    home = Home(home_dir())
    features.set_feature(home, ch.TOGGLE, "on", by="test")
    cid = seed_card(engine, linked_ticket=1301)
    run(engine, 1301, 2.0, seq=1, status="failed")
    run(engine, 1301, 1.0, seq=2, status="cancelled")
    ft.link(engine, NOW, ticket=1301, note_id="", source="card", challenge_id=cid, home=home)
    assert ft.store_real_costs(engine) == []  # open: no PR closed yet
    with Session(engine) as s:
        r = s.exec(select(RunRow).where(RunRow.ticket == "1301", RunRow.seq == 2)).one()
        r.pr_state = "closed"
        s.add(r)
        s.commit()
    assert ft.store_real_costs(engine) == [1301]
    assert ch.get_challenge(engine, cid).real_cost_usd == pytest.approx(3.0)
    run(engine, 1301, 9.0, seq=3)  # a later run does not change the stored value
    assert ft.store_real_costs(engine) == []
    assert ch.get_challenge(engine, cid).real_cost_usd == pytest.approx(3.0)
