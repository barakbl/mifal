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
    c = ctx_of(client)
    assert client.get(f"{C}/dropped").json() == {"dropped": 0}
    d = ch.ChallengeDraft(target="brain", kind="B1", subject="x", title="?", evidence=[{"type": "run", "ref": "8/8"}])
    assert ch.open_challenge(c.engine, ch.RuntimePaths(c.project), d, NOW, home=c.project.home).outcome == "dropped"
    assert client.get(f"{C}/dropped").json() == {"dropped": 1}


@pytest.mark.parametrize("method,path", [
    ("get", ""), ("get", "/1"), ("post", "/1/accept"), ("post", "/1/dismiss"), ("get", "/rulings"),
    ("post", "/rulings/1/revoke"), ("get", "/dropped"), ("get", "/budget"),
])
def test_every_route_is_404_feature_off_when_the_toggle_is_off(client, method, path):
    r = getattr(client, method)(C + path, **({"json": {"reason": "x"}} if path.endswith("dismiss") else {}))
    assert r.status_code == 404 and r.json()["reason"] == "feature_off" and "next:" in r.json()["detail"]
