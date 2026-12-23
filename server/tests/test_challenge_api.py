"""The Challenger's REST routes (#1208): list, one, accept, dismiss, rulings, the dropped count, and the toggle."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlmodel import Session
from api_helpers import R, ctx_of

from mifal import challenges as ch
from mifal import features
from mifal.db import ChallengeRow
from mifal.home import Home, home_dir

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
C = f"{R}/challenges"


@pytest.fixture
def on():
    features.set_feature(Home(home_dir()), ch.TOGGLE, "on", by="test")


def card(client, target="brain", subject="n1", state=None) -> int:
    c = ctx_of(client)
    c.project.mifal_dir.joinpath("runtime", "5", "runs", "1").mkdir(parents=True, exist_ok=True)
    d = ch.ChallengeDraft(target=target, kind="B1", subject=subject, title=f"Why {subject}?", cost_usd=10,
                          evidence=[{"type": "run", "ref": "5/1", "fact": "x"}])
    r = ch.open_challenge(c.engine, ch.RuntimePaths(c.project), d, NOW, home=c.project.home)
    assert r.outcome == "card"
    if state:
        ch.transition(c.engine, r.challenge_id, state, NOW, who="challenger")
    return r.challenge_id


def test_list_filters(client, on):
    a = card(client, "brain", "a")
    b = card(client, "owner", "b", "your_call")
    assert [c["id"] for c in client.get(C).json()] == [b, a]
    assert [c["id"] for c in client.get(C, params={"target": "owner"}).json()] == [b]
    assert [c["id"] for c in client.get(C, params={"state": "new"}).json()] == [a]
    r = client.get(C, params={"state": "nope"})
    assert r.status_code == 422 and r.json()["detail"].startswith("error: ") and "next:" in r.json()["detail"]


def test_one_challenge_with_events_and_cases(client, on):
    cid = card(client)
    body = client.get(f"{C}/{cid}").json()
    assert body["title"] == "Why n1?" and body["evidence"][0]["ref"] == "5/1" and body["state"] == "new"
    assert [e["kind"] for e in body["events"]] == ["opened"] and len(body["cases"]) == 1
    r = client.get(f"{C}/999")
    assert r.status_code == 404 and "next:" in r.json()["detail"]


def test_accept(client, on):
    cid = card(client)
    r = client.post(f"{C}/{cid}/accept")
    assert r.status_code == 409 and "next:" in r.json()["detail"]
    ch.transition(ctx_of(client).engine, cid, "your_call", NOW, who="challenger")
    assert client.post(f"{C}/{cid}/accept").json()["state"] == "applied"


def test_agree_on_an_owner_card_records_the_answer_and_nothing_else(client, on):
    cid = card(client, "owner", "pattern", "your_call")
    body = client.post(f"{C}/{cid}/accept").json()
    assert body["state"] == "applied" and body["effect"] is None
    assert [e["kind"] for e in client.get(f"{C}/{cid}").json()["events"]][-1] == "state"


def test_the_plain_texts_name_a_note_by_its_title(client, on, monkeypatch):
    from types import SimpleNamespace

    from mifal import brain_index

    note = "repos/o/r/gotchas/merging-main-can-trip-the-states-guard-test"
    monkeypatch.setattr(brain_index, "list_notes", lambda vault, repo=None: [SimpleNamespace(id=note, title="Merging main can trip the states guard test")])
    c = ctx_of(client)
    c.project.mifal_dir.joinpath("runtime", "5", "runs", "1").mkdir(parents=True, exist_ok=True)
    d = ch.ChallengeDraft(target="brain", kind="B3", subject=note, title="Does it change anything?", claim="The failure was fixed in 1 of 2 fix rounds that had the note; the rate without a warning is 52%.",
                          cost_usd=10, evidence=[{"type": "run", "ref": "5/1", "fact": "x"}])
    cid = ch.open_challenge(c.engine, ch.RuntimePaths(c.project), d, NOW, home=c.project.home, note_exists=lambda _i: True).challenge_id
    plain = client.get(f"{C}/{cid}").json()["plain"]
    assert plain["summary"].startswith('The note "Merging main can trip the states guard test" doesn\'t seem to help.')
    assert client.get(C).json()[0]["plain"] == plain


def _b3(client, note, title="Does merging-main-x change anything?"):
    c = ctx_of(client)
    c.project.mifal_dir.joinpath("runtime", "5", "runs", "1").mkdir(parents=True, exist_ok=True)
    d = ch.ChallengeDraft(target="brain", kind="B3", subject=note, title=title, claim="The failure was fixed in 1 of 2 fix rounds that had the note; the rate without a warning is 52%.",
                          cost_usd=10, evidence=[{"type": "run", "ref": "5/1", "fact": "x"}])
    return ch.open_challenge(c.engine, ch.RuntimePaths(c.project), d, NOW, home=c.project.home, note_exists=lambda _i: True)


def test_a_brain_card_shows_the_title_of_its_note_and_the_same_pattern_joins_the_card(client, on, monkeypatch):
    from types import SimpleNamespace

    from mifal import brain_index

    note = "repos/o/r/gotchas/merging-main-x"
    first = _b3(client, note)
    cid = first.challenge_id
    assert client.get(f"{C}/{cid}").json()["title"] == "Does merging-main-x change anything?"  # no index: the old title shows
    monkeypatch.setattr(brain_index, "list_notes", lambda vault, repo=None: [SimpleNamespace(id=note, title="Merging main can trip test_states_guard")])
    shown = 'Does the note "Merging main can trip test_states_guard" change anything?'
    assert client.get(f"{C}/{cid}").json()["title"] == shown
    assert client.get(C).json()[0]["title"] == shown
    again = _b3(client, note, title=shown)  # the creator now names it by title: the pattern is the same
    assert (again.outcome, again.challenge_id) == ("joined", cid)
    monkeypatch.setattr(brain_index, "list_notes", lambda vault, repo=None: [])  # the note is gone
    assert client.get(f"{C}/{cid}").json()["title"] == "Does merging-main-x change anything?"
    assert len(client.get(C).json()) == 1


def test_a_look_card_without_its_own_texts_has_no_gain_and_keeps_its_trade(client, on):
    cid = card(client)
    with Session(ctx_of(client).engine) as s:
        r = s.get(ChallengeRow, cid)
        r.kind, r.source, r.claim, r.trade, r.ugly = "R1", "look", "Claim.", "It costs a day.", "Ugly."
        s.add(r)
        s.commit()
    body = client.get(f"{C}/{cid}").json()
    assert body["plain"]["gain"] == "" and body["trade"] == "It costs a day."


def test_dismiss_needs_a_reason(client, on):
    cid = card(client)
    r = client.post(f"{C}/{cid}/dismiss", json={})
    assert r.status_code == 422
    assert r.json()["detail"] == 'error: a dismissal needs a reason. next: say why, e.g. --reason "already decided"'
    assert client.get(f"{C}/{cid}").json()["state"] == "new"
    body = client.post(f"{C}/{cid}/dismiss", json={"reason": "no"}).json()
    assert (body["state"], body["outcome"]) == ("closed", "dismissed")
    assert client.get(f"{C}/rulings").json() == []  # not an owner card


def test_owner_dismissal_makes_a_ruling_that_can_be_revoked(client, on):
    cid = card(client, "owner")
    client.post(f"{C}/{cid}/dismiss", json={"reason": "decided"})
    [ruling] = client.get(f"{C}/rulings").json()
    assert ruling["reason"] == "decided" and ruling["revoked_at"] is None
    assert client.post(f"{C}/rulings/{ruling['id']}/revoke").json()["revoked_by"] == "owner"
    assert client.get(f"{C}/rulings").json() == []
    assert len(client.get(f"{C}/rulings", params={"all": "true"}).json()) == 1
    assert client.post(f"{C}/rulings/{ruling['id']}/revoke").status_code == 409
    assert client.post(f"{C}/rulings/999/revoke").status_code == 404


def test_dropped_count(client, on):
    from datetime import timedelta

    c = ctx_of(client)
    assert client.get(f"{C}/dropped").json() == {"dropped": 0, "items": []}
    d = ch.ChallengeDraft(target="brain", kind="B1", subject="x", title="Is x true?", evidence=[{"type": "run", "ref": "8/8"}])
    today = datetime.now(timezone.utc)
    assert ch.open_challenge(c.engine, ch.RuntimePaths(c.project), d, today - timedelta(days=14), home=c.project.home).outcome == "dropped"
    assert client.get(f"{C}/dropped").json()["dropped"] == 0  # last fortnight's drop is not this week's (#1312 D25)
    assert ch.open_challenge(c.engine, ch.RuntimePaths(c.project), d, today, home=c.project.home).outcome == "dropped"
    body = client.get(f"{C}/dropped").json()
    assert body["dropped"] == 1 and body["items"][0]["title"] == "Is x true?" and body["items"][0]["reason"]
    assert ch.dropped_count(c.engine) == 2  # the all-time counter is kept


@pytest.mark.parametrize("method,path", [
    ("get", ""), ("get", "/1"), ("post", "/1/accept"), ("post", "/1/dismiss"), ("get", "/rulings"),
    ("post", "/rulings/1/revoke"), ("get", "/dropped"), ("get", "/budget"),
])
def test_every_route_is_404_feature_off_when_the_toggle_is_off(client, method, path):
    r = getattr(client, method)(C + path, **({"json": {"reason": "x"}} if path.endswith("dismiss") else {}))
    assert r.status_code == 404 and r.json()["reason"] == "feature_off" and "next:" in r.json()["detail"]


def test_the_list_reads_the_fact_check_and_the_waiting_time_in_one_query_for_all_cards(client, on):
    """#1312 D8, D10: `fact_check` and `waiting_since` come from two queries however many cards there are (no N+1)."""
    import json as _json

    from sqlalchemy import event
    from sqlmodel import Session as S

    from mifal.db import FactCheckRow

    c = ctx_of(client)
    first = card(client, "brain", "a", "your_call")
    with S(c.engine) as s:
        f = FactCheckRow(subject_kind="challenge", subject=str(first), last_result="flipped", last_at="2026-12-20T09:14:00Z")
        s.add(f)
        s.commit()
        s.refresh(f)
        row = s.get(ChallengeRow, first)
        row.linked_fact_checks_json = _json.dumps([str(f.id)])
        s.add(row)
        s.commit()

    def reads(rows) -> int:
        seen: list[str] = []
        def grab(_conn, _cur, statement, *_a): seen.append(statement)
        event.listen(c.engine, "before_cursor_execute", grab)
        try:
            ch.card_facts(c.engine, rows)
        finally:
            event.remove(c.engine, "before_cursor_execute", grab)
        return len(seen)

    one = reads(ch.list_challenges(c.engine))
    for i in range(4):
        card(client, "brain", f"s{i}", "your_call")
    rows = ch.list_challenges(c.engine)
    assert reads(rows) == one  # five cards, the same number of statements
    body = {b["id"]: b for b in client.get(C).json()}
    assert body[first]["fact_check"] == {"id": 1, "result": "flipped", "at": "2026-12-20T09:14:00Z"}
    assert body[first]["waiting_since"] and all(b["waiting_since"] for b in body.values())
    assert all(b["fact_check"] is None for i, b in body.items() if i != first)


def test_a_ruling_carries_the_cases_the_pattern_has_now(client, on):
    """#1312 D19: "3 cases then · 7 now": `cases_now` counts the cases of the newest other card of the pattern."""
    from mifal.db import ChallengeCaseRow

    c = ctx_of(client)
    first = card(client, "owner", "o1", "your_call")
    assert client.post(f"{C}/{first}/dismiss", json={"reason": "decided"}).status_code == 200
    assert client.get(f"{C}/rulings").json()[0]["cases_now"] is None  # no other card of the pattern yet
    with Session(c.engine) as s:
        old = s.get(ChallengeRow, first)
        again = ChallengeRow(**{**old.model_dump(exclude={"id"}), "state": "your_call"})
        s.add(again)
        s.commit()
        s.refresh(again)
        for i in range(7):
            s.add(ChallengeCaseRow(challenge_id=again.id, run_ref=f"5/{i}", at="2026-12-20T12:00:00Z"))
        s.commit()
    assert client.get(f"{C}/rulings").json()[0]["cases_now"] == 7


def _applied_with_effect(client) -> int:
    from mifal import challenge_effects as ce

    c = ctx_of(client)
    cid = card(client, state="your_call")
    ch.accept(c.engine, cid, NOW, "owner", ce.new_effect(ch.get_challenge(c.engine, cid), NOW, (0.4, 12)))
    return cid


def test_the_detail_measures_where_a_pending_effect_stands_now_and_the_list_does_not(client, on, monkeypatch):
    """#1312 D17: the number now and how many runs it rests on, for the open drawer only."""
    from mifal import challenge_effects as ce

    calls: list[str] = []

    def fake_measure(ctx, metric, kind, lo, hi):
        calls.append(metric)
        return 0.25, 14

    monkeypatch.setattr(ce, "measure", fake_measure)
    cid = _applied_with_effect(client)
    assert client.get(C).status_code == 200
    assert calls == []  # the list never measures
    body = client.get(f"{C}/{cid}").json()
    assert body["standing"]["value"] == 0.25 and body["standing"]["n"] == 14
    assert len(calls) == 1  # one measurement for the one open card


def test_a_card_without_a_pending_effect_has_no_standing_and_a_broken_read_is_no_data(client, on, monkeypatch):
    from mifal import challenge_effects as ce

    plain = card(client, subject="plain")
    assert client.get(f"{C}/{plain}").json()["standing"] is None

    def broken(*a, **k):
        raise RuntimeError("no data source")

    monkeypatch.setattr(ce, "measure", broken)
    cid = _applied_with_effect(client)
    assert client.get(f"{C}/{cid}").json()["standing"]["value"] is None
