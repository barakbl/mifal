"""The catalog of Lab blocks (#1460, docs/lab.md "Blocks"): the Planner Trial reads it, and a made-up change and measure, added
in the test only, run a Trial from draft to verdict without any other change of code. No paid model runs: `Scripted` answers."""

from __future__ import annotations

import asyncio
import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest
from api_helpers import R
from engine_stubs import Harness
from lab_helpers import REPO
from sqlmodel import Session
from test_lab_trial import (  # noqa: F401  (the fixtures of the Trial's tests apply to these too)
    _differences, _fresh_bench, _titled, lab_on, make, result, run, Scripted, state, still, trial, until,
)

from mifal import cli_lab_trial, features, lab, lab_blocks, lab_budget, lab_trial
from mifal.db import IssueRow, LabExperimentRow, LabJobRow
from mifal.home import Home, home_dir
from mifal.models import OPUS, SONNET
from mifal.schemas import LabBlocks, LabExperimentDetail, LabTicketPlans

FIXTURE = Path(__file__).parent / "fixtures" / "lab_before_1460.json"


def _turns_change() -> lab_blocks.Change:
    """A change that exists only in these tests: the most turns the Planner may take."""

    def parse(value: Any, name: str) -> dict[str, Any]:
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise lab_blocks.BlockError(f"change.{name} must be a whole number of turns", "write it as 10")
        return {"max_turns": value}

    return lab_blocks.Change(
        "plan_turns", "planner", "The turns", "The most turns the Planner may take.", "number", ("max_turns",), ("max_turns",),
        parse, lambda req, settings: dataclasses.replace(req, max_turns=settings["max_turns"]),
    )


def _minutes_measure() -> lab_blocks.Measure:
    """A measure that exists only in these tests: how long the Planner took, in minutes. Lower is better."""
    return lab_blocks.Measure(
        "plan_minutes", "planner", "Planning time", "How long the Planner took.", "minutes", "lower", "Time says nothing about the plan.",
        lambda result: float(result["minutes"]),
    )


@pytest.fixture
def made_up(monkeypatch):
    monkeypatch.setitem(lab_blocks.CHANGES, "plan_turns", _turns_change())
    monkeypatch.setitem(lab_blocks.MEASURES, "plan_minutes", _minutes_measure())


class Timed(Scripted):
    """A side with more turns finishes sooner; a ticket adds a little, so the differences are not all equal."""

    async def run(self, req, on_trace):
        res = await super().run(req, on_trace)
        if res.status != "ok":
            return res
        ticket = int(req.ticket)
        minutes = (4.0 if req.max_turns == 10 else 2.5) + 0.1 * (ticket % 3)
        return dataclasses.replace(res, duration_ms=int(minutes * 60_000))


def _plan(**kw: Any) -> dict[str, Any]:
    return {"change": {"field": "plan_turns", "a": 10, "b": 20}, "main_measure": "plan_minutes", "min_difference": 0.5, **kw}


# -- the whole way with blocks that are made up in the test ---------------------------------------------------------------------


def test_a_made_up_change_and_measure_run_a_trial_from_draft_to_verdict_with_the_smaller_number_better(tmp_path, monkeypatch, made_up):
    async def main():
        h, world, _agent = make(tmp_path, monkeypatch, tickets=14)
        agent = Timed(world)
        h.ports.agents = agent  # type: ignore[assignment]
        _titled(h, list(range(1, 8)))
        i = trial(h, **_plan())
        assert state(h, i) == "running"
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        row = lab.get_row(h.engine, i)
        res = result(h, i)
        # the change reached the request of each side, and nothing else differs
        by_ticket: dict[str, list] = {}
        for r in agent.requests:
            by_ticket.setdefault(r.ticket, []).append(r)
        for one, two in by_ticket.values():
            assert _differences(one, two) == {"max_turns"} and {one.max_turns, two.max_turns} == {10, 20}
        pinned = lab.ticket_list(row)["planner"]["sides"]
        assert (pinned["a"]["max_turns"], pinned["b"]["max_turns"]) == (10, 20)
        assert pinned["a"]["model"] == pinned["b"]["model"] and pinned["a"]["effort"] == pinned["b"]["effort"]  # the rest is equal
        # side B (20 turns) is faster on every ticket, so it is the better one, though its numbers are smaller
        assert res["counts"]["text"] == "better on 10, worse on 0, equal on 0 of 10"
        assert res["verdict"] == "clear" and row.verdict == "clear"
        assert res["mean_difference"] == pytest.approx(-1.5) and res["low"] <= res["mean_difference"] <= res["high"] < 0
        assert "minutes" in res["reason"] and "B is clearly better by at least 0.5 minutes" in res["reason"]
        assert res["limit_note"] == "Time says nothing about the plan."
        assert "leans" in res  # a measure where lower is better says the side itself: the sign of the difference does not
        assert res["sides"]["a"]["mean_measure"] == pytest.approx(4.1, abs=0.2) and res["sides"]["b"]["mean_measure"] == pytest.approx(2.6, abs=0.2)
        assert all(r["difference"] < 0 for r in res["rows"])
        extra = lab_trial.extras(h.project, h.engine, row)
        assert extra["measure"] == {"id": "plan_minutes", "name": "Planning time", "unit": "minutes", "direction": "lower"}
        assert extra["limit_note"] == "Time says nothing about the plan."
        assert {r["outcome"] for r in extra["ticket_rows"]} == {"better"}
        assert extra["sides"]["a"]["max_turns"] == 10 and extra["sides"]["b"]["max_turns"] == 20
        LabExperimentDetail.model_validate({**lab.detail(h.engine, row), **extra})
        plans = lab_trial.ticket_plans(row, lab_budget.jobs_of(h.engine, i), res["rows"][0]["ticket"])
        LabTicketPlans.model_validate(plans)
        assert plans["a"]["value"] > plans["b"]["value"]
        # the CLI says the same: the smaller number is the better one, and the unit
        lines = "\n".join(cli_lab_trial.trial_lines({**lab.view(row), **extra}, color=False))
        assert "main measure: Planning time in minutes, lower is better" in lines
        assert "(better means side B: the side with the smaller number is the better one)" in lines
        assert "mean difference (B minus A): -1.50 minutes (90% range" in lines and "max turns 10" in lines and "max turns 20" in lines
        assert "(in minutes; lower is better)" in lines
        text = "\n".join(cli_lab_trial.format_ticket(plans, color=False, measure=extra["measure"]))
        assert "Planning time: " in text and " minutes" in text
        await h.rt.stop()

    run(main())


def test_the_same_numbers_with_a_measure_where_higher_is_better_make_b_worse(tmp_path, monkeypatch, made_up):
    """The direction is the only difference: the smaller number now loses."""
    monkeypatch.setitem(lab_blocks.MEASURES, "plan_minutes", dataclasses.replace(_minutes_measure(), direction="higher"))

    async def main():
        h, world, _agent = make(tmp_path, monkeypatch, tickets=14)
        h.ports.agents = Timed(world)  # type: ignore[assignment]
        i = trial(h, **_plan())
        await h.rt.start()
        await until(lambda: state(h, i) == "counted", "the Trial counts")
        res = result(h, i)
        assert res["counts"]["text"] == "better on 0, worse on 10, equal on 0 of 10" and res["verdict"] == "worse"
        assert {r["outcome"] for r in lab_trial.extras(h.project, h.engine, lab.get_row(h.engine, i))["ticket_rows"]} == {"worse"}
        await h.rt.stop()

    run(main())


def test_an_unknown_change_or_measure_is_refused_with_the_ones_that_exist(tmp_path, monkeypatch, made_up):
    h, _world, _agent = make(tmp_path, monkeypatch, tickets=12)
    bad_change = lab_trial.PlannerTrial()
    i = lab.create(h.engine, REPO, {**_body(), "change": {"field": "plan_color", "a": "x", "b": "y"}}, "owner").id
    with pytest.raises(lab.LabError) as err:
        bad_change.check(lab.get_row(h.engine, i))
    assert err.value.status == 422
    for name in ("planner_model", "planner_effort", "planner_model_effort", "plan_turns"):
        assert name in err.value.message
    assert "not 'plan_color'" in err.value.message and err.value.message.startswith("error: ") and " next: " in err.value.message
    j = lab.create(h.engine, REPO, {**_body(), "main_measure": "speed"}, "owner").id
    with pytest.raises(lab.LabError) as err:
        bad_change.check(lab.get_row(h.engine, j))
    assert err.value.status == 422 and "file_match or right_files or cost_usd or minutes or turns or plan_minutes" in err.value.message and "not 'speed'" in err.value.message


def _body() -> dict[str, Any]:
    from lab_helpers import body

    return body(tickets=10, looks=[10])


def test_a_bare_number_is_a_side_only_for_a_change_of_that_type(tmp_path, monkeypatch, made_up):
    h, _world, _agent = make(tmp_path, monkeypatch, tickets=12)
    lab.create(h.engine, REPO, {**_body(), "change": {"field": "plan_turns", "a": 10, "b": 20}}, "owner")  # a number for a number
    for field in ("planner_model", "no_such_change"):
        with pytest.raises(lab.LabError) as err:
            lab.create(h.engine, REPO, {**_body(), "change": {"field": field, "a": 10, "b": 20}}, "owner")
        assert err.value.status == 422 and "must be a word or a flat set of settings" in err.value.message
    with pytest.raises(lab.LabError):  # a bool is no number
        lab.create(h.engine, REPO, {**_body(), "change": {"field": "plan_turns", "a": True, "b": False}}, "owner")
    i = lab.create(h.engine, REPO, {**_body(), "change": {"field": "plan_turns", "a": 0, "b": 5}}, "owner").id
    with pytest.raises(lab.LabError) as err:  # the block's own parser says what is wrong
        lab_trial.PlannerTrial().check(lab.get_row(h.engine, i))
    assert "whole number of turns" in err.value.message and "next: write it as 10" in err.value.message


def test_the_template_names_the_changes_and_the_measures_of_the_catalog(made_up):
    text = lab.template()
    assert "plan_turns (the turns)" in text and "plan_minutes (planning time)" in text and "planner_effort (the effort)" in text
    assert "plan_turns" not in lab.TEMPLATE  # the constant was made before the blocks were added


def test_a_stored_experiment_with_a_measure_that_left_the_catalog_still_reads_as_file_match(tmp_path, monkeypatch):
    h, _world, _agent = make(tmp_path, monkeypatch, tickets=12)
    i = trial(h)
    with Session(h.engine) as s:
        row = s.get(LabExperimentRow, i)
        row.main_measure = "gone"
        s.add(row)
        s.commit()
    extra = lab_trial.extras(h.project, h.engine, lab.get_row(h.engine, i))
    assert extra["measure"] is None and extra["limit_note"] == lab_blocks.LIMIT_NOTE


# -- the catalog itself ---------------------------------------------------------------------------------------------------------


def test_the_catalog_lists_todays_blocks():
    cat = lab_blocks.catalog()
    LabBlocks.model_validate(cat)
    assert [s["id"] for s in cat["steps"]] == ["planner"]
    assert [c["id"] for c in cat["changes"]] == [
        "planner_model", "planner_effort", "planner_model_effort", "planner_brain_notes", "planner_instructions", "planner_turns",
    ]
    by = {c["id"]: c for c in cat["changes"]}
    assert [v["value"] for v in by["planner_effort"]["values"]] == ["low", "medium", "high", "xhigh", "max"]
    assert [v["label"] for v in by["planner_effort"]["values"]] == ["Low effort", "Medium effort", "High effort", "Extra high effort", "Max effort"]
    assert by["planner_model"]["open"] is True and by["planner_effort"]["open"] is False
    assert {v["value"] for v in by["planner_model"]["values"]} >= {SONNET, OPUS}
    assert [v["label"] for v in by["planner_model"]["values"] if v["value"] == SONNET] == ["Sonnet 5.6"]
    assert by["planner_model_effort"]["combines"] == ["planner_model", "planner_effort"] and by["planner_model_effort"]["values"] == []
    assert {c["id"]: c["type"] for c in cat["changes"]} == {
        "planner_model": "choice", "planner_effort": "choice", "planner_model_effort": "choice", "planner_brain_notes": "on_off",
        "planner_instructions": "text", "planner_turns": "number",
    }
    ms = {m["id"]: m for m in cat["measures"]}
    assert set(ms) == {"file_match", "right_files", "cost_usd", "minutes", "turns"}
    for m in (ms["file_match"], ms["right_files"]):
        assert (m["unit"], m["direction"], m["spread"], m["limit_note"]) == ("fraction", "higher", 0.29, lab_trial.LIMIT_NOTE)
    for name, unit in (("cost_usd", "USD"), ("minutes", "minutes"), ("turns", "turns")):
        assert (ms[name]["unit"], ms[name]["direction"], ms[name]["spread"]) == (unit, "lower", None)
    assert [n["id"] for n in cat["numbers"]] == ["cost_usd", "minutes", "turns", "file_match", "recall", "precision", "hits"]


def test_a_block_added_in_a_test_shows_in_the_catalog(made_up):
    cat = lab_blocks.catalog()
    LabBlocks.model_validate(cat)
    assert "plan_turns" in [c["id"] for c in cat["changes"]]
    m = next(m for m in cat["measures"] if m["id"] == "plan_minutes")
    assert (m["unit"], m["direction"], m["spread"]) == ("minutes", "lower", None)


def test_the_route_serves_the_catalog_behind_the_lab_toggle(client):
    features.set_feature(Home(home_dir()), lab.TOGGLE, "off", by="test")  # the Trial tests' fixture turned it on
    off = client.get(f"{R}/lab/blocks")
    assert off.status_code == 404 and off.json()["reason"] == "feature_off"
    features.set_feature(Home(home_dir()), lab.TOGGLE, "on", by="test")
    r = client.get(f"{R}/lab/blocks")
    assert r.status_code == 200 and r.json() == json.loads(json.dumps(lab_blocks.catalog()))
    assert client.get("/api/repos/nothing/lab/blocks").status_code == 404


# -- a stored experiment from before this ticket looks the same -------------------------------------------------------------------


@pytest.mark.parametrize("name", ["counted", "stopped"])
def test_a_stored_experiment_from_before_keeps_its_plan_hash_and_what_it_shows(tmp_path, name):
    saved = json.loads(FIXTURE.read_text())[name]
    h = Harness(tmp_path, loops=(), defaults={})
    with Session(h.engine) as s:
        s.add(LabExperimentRow(**saved["row"]))
        for job in saved["jobs"]:
            s.add(LabJobRow(**job))
        for number, title in saved["issues"].items():
            s.add(IssueRow(number=int(number), title=title))
        s.commit()
    want = saved["expected"]
    row = lab.get_row(h.engine, saved["row"]["id"])
    assert lab.plan_hash(row) == want["plan_hash"] == want["stored_plan_hash"] == row.plan_hash
    assert row.verdict == want["verdict"] and lab.view(row)["result"] == want["view_result"]
    extra = lab_trial.extras(h.project, h.engine, row)
    for key in ("ticket_rows", "stopped_sides", "sides", "progress", "limit_note"):
        assert extra[key] == want[key], key
    assert extra["measure"] == {"id": "file_match", "name": "File match", "unit": "fraction", "direction": "higher"}
    jobs = lab_budget.jobs_of(h.engine, row.id)
    if name == "counted":
        # the same jobs counted again give the same result, byte for byte
        verdict, again = asyncio.run(lab_trial.PlannerTrial().finish(h.engine, row, jobs))
        assert [verdict, json.loads(json.dumps(again))] == want["finish"]
        plans = lab_trial.ticket_plans(row, jobs, want["ticket"])
        assert json.loads(json.dumps(plans)) == want["ticket_plans"] and "value" not in plans["a"] | plans["b"]
        assert all("mean_measure" not in s for s in again["sides"].values())
