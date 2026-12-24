"""The Lab's REST routes (#1385): the toggle, the moves, the lock, the agent refusal."""

from __future__ import annotations

import pytest
import yaml
from api_helpers import R

from mifal import features, lab
from mifal.home import Home, home_dir

L = f"{R}/lab/experiments"
AGENT = {"X-Mifal-Agent": "1"}


@pytest.fixture
def on():
    features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")


@pytest.fixture
def runner(monkeypatch):
    monkeypatch.setitem(lab.RUNNERS, ("trial", "planner"), lambda engine, row: None)


def trial(**kw) -> dict:
    return {**yaml.safe_load(lab.TEMPLATE), **kw}


def make(client, **kw) -> dict:
    r = client.post(L, json=trial(**kw))
    assert r.status_code == 201, r.text
    return r.json()


def test_the_toggle_is_declared_and_off_by_default():
    declared = {f.name: f for f in features.FEATURES}
    assert declared[lab.TOGGLE].ticket == 1385
    assert not lab.enabled(Home(home_dir()))


@pytest.mark.parametrize("method,path,body", [
    ("get", "", None), ("post", "", {}), ("get", "/1", None), ("patch", "/1", {}), ("post", "/1/submit", None), ("post", "/1/approve", None),
    ("post", "/1/stop", {"reason": "x"}), ("post", "/1/decide", {"decision": "adopted", "note": "x"}), ("post", "/1/new-version", None),
])
def test_with_the_toggle_off_every_route_is_a_404_feature_off(client, method, path, body):
    r = getattr(client, method)(L + path, **({"json": body} if body is not None else {}))
    assert r.status_code == 404 and r.json()["reason"] == "feature_off"
    assert r.json()["detail"] == "error: the Lab is off. next: turn on mifal-1384-lab on the Toggles page"


def test_nothing_is_written_while_the_toggle_is_off(client):
    client.post(L, json=trial())
    features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")
    assert client.get(L).json()["items"] == []


def test_the_whole_way_with_a_runner(client, on, runner):
    d = make(client)
    assert d["state"] == "draft" and d["earlier"] == [] and d["events"][0]["kind"] == "created"
    i = d["id"]
    assert client.get(f"{L}/{i}").json()["id"] == i
    assert client.patch(f"{L}/{i}", json={"budget_usd": 50}).json()["budget_usd"] == 50
    assert client.post(f"{L}/{i}/approve").status_code == 409  # a draft
    assert client.post(f"{L}/{i}/submit").json()["state"] == "waiting"
    a = client.post(f"{L}/{i}/approve")
    assert a.status_code == 200 and a.json()["state"] == "running" and a.json()["plan_hash"] and a.json()["locked_at"]
    for field, value in (("budget_usd", 1), ("h1", "other"), ("tickets", 30), ("change", {"field": "x", "a": "1", "b": "2"})):
        r = client.patch(f"{L}/{i}", json={field: value})
        assert r.status_code == 409 and r.json()["detail"].startswith("error: ")
    assert client.post(f"{L}/{i}/submit").status_code == 409
    nv = client.post(f"{L}/{i}/new-version")
    assert nv.status_code == 201 and nv.json()["version"] == 2 and nv.json()["previous_id"] == i and nv.json()["state"] == "draft"
    assert client.get(f"{L}/{i}").json()["state"] == "running"
    assert [x["id"] for x in client.get(L, params={"state": "running"}).json()["items"]] == [i]
    assert client.get(L, params={"state": "nope"}).status_code == 422


def test_approve_without_a_runner_is_a_409_with_next(client, on):
    i = make(client)["id"]
    client.post(f"{L}/{i}/submit")
    r = client.post(f"{L}/{i}/approve")
    assert r.status_code == 409 and "error: " in r.json()["detail"] and " next: " in r.json()["detail"]
    assert client.get(f"{L}/{i}").json()["state"] == "waiting"


def test_an_incomplete_draft_is_refused_with_every_missing_field(client, on):
    i = client.post(L, json={"question": "Is it?"}).json()["id"]
    r = client.post(f"{L}/{i}/submit")
    assert r.status_code == 422
    for f in ("background", "h1", "h0", "change", "main_measure", "tickets", "budget_usd"):
        assert f in r.json()["detail"]


@pytest.mark.parametrize("bad", [{"budget_usd": 101}, {"change": {"field": "m", "a": "x", "b": "x"}}, {"changes": []}, {"unknown": 1}, {"question": "no"}])
def test_bad_values_are_a_422_in_one_line_form(client, on, bad):
    r = client.post(L, json=bad)
    assert r.status_code == 422 and r.json()["detail"].startswith("error: ") and " next: " in r.json()["detail"]


def test_no_such_experiment_is_a_404(client, on):
    assert client.get(f"{L}/99").status_code == 404
    assert client.post(f"{L}/99/submit").status_code == 404


def test_decide_warns_on_an_unconfirmed_clear_trial(client, on, runner):
    from api_helpers import ctx_of

    i = make(client)["id"]
    client.post(f"{L}/{i}/submit")
    client.post(f"{L}/{i}/approve")
    lab.finish(ctx_of(client).engine, i, "clear", {})
    assert client.get(f"{L}/{i}").json()["replication"] == "not_repeated"
    assert client.post(f"{L}/{i}/decide", json={"decision": "adopted"}).status_code == 422  # a note is needed
    r = client.post(f"{L}/{i}/decide", json={"decision": "adopted", "note": "good"})
    assert r.status_code == 200 and r.json()["state"] == "decided" and len(r.json()["warnings"]) == 1
    count = client.get(L).json()["count"]
    assert (count["counted"], count["with_difference"], count["expected_false"]) == (1, 1, 0.1)
    rep = client.post(L, json={"replicates": i, "budget_usd": 20})
    assert rep.status_code == 201 and rep.json()["replicates"] == i and client.get(f"{L}/{i}").json()["replications"][0]["id"] == rep.json()["id"]


def test_stop_needs_a_reason(client, on, runner):
    i = make(client)["id"]
    client.post(f"{L}/{i}/submit")
    assert client.post(f"{L}/{i}/stop", json={}).status_code == 422
    r = client.post(f"{L}/{i}/stop", json={"reason": "too costly"})
    assert r.json()["state"] == "stopped" and r.json()["stop_reason"] == "too costly"


@pytest.mark.parametrize("path,body", [("approve", None), ("stop", {"reason": "x"}), ("decide", {"decision": "adopted", "note": "x"})])
def test_an_agent_may_not_approve_stop_or_decide(client, on, runner, path, body):
    i = make(client)["id"]
    client.post(f"{L}/{i}/submit")
    r = client.post(f"{L}/{i}/{path}", headers=AGENT, **({"json": body} if body else {}))
    assert r.status_code == 403 and r.json()["reason"] == "agent_refused"
    assert client.get(f"{L}/{i}").json()["state"] == "waiting"


@pytest.mark.parametrize("path,body", [("stop", {"reason": "x", "foo": 1}), ("decide", {"decision": "adopted", "note": "x", "foo": 1})])
def test_stop_and_decide_refuse_unknown_keys(client, on, path, body):
    i = make(client)["id"]
    client.post(f"{L}/{i}/submit")
    r = client.post(f"{L}/{i}/{path}", json=body)
    assert r.status_code == 422 and r.json()["reason"] == "lab_refused" and "foo" in r.json()["detail"]
    assert client.get(f"{L}/{i}").json()["state"] == "waiting"


def test_an_agent_may_draft_and_submit(client, on):
    r = client.post(L, json=trial(), headers=AGENT)
    assert r.status_code == 201 and r.json()["events"][0]["who"] == "agent"
    assert client.post(f"{L}/{r.json()['id']}/submit", headers=AGENT).json()["state"] == "waiting"


def test_the_bench_is_a_404_feature_off_while_the_toggle_is_off(client):
    r = client.get(f"{R}/lab/bench")
    assert r.status_code == 404 and r.json()["reason"] == "feature_off"


def test_the_bench_answers_with_the_pool_shape(client, on):
    r = client.get(f"{R}/lab/bench")
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"runs", "usable", "groups", "uses", "left_out"} and body["usable"] <= body["runs"]
    assert body["runs"] == body["usable"] + sum(x["runs"] for x in body["left_out"])
