"""The Lab's REST routes (#1385): the toggle, the moves, the lock, the agent refusal."""

from __future__ import annotations

import json

from datetime import datetime, timezone

import pytest
import yaml
from api_helpers import R, ctx_of
from lab_helpers import install

from mifal import features, lab, lab_budget
from mifal.home import Home, home_dir
from mifal.lab_runner import JobSpec

L = f"{R}/lab/experiments"
AGENT = {"X-Mifal-Agent": "1"}


@pytest.fixture
def on():
    features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")


@pytest.fixture
def runner(monkeypatch):
    install(monkeypatch)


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
    ("get", "", None), ("post", "", {}), ("get", "/1", None), ("patch", "/1", {}), ("post", "/1/submit", None), ("post", "/1/approve", None), ("post", "/1/no-wait", {"on": True}),
    ("get", "/1/tickets/5", None), ("post", "/1/check", None), ("get", "/1/pdf", None), ("post", "/1/stop", {"reason": "x"}), ("post", "/1/decide", {"decision": "adopted", "note": "x"}), ("post", "/1/new-version", None),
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
    lab.RUNNERS.clear()  # the Runtime of the app registered the real runner (#1388): take it away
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
    refused = client.post(f"{L}/{i}/decide", json={"decision": "adopted", "note": 5})  # a note is optional (#1422), but it is text
    assert refused.status_code == 422 and refused.json()["detail"].startswith("error: ") and " next: " in refused.json()["detail"]
    assert client.get(f"{L}/{i}").json()["state"] == "counted"
    r = client.post(f"{L}/{i}/decide", json={"decision": "adopted", "note": "good"})
    assert r.status_code == 200 and r.json()["state"] == "decided" and len(r.json()["warnings"]) == 1
    assert r.json()["decision_note"] == "good"
    count = client.get(L).json()["count"]
    assert (count["counted"], count["with_difference"], count["expected_false"]) == (1, 1, 0.1)
    rep = client.post(L, json={"replicates": i, "budget_usd": 20})
    assert rep.status_code == 201 and rep.json()["replicates"] == i and client.get(f"{L}/{i}").json()["replications"][0]["id"] == rep.json()["id"]


@pytest.mark.parametrize("body", [{"decision": "rejected"}, {"decision": "rejected", "note": None}, {"decision": "rejected", "note": "  "}])
def test_decide_takes_no_note_and_stores_an_empty_one(client, on, runner, body):
    from api_helpers import ctx_of

    i = make(client)["id"]
    client.post(f"{L}/{i}/submit")
    client.post(f"{L}/{i}/approve")
    lab.finish(ctx_of(client).engine, i, "clear", {})
    r = client.post(f"{L}/{i}/decide", json=body)
    assert r.status_code == 200 and r.json()["decision"] == "rejected" and r.json()["decision_note"] == ""
    decided = [e for e in r.json()["events"] if e["to_state"] == "decided"]
    assert [e["note"] for e in decided] == ["rejected"]  # no trailing colon
    assert r.json()["ticket_rows"] == [] and r.json()["stopped_sides"] is None  # #1422: the fields are on every answer
    assert client.post(f"{L}/{i}/decide", json={"decision": "adopted"}).status_code == 409  # a saved decision is final


def test_stop_needs_a_reason(client, on, runner):
    i = make(client)["id"]
    client.post(f"{L}/{i}/submit")
    assert client.post(f"{L}/{i}/stop", json={}).status_code == 422
    r = client.post(f"{L}/{i}/stop", json={"reason": "too costly"})
    assert r.json()["state"] == "stopped" and r.json()["stop_reason"] == "too costly"


@pytest.mark.parametrize("path,body", [("approve", None), ("approve", {"no_wait": True}), ("stop", {"reason": "x"}), ("decide", {"decision": "adopted", "note": "x"})])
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


# -- #1386: the pause, the money, the jobs and the hours ---------------------------------------------------------------


def test_every_experiment_carries_its_pause_its_money_and_its_jobs(client, on, runner):
    d = make(client)
    assert (d["pause_code"], d["pause_reason"], d["budget"]["left_usd"]) == ("", "", 40.0)
    assert d["jobs"] == {"open": 0, "running": 0, "done": 0, "failed": 0, "items": []}
    i = d["id"]
    client.post(f"{L}/{i}/submit")
    client.post(f"{L}/{i}/approve")
    engine = ctx_of(client).engine
    now = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
    lab_budget.add_jobs(engine, i, [JobSpec("t1", "ticket 1", 2.0), JobSpec("t2", "ticket 2", 2.0)], now)
    first = lab_budget.jobs_of(engine, i)[0]
    lab_budget.begin_job(engine, first.id, "subscription", now)
    lab_budget.finish_job(engine, first.id, {}, 1.2, "subscription", now)
    lab.pause(engine, i, "ticket", "ticket #12 is running")
    got = client.get(f"{L}/{i}").json()
    assert (got["state"], got["pause_code"], got["pause_reason"]) == ("paused", "ticket", "ticket #12 is running")
    assert got["budget"] == {"limit_usd": 40.0, "spent_usd": 1.2, "held_usd": 0.0, "left_usd": 38.8, "by_billing": {"api": 0.0, "subscription": 1.2}}
    assert {k: got["jobs"][k] for k in ("open", "running", "done", "failed")} == {"open": 1, "running": 0, "done": 1, "failed": 0}
    assert got["jobs"]["items"][0] == {"key": "t1", "title": "ticket 1", "status": "done", "max_usd": 2.0, "cost_usd": 1.2,
                                       "billing": "subscription", "error": "", "attempts": 1}
    listed = client.get(L).json()["items"][0]
    assert (listed["pause_code"], listed["pause_reason"]) == ("ticket", "ticket #12 is running")
    stopped = client.post(f"{L}/{i}/stop", json={"reason": "enough"}).json()
    assert (stopped["state"], stopped["pause_code"], stopped["pause_reason"]) == ("stopped", "", "")


def test_the_list_carries_the_money_booked_and_the_tickets_done_of_a_running_trial(client, on, runner):
    """#1418: a row of the list shows the money and the tickets, so the page asks for no detail per row."""
    engine = ctx_of(client).engine
    now = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
    draft = make(client)["id"]
    running_id = running(client)
    ended = running(client)
    lab_budget.add_jobs(engine, running_id, [JobSpec("t1:a", "ticket 1, A", 2.0), JobSpec("t1:b", "ticket 1, B", 2.0)], now)
    for job in lab_budget.jobs_of(engine, running_id):
        lab_budget.begin_job(engine, job.id, "api", now)
        lab_budget.finish_job(engine, job.id, {}, 0.75, "api", now)
    lab.finish(engine, ended, "clear", {})
    body = client.get(L).json()
    items = {i["id"]: i for i in body["items"]}
    assert items[draft]["spent_usd"] == 0.0 and items[draft]["progress"] is None
    assert items[running_id]["spent_usd"] == 1.5
    assert items[running_id]["progress"] == {"tickets": 20, "counted": 0, "left_out": 0, "to_come": 20}
    assert items[ended]["state"] == "counted" and items[ended]["progress"] is None
    assert body["count"]["chance_text"] == "1 Trial counted. By chance alone, about 1 in 20 Trials shows a difference that is not real."
    assert [i["id"] for i in client.get(L, params={"state": "draft"}).json()["items"]] == [draft]


def test_the_lab_hours_are_a_global_setting_that_the_whole_body_put_keeps(client):
    got = client.get("/api/settings").json()
    assert got["lab"] == {"hours": "", "pdf_dir": ""}
    saved = client.put("/api/settings", json={**got, "lab": {"hours": "23:00-07:00"}})
    assert saved.status_code == 200 and saved.json()["lab"] == {"hours": "23:00-07:00", "pdf_dir": ""}
    again = client.get("/api/settings").json()
    assert again["lab"] == {"hours": "23:00-07:00", "pdf_dir": ""}
    assert client.put("/api/settings", json={**again, "max_concurrent_total": 7}).json()["lab"] == {"hours": "23:00-07:00", "pdf_dir": ""}
    assert client.put("/api/settings", json={**again, "lab": {"hours": ""}}).json()["lab"] == {"hours": "", "pdf_dir": ""}


def test_the_pdf_folder_is_a_global_setting_that_is_trimmed_and_limited(client):
    got = client.get("/api/settings").json()
    saved = client.put("/api/settings", json={**got, "lab": {"hours": "23:00-07:00", "pdf_dir": "  docs/experiments "}})
    assert saved.status_code == 200 and saved.json()["lab"] == {"hours": "23:00-07:00", "pdf_dir": "docs/experiments"}
    assert client.get("/api/settings").json()["lab"]["pdf_dir"] == "docs/experiments"
    for bad in ("x" * 1001, "a\x00b", 7):
        r = client.put("/api/settings", json={**got, "lab": {"pdf_dir": bad}})
        assert r.status_code == 422 and "error: lab.pdf_dir" in json.dumps(r.json()["detail"]) and "next:" in json.dumps(r.json()["detail"])


@pytest.mark.parametrize("bad", ["night", "25:00-07:00", "23:00-23:00", "9:00-17:00", 7])
def test_hours_that_are_not_a_time_range_are_a_422_in_one_line_form(client, bad):
    got = client.get("/api/settings").json()
    r = client.put("/api/settings", json={**got, "lab": {"hours": bad}})
    assert r.status_code == 422
    assert "error: lab.hours" in r.text and "next:" in r.text
    assert client.get("/api/settings").json()["lab"] == {"hours": "", "pdf_dir": ""}


# -- the Trial of the Planner (#1388) ---------------------------------------------------------------------------------------


def test_the_template_makes_the_self_check_draft_with_the_estimate_progress_and_the_limit(client, on):
    r = client.post(L, json={"template": "same-against-same", "budget_usd": 70})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["self_check"] == "same_against_same" and d["state"] == "draft" and d["tickets"] == 20 and d["looks"] == [20]
    assert (d["min_difference"], d["budget_usd"], d["main_measure"]) == (0.1, 70, "file_match")
    assert d["change"]["a"] == d["change"]["b"] == {"model": "sonnet", "effort": "high"}
    assert d["progress"] == {"tickets": 20, "counted": 0, "left_out": 0, "to_come": 20} and d["limit_note"].startswith("File match only says whether the plan named the right files.") and "older plan" in d["limit_note"]
    assert d["estimate"]["usd"] is None and d["estimate"]["text"].startswith("no estimate")  # this repo has no past Planner steps
    assert client.get(f"{L}/{d['id']}").json()["limit_note"] == d["limit_note"]
    assert client.post(L, json={"template": "nope"}).status_code == 422
    assert client.post(L, json={"template": "same-against-same", "tickets": 5}).status_code == 422


def test_an_owner_plan_with_two_equal_sides_is_refused_at_the_draft_and_a_planner_change_it_cannot_run_at_submit(client, on):
    equal = {"field": "planner_model", "a": {"model": "sonnet", "effort": "high"}, "b": {"model": "sonnet", "effort": "high"}}
    assert client.post(L, json=trial(change=equal)).status_code == 422
    bad = make(client, change={"field": "planner_model", "a": {"model": "sonnet", "effort": "high"}, "b": {"model": "opus", "effort": "low"}})
    r = client.post(f"{L}/{bad['id']}/submit")
    assert r.status_code == 422 and "effort must be equal" in r.json()["detail"] and " next: " in r.json()["detail"]
    assert client.get(f"{L}/{bad['id']}").json()["state"] == "draft"


def test_the_plans_of_a_ticket_are_refused_until_the_trial_has_ended(client, on):
    i = client.post(L, json={"template": "same-against-same"}).json()["id"]
    assert client.post(f"{L}/{i}/submit").json()["state"] == "waiting"
    assert client.get(f"{L}/{i}/tickets/5").status_code == 409  # waiting
    assert client.post(f"{L}/{i}/approve").json()["state"] == "running"
    r = client.get(f"{L}/{i}/tickets/5")
    assert r.status_code == 409 and r.json()["detail"] == f"error: experiment {i} has not ended. next: mifal lab show {i}"
    assert r.json()["reason"] == "lab_refused"
    detail = client.get(f"{L}/{i}").json()
    assert detail["result"] is None and detail["estimate"] is None and detail["progress"]["counted"] == 0  # no interim result
    assert client.post(f"{L}/{i}/stop", json={"reason": "enough"}).json()["state"] == "stopped"
    gone = client.get(f"{L}/{i}/tickets/5")
    assert gone.status_code == 404 and "ticket 5 is not in experiment" in gone.json()["detail"]
    assert client.get(f"{L}/999/tickets/5").status_code == 404


def test_an_explore_has_no_trial_fields_and_no_plans(client, on, runner):
    d = client.post(L, json={"mode": "explore", "question": "What?", "background": "Nothing known.", "budget_usd": 5}).json()
    assert d["estimate"] is None and d["progress"] is None and d["limit_note"] is None


# -- the sides and what a draft lacks (#1419) ------------------------------------------------------------------------


def test_missing_lists_the_gaps_of_a_partial_draft_and_equals_what_submit_names(client, on):
    i = client.post(L, json={"question": "Is it?"}).json()["id"]
    gaps = client.get(f"{L}/{i}").json()["missing"]
    assert gaps == ["background", "h1", "h0", "change", "main_measure", "tickets", "budget_usd"]
    refusal = client.post(f"{L}/{i}/submit").json()["detail"]
    assert all(g in refusal for g in gaps)
    done = make(client)
    assert done["missing"] == []
    assert client.post(f"{L}/{done['id']}/submit").json()["missing"] == []


def test_the_sides_have_the_defaults_filled_in_and_are_null_without_a_usable_change(client, on):
    change = {"field": "planner_effort", "a": "medium", "b": "high"}
    d = make(client, change=change)
    assert d["sides"]["a"]["effort"] == "medium" and d["sides"]["b"]["effort"] == "high"
    assert d["sides"]["a"]["model"] and d["sides"]["a"]["model"] == d["sides"]["b"]["model"]  # the model both sides share
    bare = client.post(L, json={"question": "Is it?"}).json()
    assert bare["sides"] is None
    cannot = make(client, change={"field": "planner_model", "a": {"model": "sonnet", "effort": "high"}, "b": {"model": "opus", "effort": "low"}})
    assert cannot["sides"] is None


def test_an_explore_has_no_sides(client, on, runner):
    d = client.post(L, json={"mode": "explore", "question": "What?", "background": "Nothing known.", "budget_usd": 5}).json()
    assert d["sides"] is None and d["missing"] == []


# -- does not wait for tickets (#1409) --------------------------------------------------------------------------------


def running(client) -> int:
    i = make(client)["id"]
    client.post(f"{L}/{i}/submit")
    assert client.post(f"{L}/{i}/approve").status_code == 200
    return i


def test_approve_takes_an_optional_body_and_the_default_is_off(client, on, runner):
    i = make(client)["id"]
    client.post(f"{L}/{i}/submit")
    r = client.post(f"{L}/{i}/approve", json={"no_wait": True})
    assert r.status_code == 200 and r.json()["no_wait"] is True and r.json()["state"] == "running"
    assert running(client) and client.get(f"{L}/{i + 1}").json()["no_wait"] is False


@pytest.mark.parametrize("bad", [{"no_wait": "yes"}, {"no_wait": 1}, {"nowait": True}])
def test_approve_refuses_a_bad_body(client, on, runner, bad):
    i = make(client)["id"]
    client.post(f"{L}/{i}/submit")
    r = client.post(f"{L}/{i}/approve", json=bad)
    assert r.status_code == 422 and r.json()["reason"] == "lab_refused" and " next: " in r.json()["detail"]
    assert client.get(f"{L}/{i}").json()["state"] == "waiting"


def test_a_person_switches_it_and_the_event_and_the_hash_say_so(client, on, runner):
    i = running(client)
    before = client.get(f"{L}/{i}").json()
    r = client.post(f"{L}/{i}/no-wait", json={"on": True})
    assert r.status_code == 200 and r.json()["no_wait"] is True and r.json()["plan_hash"] == before["plan_hash"]
    assert [e["note"] for e in r.json()["events"] if e["kind"] == "no_wait"] == ["on"]
    off = client.post(f"{L}/{i}/no-wait", json={"on": False}).json()
    assert off["no_wait"] is False and [e["note"] for e in off["events"] if e["kind"] == "no_wait"] == ["on", "off"]


@pytest.mark.parametrize("body", [None, {}, {"on": "yes"}, {"on": 1}])
def test_no_wait_needs_true_or_false(client, on, runner, body):
    i = running(client)
    r = client.post(f"{L}/{i}/no-wait", **({"json": body} if body is not None else {}))
    assert r.status_code == 422 and r.json()["reason"] == "lab_refused" and " next: " in r.json()["detail"]


def test_no_wait_refuses_a_stray_key_an_agent_a_draft_and_an_ended_experiment(client, on, runner):
    i = running(client)
    assert client.post(f"{L}/{i}/no-wait", json={"on": True, "x": 1}).status_code == 422
    r = client.post(f"{L}/{i}/no-wait", json={"on": True}, headers=AGENT)
    assert r.status_code == 403 and r.json()["reason"] == "agent_refused"
    assert client.get(f"{L}/{i}").json()["no_wait"] is False
    draft = make(client)["id"]
    assert client.post(f"{L}/{draft}/no-wait", json={"on": True}).status_code == 409
    client.post(f"{L}/{i}/stop", json={"reason": "done"})
    r = client.post(f"{L}/{i}/no-wait", json={"on": True})
    assert r.status_code == 409 and r.json()["reason"] == "lab_refused"
    assert client.post(f"{L}/99/no-wait", json={"on": True}).status_code == 404


# -- the wizard (#1423) -----------------------------------------------------------------------------------------------------


def test_the_self_check_takes_model_effort_and_tickets_by_post_and_patch(client, on):
    r = client.post(L, json={"template": "same-against-same", "model": "opus", "effort": "medium", "tickets": 30, "budget_usd": 15})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["change"]["a"] == d["change"]["b"] == {"model": "opus", "effort": "medium"}
    assert (d["tickets"], d["looks"], d["budget_usd"], d["missing"]) == (30, [30], 15, [])
    r = client.patch(f"{L}/{d['id']}", json={"model": "haiku", "effort": "low", "tickets": 10})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["change"]["a"] == d["change"]["b"] == {"model": "haiku", "effort": "low"} and (d["tickets"], d["looks"]) == (10, [10])
    for bad in ({"tickets": 9}, {"tickets": 61}, {"budget_usd": 0}, {"budget_usd": 100.01}, {"effort": "huge"}, {"question": "Is it?"}):
        assert client.patch(f"{L}/{d['id']}", json=bad).status_code == 422, bad
        assert client.post(L, json={"template": "same-against-same", **bad}).status_code == 422, bad


def test_the_exact_planner_body_of_the_wizard_makes_a_complete_draft_that_can_be_submitted(client, on):
    body = {
        "mode": "trial", "question": "Does low effort plan small tickets as well as medium effort?", "background": "Nothing known yet.",
        "h1": "Low effort names the right files as often as medium effort", "h0": "Low effort names fewer of the right files",
        "change": {"field": "planner_effort", "a": {"model": "opus", "effort": "medium"}, "b": {"model": "opus", "effort": "low"}},
        "min_difference": 0.05, "tickets": 20, "budget_usd": 15, "main_measure": "file_match", "side_measures": ["cost_usd"], "looks": [10, 20],
    }
    r = client.post(L, json=body)
    assert r.status_code == 201, r.text
    assert r.json()["missing"] == []
    assert client.post(f"{L}/{r.json()['id']}/submit").json()["state"] == "waiting"


def _set_tickets(client, i: int, entries: list[dict]) -> None:
    from sqlmodel import Session

    from mifal.db import LabExperimentRow

    engine = ctx_of(client).engine
    with Session(engine) as s:
        row = s.get(LabExperimentRow, i)
        lab._store(row, 7, entries)
        s.add(row)
        s.commit()


def _finish_both(client, i: int, tickets: list[int]) -> None:
    engine = ctx_of(client).engine
    now = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
    lab_budget.add_jobs(engine, i, [JobSpec(f"t{t}:{s}:1", f"ticket {t}, {s.upper()}", 1.0) for t in tickets for s in "ab"], now)
    for job in lab_budget.jobs_of(engine, i):
        lab_budget.begin_job(engine, job.id, "api", now)
        lab_budget.finish_job(engine, job.id, {}, 0.5, "api", now)


def test_progress_says_how_many_tickets_are_still_to_come_before_the_pick_midway_and_after_a_reserve_took_a_place(client, on, runner):
    """#1420: `to_come` is the tickets that still count and are not done, so a reserve that replaced a left-out one is in it."""
    i = running(client)
    assert client.get(f"{L}/{i}").json()["progress"] == {"tickets": 20, "counted": 0, "left_out": 0, "to_come": 20}  # no pick yet
    entries = [{"ticket": n} for n in range(1, 21)]
    _set_tickets(client, i, entries)
    _finish_both(client, i, [1, 2, 3])
    assert client.get(f"{L}/{i}").json()["progress"] == {"tickets": 20, "counted": 3, "left_out": 0, "to_come": 17}
    entries[3] = {"ticket": 4, "left_out": "side A failed twice"}
    entries.append({"ticket": 21})  # the reserve takes its place
    _set_tickets(client, i, entries)
    assert client.get(f"{L}/{i}").json()["progress"] == {"tickets": 20, "counted": 3, "left_out": 1, "to_come": 17}
    entries[4] = {"ticket": 5, "left_out": "side B failed twice"}  # no reserve is left for this one
    _set_tickets(client, i, entries)
    listed = {x["id"]: x for x in client.get(L).json()["items"]}[i]
    assert listed["progress"] == {"tickets": 20, "counted": 3, "left_out": 2, "to_come": 16}


def _keys(value, found=None):
    """Every key at any depth of a JSON body."""
    found = set() if found is None else found
    if isinstance(value, dict):
        for k, v in value.items():
            found.add(k)
            _keys(v, found)
    elif isinstance(value, list):
        for v in value:
            _keys(v, found)
    return found


def test_a_running_trial_shows_no_result_and_no_ticket_plan_in_the_list_or_the_detail(client, on, runner):
    """R43 (#1420): the list and the detail of a running Trial with finished jobs carry no result, no verdict and no plan of a ticket."""
    i = running(client)
    _set_tickets(client, i, [{"ticket": n} for n in range(1, 21)])
    _finish_both(client, i, [1, 2])
    listed = {x["id"]: x for x in client.get(L).json()["items"]}[i]
    detail = client.get(f"{L}/{i}").json()
    for body in (listed, detail):
        assert body["result"] is None and body["verdict"] is None
        assert not _keys(body) & {"plan_md", "file_match", "files", "mean_difference", "merged_files", "recall", "precision"}
    assert client.get(f"{L}/{i}/tickets/1").status_code == 409


# -- the Planner blocks of #1461 --------------------------------------------------------------------------------------------


def test_the_catalog_lists_the_new_changes_the_measures_and_the_numbers(client, on):
    cat = client.get(f"{R}/lab/blocks").json()
    assert {"planner_brain_notes", "planner_instructions", "planner_turns"} <= {c["id"] for c in cat["changes"]}
    assert {"cost_usd", "minutes", "turns"} <= {m["id"] for m in cat["measures"]}
    assert {"id": "hits", "name": "Right files", "unit": "files", "direction": "higher"} in cat["numbers"]


def test_the_server_stores_the_text_of_each_instruction_side_and_never_reads_a_path(client, on):
    agent_file = ctx_of(client).project.agents_dir / "agent-planner.md"
    agent_file.write_text("---\nname: Planner\nrole: planner\n---\nToday's instructions.\n", encoding="utf-8")
    made = make(client, change={"field": "planner_instructions", "a": "today", "b": {"text": "Other instructions.", "name": "v2.md"}}, main_measure="cost_usd/hits", side_measures=[])
    a, b = made["change"]["a"], made["change"]["b"]
    assert a == {"instructions": a["instructions"], "source": "today", "ref": "", "text": "Today's instructions."} and a["instructions"].startswith("today (")
    assert (b["source"], b["ref"], b["text"]) == ("file", "v2.md", "Other instructions.") and made["main_measure"] == "cost_usd/hits"
    again = client.patch(f"{L}/{made['id']}", json={"question": "Do the new instructions help?"})
    assert again.status_code == 200 and again.json()["change"] == made["change"]
    refused = client.post(L, json=trial(change={"field": "planner_instructions", "a": "today", "b": {"file": "/etc/hosts"}}))
    assert refused.status_code == 422
    assert refused.json()["detail"] == "error: the server does not read a file path. next: send the text and its name: {text, name}; the CLI and the page read the file"


# -- an Explore's outcome (#1464) -------------------------------------------------------------------------------------------


def test_an_explore_carries_its_outcome_in_result_and_its_patch_in_patch_text(client, on, runner):
    d = client.post(L, json={"mode": "explore", "question": "What?", "background": "Nothing known.", "budget_usd": 5}).json()
    assert d["patch_text"] is None and d["result"] is None and d["verdict"] is None
    client.post(f"{L}/{d['id']}/submit")
    assert client.post(f"{L}/{d['id']}/approve").status_code == 200
    engine = ctx_of(client).engine
    lab.finish(engine, d["id"], None, {
        "report": "This is exploration. Nothing here is proven.\n", "end_reason": "the agent was done", "drafts": [{"ok": False, "text": "x: 1", "reason": "no", "id": None}],
        "needs": ["a package index"], "patch": None, "refused_calls": 0, "left_out": [],
    })
    got = client.get(f"{L}/{d['id']}").json()
    assert got["state"] == "counted" and got["verdict"] is None and got["patch_text"] is None
    assert got["result"]["report"].startswith("This is exploration.") and got["result"]["needs"] == ["a package index"]
    decided = client.post(f"{L}/{d['id']}/decide", json={"decision": "adopted", "note": ""})
    assert decided.status_code == 409 and "Explore" in decided.json()["detail"]
    assert client.get(L).json()["count"]["counted"] == 0  # not among the Trials


def test_a_trial_has_no_patch_text(client, on, runner):
    assert make(client)["patch_text"] is None
