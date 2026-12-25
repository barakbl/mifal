"""The routes of a question to the Lab (#1462): POST /lab/ask, GET /lab/ask/ID, POST /lab/ask/ID/cancel. The fake agent answers from the
markers of the question; nothing here is a paid model."""

from __future__ import annotations

import pytest
from api_helpers import R, ctx_of
from engine_stubs import wait_for_sync
from test_api_integration import live  # noqa: F401  (fixture)

from mifal import features, lab
from mifal.home import Home, home_dir

ASK = f"{R}/lab/ask"
AGENT = {"X-Mifal-Agent": "1"}


@pytest.fixture
def on():
    features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")


def finish(live, question: str) -> dict:
    r = live.post(ASK, json={"question": question})
    assert r.status_code == 202, r.text
    first = r.json()
    assert first["state"] == "running" and first["max_usd"] == 0.5 and first["result"] is None
    return wait_for_sync(lambda: (a := live.get(f"{ASK}/{first['id']}").json())["state"] != "running" and a)


@pytest.mark.parametrize("method,path,body", [
    ("post", "", {"question": "does it help?"}), ("get", "/abc", None), ("post", "/abc/cancel", None),
])
def test_with_the_toggle_off_every_route_is_a_404_feature_off(live, method, path, body):
    r = getattr(live, method)(ASK + path, **({"json": body} if body is not None else {}))
    assert r.status_code == 404 and r.json()["reason"] == "feature_off"


def test_a_question_is_answered_with_a_draft_that_fills_the_wizard(live, on):
    a = finish(live, "does high effort help the Planner?")
    assert a["state"] == "done"
    r = a["result"]
    assert r["answer"] == "draft" and r["plan"]["change"]["field"] == "planner_effort" and r["before"]["count"]["counted"] == 0
    assert r["before"]["power_text"] and r["why"]["tickets"]
    assert live.get(f"{R}/lab/experiments").json()["items"] == []  # nothing was saved


def test_the_checked_plan_can_be_saved_as_it_is(live, on):
    plan = finish(live, "does high effort help the Planner?")["result"]["plan"]
    saved = live.post(f"{R}/lab/experiments", json=plan)
    assert saved.status_code == 201, saved.text
    d = saved.json()
    assert d["state"] == "draft" and d["before"]["budget_usd"] == 40.0 and d["before"]["estimate"] is not None
    assert d["before"]["power"] is not None and "Trial" in d["before"]["trials_text"]


def test_a_missing_block_and_a_question_that_cannot_be_tested(live, on):
    m = finish(live, "do brain notes help the Planner? [fake:missing]")["result"]
    assert m["answer"] == "missing_block" and m["missing"]["block"] and m["ticket"]["title"].startswith("Lab block: ") and m["plan"]
    c = finish(live, "is the code nice? [fake:cannot]")["result"]
    assert c["answer"] == "cannot_test" and c["reason"] and c["explore_note"] and c["plan"] is None


def test_a_draft_that_breaks_a_rule_comes_back_as_an_error_with_the_cost(live, on):
    a = finish(live, "does it help? [fake:bad-draft]")
    assert a["state"] == "failed" and a["code"] == "draft_refused" and a["result"] is None
    assert a["error"].startswith("error: ") and "tickets must be a whole number from 10 to 60" in a["error"] and a["cost_usd"] > 0


def test_a_failing_agent_is_an_error_not_a_hang(live, on):
    a = finish(live, "does it help? [fake:fail]")
    assert a["state"] == "failed" and a["code"] == "agent_failed" and "Fake Lab question failure" in a["error"]


@pytest.mark.parametrize("body,words", [
    ({}, "question must be text"), ({"question": 5}, "question must be text"), ({"question": "  "}, "empty"),
    ({"question": "x" * 1001}, "1001"), ({"question": "ok?", "approve": 1}, "unknown field approve"),
])
def test_a_bad_question_is_a_422_with_the_error_line(live, on, body, words):
    r = live.post(ASK, json=body)
    assert r.status_code == 422 and r.json()["reason"] == "lab_refused" and words in r.json()["detail"] and " next: " in r.json()["detail"]


def test_a_mifal_agent_may_read_a_question_but_neither_ask_nor_cancel(live, on):
    a = finish(live, "does it help?")
    assert live.get(f"{ASK}/{a['id']}", headers=AGENT).status_code == 200
    for r in (live.post(ASK, json={"question": "does it help?"}, headers=AGENT), live.post(f"{ASK}/{a['id']}/cancel", headers=AGENT)):
        assert r.status_code == 403 and r.json()["reason"] == "agent_refused"


def test_an_unknown_question_is_a_404(live, on):
    for r in (live.get(f"{ASK}/nope"), live.post(f"{ASK}/nope/cancel")):
        assert r.status_code == 404 and r.json()["detail"].startswith("error: no question nope")


def test_cancelling_a_finished_question_changes_nothing(live, on):
    a = finish(live, "does it help?")
    r = live.post(f"{ASK}/{a['id']}/cancel")
    assert r.status_code == 200 and r.json() == a


def test_with_the_runtime_off_the_answer_is_a_503_with_the_next_step(live, on):
    ctx_of(live).runtime = None
    r = live.post(ASK, json={"question": "does it help?"})
    assert r.status_code == 503 and r.json()["reason"] == "runtime_off" and " next: " in r.json()["detail"]


def test_a_second_question_while_one_runs_is_a_409(live, on):
    rt = ctx_of(live).runtime
    rt.lab_asks._items["x"] = lab_running()
    r = live.post(ASK, json={"question": "does it help?"})
    assert r.status_code == 409 and "another question is still running" in r.json()["detail"]
    rt.lab_asks._items.clear()


def lab_running():
    from mifal.lab_ask import _Ask

    return _Ask(id="x", repo="test", question="held?")
