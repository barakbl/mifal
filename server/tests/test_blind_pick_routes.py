"""Issue #1473: what the served run, step and step files say while an answer round is open (through the real routes)."""

from __future__ import annotations

import json
import random

import pytest
from api_helpers import R, app_client, ctx_of, step, stub_factory, write_run
from test_blind_pick import NOW, WHY, q

from mifal import blind_pick
from mifal.runtime.paths import RuntimePaths
from mifal.schemas import PlannerOutput, Risk, StepReview


@pytest.fixture
def api(project, web_dist):
    with app_client(project, web_dist, runtime_factory=stub_factory([])) as c:
        yield c


def _seed(project, engine, state: str = "first") -> StepReview:
    item = q("q1", rec="b", recommended_why=WHY)
    review = StepReview(kind="questions", questions=[item.question], question_items=[item])
    review.picks = blind_pick.start_round(review, NOW, random.Random(5))
    if state == "sent":
        blind_pick.put_first(review, 1, [("q1", "b", None)], NOW)
    steps = [step(1, "n_plan", "Planner", role="planner"), step(2, "n_ask", "Ask", "review", status="waiting", review=review)]
    write_run(project, engine, "7", 1, status="waiting", workflow_id="default", steps=steps)
    d = RuntimePaths(project).step_dir("7", 1, "01-planner")
    (d / "blobs").mkdir(parents=True, exist_ok=True)
    planner = PlannerOutput(risk=Risk(level="low", note=""), questions=[item], plan_md=f"The plan: {WHY}")
    (d / "planner.json").write_text(planner.model_dump_json(), encoding="utf-8")
    for name in ("output.md", "stdout.log", "blobs/1.txt"):
        (d / name).write_text(f"{name}: {WHY}", encoding="utf-8")
    return review


def test_while_the_pick_is_hidden_no_served_planner_or_review_text_has_it(api, project):
    review = _seed(project, ctx_of(api).engine)
    order = review.picks.questions[0].order
    body = api.get(f"{R}/runs/7/1/steps/01-planner").json()
    assert body["output"] == blind_pick.HIDDEN_TEXT
    assert body["planner"]["plan_md"] == blind_pick.HIDDEN_TEXT
    q1 = body["planner"]["questions"][0]
    assert q1["recommended"] is None and q1["recommended_why"] == "" and [o["id"] for o in q1["options"]] == order
    asked = api.get(f"{R}/runs/7/1/steps/02-ask").json()
    assert asked["review"]["question_items"][0]["recommended"] is None
    assert WHY not in api.get(f"{R}/runs/7/1").text and WHY not in asked["review"]["question_items"][0]["recommended_why"]
    for name in ("output.md", "stdout.log", "blobs/1.txt"):
        assert api.get(f"{R}/runs/7/1/steps/01-planner/files/{name}").text == blind_pick.HIDDEN_TEXT, name


def test_after_the_first_pick_the_planner_text_is_served_again(api, project):
    _seed(project, ctx_of(api).engine, "sent")
    body = api.get(f"{R}/runs/7/1/steps/01-planner").json()
    assert body["output"] == f"output.md: {WHY}"
    assert WHY in api.get(f"{R}/runs/7/1/steps/01-planner/files/output.md").text
    assert json.loads(api.get(f"{R}/runs/7/1/steps/01-planner").text)["planner"]["questions"][0]["recommended"] == "b"
    assert WHY in api.get(f"{R}/runs/7/1/steps/01-planner").json()["planner"]["plan_md"]


def _events(api, project, state: str):
    from datetime import UTC, datetime

    from mifal.runtime.manager import store

    engine = ctx_of(api).engine
    _seed(project, engine, state)
    opt = {"action": "answer", "label": f"Answer {WHY}", "why": WHY, "params": {"text": WHY}}
    store.add_event(engine, "decision", f"Pick: {WHY}", at=datetime.now(UTC), ticket=7, data={"analysis": WHY, "options": [opt], "recommended": 0})
    store.add_event(engine, "draft", WHY, at=datetime.now(UTC), ticket=7, data={"text": WHY, "why": WHY})
    return api.get(f"{R}/manager/events").json()


def test_the_manager_activity_log_has_no_recommendation_while_the_round_is_open(api, project):
    events = _events(api, project, "first")
    assert {e["kind"] for e in events} == {"decision", "draft"}
    assert WHY not in json.dumps(events)
    assert all(e["data"].get("recommended") is None for e in events if e["kind"] == "decision")


def test_the_manager_activity_log_shows_the_recommendation_after_the_first_pick(api, project):
    events = _events(api, project, "sent")
    assert WHY in json.dumps(events)
