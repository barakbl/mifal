"""Did an applied Challenger change help? (#1219): the expected effect, the window, the Undo offer, the markers and the
Challenger's own score. A fixed `now` everywhere: no clock, no sleeps."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from api_helpers import R, ctx_of
from test_challenger_numbers import put
from test_scorecard import step

from mifal import challenge_effects as fx
from mifal import challenges as ch
from mifal import features
from mifal.attention import _challenge_items
from mifal.home import Home, home_dir

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
C = f"{R}/challenges"


@pytest.fixture
def on():
    features.set_feature(Home(home_dir()), ch.TOGGLE, "on", by="test")


def card(client, kind="R1", subject="web", state="your_call", proposal="setting_change", at=NOW) -> int:
    c = ctx_of(client)
    c.project.mifal_dir.joinpath("runtime", "5", "runs", "1").mkdir(parents=True, exist_ok=True)
    d = ch.ChallengeDraft(target="run", kind=kind, subject=subject, title=f"Why {subject}?", cost_usd=10,
                          proposal_kind=proposal, evidence=[{"type": "run", "ref": "5/1", "fact": "x"}])
    r = ch.open_challenge(c.engine, ch.RuntimePaths(c.project), d, at, home=c.project.home)
    assert r.outcome == "card"
    if state and ch.get_challenge(c.engine, r.challenge_id).state != state:  # a card with a proposal waits at once
        ch.transition(c.engine, r.challenge_id, state, at, who="challenger")
    return r.challenge_id


def apply(client, cid, baseline=(0.4, 12), at=NOW, who="owner") -> None:
    """Accept with a known baseline (the route's own baseline needs runs; the sweep tests bring their own numbers)."""
    row = ch.get_challenge(ctx_of(client).engine, cid)
    eff = fx.new_effect(row, at, baseline)
    ch.accept(ctx_of(client).engine, cid, at, who, eff)


def numbers(before, after):
    """A `measure_fn` that says `after` for a window starting at the apply date and `before` otherwise."""
    def fn(metric, kind, lo, hi):
        return after if lo >= NOW else before
    return fn


def test_the_card_text_per_kind():
    assert fx.describe(fx.expectation_of("R1")) == "the rework share down 15% within 14 days"
    assert fx.describe(fx.expectation_of("S1")) == "the cost per ticket down 15% within 14 days"
    assert fx.expectation_of("B1").metric == "cases"  # a kind with no entry counts its own cases


def test_accept_stores_the_effect_and_the_card_shows_it(client, on):
    cid = card(client)
    r = client.post(f"{C}/{cid}/accept")
    assert r.status_code == 200
    eff = r.json()["effect"]
    assert eff["metric"] == "rework_share" and eff["direction"] == "down" and eff["size"] == 0.15
    assert eff["window_days"] == 14 and eff["status"] == "pending" and eff["text"].endswith("within 14 days")
    assert eff["baseline"] is None  # no merged tickets: no data, nothing guessed
    assert client.get(f"{C}/{cid}").json()["effect"]["text"] == eff["text"]
    led = ledger_rows(client)
    assert [(x.kind, x.problem_key, x.expect_within_min, x.expect_sign) for x in led] == [("R1", f"challenge:{cid}", 14 * 1440, "down")]
    assert led[0].applied_at is not None and led[0].outcome == "pending"


def ledger_rows(client):
    from sqlmodel import Session, select

    from mifal.db import SuggestionRow

    with Session(ctx_of(client).engine) as s:
        return list(s.exec(select(SuggestionRow).where(SuggestionRow.role == "challenger")).all())


def test_a_window_ends_and_the_change_worked(client, on):
    cid = card(client)
    apply(client, cid, baseline=(0.4, 12))
    engine = ctx_of(client).engine
    assert fx.sweep(engine, numbers((0.4, 12), (0.3, 11)), NOW + timedelta(days=13)) == []  # the window is open
    assert ch.get_challenge(engine, cid).state == "applied"
    assert fx.sweep(engine, numbers((0.4, 12), (0.3, 11)), NOW + timedelta(days=14)) == [cid]
    row = ch.get_challenge(engine, cid)
    assert (row.state, row.outcome) == ("closed", "worked")
    eff = fx.get(engine, cid)
    assert (eff.status, eff.result, eff.undo_offered_at) == ("worked", 0.3, None)
    assert [x.outcome for x in ledger_rows(client)] == ["worked"]
    assert fx.offered(engine) == []
    assert fx.sweep(engine, numbers((0.4, 12), (0.3, 11)), NOW + timedelta(days=30)) == []  # settled once


def test_a_change_that_did_not_work_is_offered_for_undo_until_it_is_undone(client, on):
    cid = card(client)
    apply(client, cid, baseline=(0.4, 12))
    engine = ctx_of(client).engine
    due = NOW + timedelta(days=14)
    assert fx.sweep(engine, numbers((0.4, 12), (0.39, 11)), due) == [cid]  # 0.4 -> 0.39 is under 15%
    row = ch.get_challenge(engine, cid)
    assert (row.state, row.outcome) == ("closed", "did_not_work")
    assert fx.get(engine, cid).undo_offered_at == due.isoformat()
    items = _challenge_items(ctx_of(client), "repo")
    assert len(items) == 1 and items[0].summary.startswith("Did not work: Why web?") and f"mifal challenger undo {cid}" in items[0].summary
    assert [x.outcome for x in ledger_rows(client)] == ["failed"]

    r = client.post(f"{C}/{cid}/undo")
    assert r.status_code == 200 and r.json()["effect"]["undone_at"] is not None
    assert _challenge_items(ctx_of(client), "repo") == []
    assert [x.outcome for x in ledger_rows(client)] == ["undone"]
    again = client.post(f"{C}/{cid}/undo")
    assert again.status_code == 409 and "next:" in again.json()["detail"]
    assert client.post(f"{C}/999/undo").status_code == 404


def test_a_zero_baseline_is_not_a_win(client, on):
    cid = card(client)
    apply(client, cid, baseline=(0.0, 12))
    engine = ctx_of(client).engine
    assert fx.sweep(engine, numbers((0.0, 12), (0.0, 12)), NOW + timedelta(days=14)) == [cid]  # 0 -> 0 helped nothing
    assert ch.get_challenge(engine, cid).outcome == "did_not_work"


def test_an_undo_before_the_window_ends_keeps_its_ledger_outcome(client, on):
    cid = card(client)
    apply(client, cid, baseline=(0.4, 12))
    engine = ctx_of(client).engine
    assert client.post(f"{C}/{cid}/undo").status_code == 200
    assert fx.sweep(engine, numbers((0.4, 12), (0.1, 12)), NOW + timedelta(days=14)) == [cid]
    assert [x.outcome for x in ledger_rows(client)] == ["undone"]
    assert fx.offered(engine) == []


def test_no_data_stays_pending_and_the_next_sweep_looks_again(client, on):
    cid = card(client)
    apply(client, cid, baseline=(None, 3))
    engine = ctx_of(client).engine
    due = NOW + timedelta(days=14)
    assert fx.sweep(engine, lambda *a: (None, 4), due) == []
    assert (ch.get_challenge(engine, cid).state, fx.get(engine, cid).status) == ("applied", "pending")
    assert fx.sweep(engine, numbers((0.4, 12), (0.1, 12)), due + timedelta(days=1)) == [cid]
    assert fx.get(engine, cid).baseline == 0.4 and fx.get(engine, cid).status == "worked"


def test_the_count_metric_for_a_kind_with_no_number(client, on):
    cid = card(client, kind="B1", subject="n1")
    apply(client, cid, baseline=(6.0, 6))
    assert fx.get(ctx_of(client).engine, cid).metric == "cases"
    assert fx.sweep(ctx_of(client).engine, numbers((6.0, 6), (3.0, 3)), NOW + timedelta(days=14)) == [cid]
    assert fx.get(ctx_of(client).engine, cid).status == "worked"  # 6 -> 3 is half


def test_measure_is_the_dashboard_number(client, on):
    """The real `measure`: rework share over merged tickets, with the minimum of 10 tickets."""
    ctx = ctx_of(client)
    three = [step(1, "planner", "Planner"), step(2, "coder", "Coder"), step(3, "reviewer", "Code review"),
             step(4, "coder", "Coder"), step(5, "reviewer", "Code review"), step(6, "coder", "Coder"),
             step(7, "reviewer", "Code review")]
    for n in range(1, 11):
        put(ctx, n, NOW - timedelta(days=3), steps=three)
    for n in range(11, 20):  # only 9 tickets after: no data
        put(ctx, n, NOW + timedelta(days=3))
    before = fx.measure(ctx, "rework_share", "R1", NOW - timedelta(days=14), NOW)
    assert before[1] == 10 and before[0] == pytest.approx(4 / 7, abs=1e-3)
    assert fx.measure(ctx, "rework_share", "R1", NOW, NOW + timedelta(days=14)) == (None, 9)
    put(ctx, 20, NOW + timedelta(days=4))
    assert fx.measure(ctx, "rework_share", "R1", NOW, NOW + timedelta(days=14)) == (0.0, 10)
    assert fx.baseline_of(ctx, ch.get_challenge(ctx.engine, card(client)), NOW)[1] == 10


def test_markers_list_applied_challenges(client, on):
    a, b = card(client, subject="a"), card(client, subject="b")
    card(client, subject="c")  # not applied: no marker
    apply(client, b, at=NOW + timedelta(days=2))
    apply(client, a, at=NOW + timedelta(days=1))
    body = client.get(f"{C}/markers", params={"days": 3650}).json()
    assert [(m["challenge_id"], m["title"], m["applied_at"][:10], m["status"]) for m in body] == [
        (a, "Why a?", "2026-12-02", "pending"), (b, "Why b?", "2026-12-03", "pending")]
    assert body[0]["metric"] == "rework_share" and body[0]["direction"] == "down" and body[0]["undone"] is False


def test_the_score_and_the_hit_rate_match_a_fixture(client, on, monkeypatch):
    engine = ctx_of(client).engine
    # The score looks back 30 days from "now": pin both clocks to the fixture's day, or the cards age out of the window.
    ctx_of(client).runtime.manager_clock = lambda: NOW + timedelta(days=14)
    monkeypatch.setattr("mifal.api.challenge_routes._now", lambda: NOW + timedelta(days=14))
    ids = [card(client, subject=f"s{i}", state=None, proposal="none") for i in range(6)]
    own = card(client, subject="own", state=None, proposal="own_action")  # 7th: a proposal waits in your_call at once
    for i in ids[:4]:
        ch.transition(engine, i, "your_call", NOW, who="challenger")  # 5 proven with the own card
    ch.transition(engine, ids[4], "closed", NOW, who="challenger", outcome="not_proven")
    ch.transition(engine, ids[5], "closed", NOW, who="challenger", outcome="not_proven")
    ch.dismiss(engine, ids[3], NOW, "owner", "no")
    for i in (ids[0], ids[1], ids[2], own):
        apply(client, i, baseline=(0.4, 12))
    assert fx.sweep(engine, numbers((0.4, 12), (0.1, 12)), NOW + timedelta(days=14)) == [ids[0], ids[1], ids[2], own]
    # the fixture's dates are fixed: a wide window keeps them inside it as the real clock moves on
    s = client.get(f"{R}/manager/scoreboard", params={"role": "challenger", "days": 365})
    assert s.status_code == 200
    body = s.json()
    assert body == client.get(f"{C}/score", params={"days": 365}).json()
    assert {k: body[k] for k in ("opened", "proven", "not_proven", "accepted", "dismissed", "own_actions", "undone")} == {
        "opened": 7, "proven": 5, "not_proven": 2, "accepted": 4, "dismissed": 1, "own_actions": 1, "undone": 0}
    assert body["hit_rate"] == {"n": 4, "k": 4, "rate": 1.0, "few": True}


def test_hit_rate_counts_what_did_not_work_and_what_was_undone(client, on):
    engine = ctx_of(client).engine
    good = [card(client, kind="R1", subject=f"s{i}") for i in range(4)]
    bad = [card(client, kind="S1", subject=f"t{i}") for i in range(2)]
    for i in good + bad:
        apply(client, i, baseline=(0.4, 12))

    def fn(metric, kind, lo, hi):  # the rework share fell, the cost did not
        return (0.4, 12) if lo < NOW or metric == "cost_per_ticket_usd" else (0.1, 12)

    assert len(fx.sweep(engine, fn, NOW + timedelta(days=14))) == 6
    fx.undo(engine, bad[0], NOW + timedelta(days=15), "owner")  # undone stays a miss
    fx.undo(engine, good[0], NOW + timedelta(days=15), "owner")  # worked stays worked: it did help
    body = client.get(f"{C}/score", params={"days": 365}).json()
    assert body["undone"] == 2 and body["accepted"] == 6
    assert body["hit_rate"] == {"n": 6, "k": 4, "rate": 0.67, "few": False}


def test_the_manager_scoreboard_does_not_count_the_challenger(client, on):
    cid = card(client)
    apply(client, cid)
    assert ledger_rows(client)
    assert "challenger" not in str(client.get(f"{R}/manager/scoreboard").json()).lower()
    assert client.get(f"{R}/manager/scoreboard").json() == client.get(f"{R}/manager/scoreboard", params={"role": "manager"}).json()


def test_toggle_off_nothing_runs_and_nothing_is_shown(client):
    engine = ctx_of(client).engine
    for method, path in (("get", "/markers"), ("get", "/score"), ("post", "/1/undo")):
        r = getattr(client, method)(C + path)
        assert r.status_code == 404 and r.json()["reason"] == "feature_off"
    assert client.get(f"{R}/manager/scoreboard", params={"role": "challenger"}).status_code == 404
    assert _challenge_items(ctx_of(client), "repo") == []
    with pytest.raises(ch.ChallengerOff):
        ch.open_challenge(engine, ch.RuntimePaths(ctx_of(client).project), ch.ChallengeDraft("run", "R1", "x", "Why?"), NOW,
                          home=ctx_of(client).project.home)
    assert ledger_rows(client) == []


def test_the_challengers_misses_do_not_open_the_owner_pattern_o5(client, on):
    from mifal.runtime import challenger_owner as co

    c = ctx_of(client)
    due = NOW + timedelta(days=14)
    for _ in range(3):
        cid = card(client)
        apply(client, cid, baseline=(0.4, 12))
        assert fx.sweep(c.engine, numbers((0.4, 12), (0.39, 11)), due) == [cid]
    assert [x.outcome for x in ledger_rows(client)] == ["failed"] * 3
    data = co.load(ch.RuntimePaths(c.project), c.engine, due)
    assert data.suggestions == []
    assert co.rule_o5(data.suggestions, due) == []
