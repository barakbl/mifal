"""Issue #1382: the stronger Planner: Off / On / Compare, its split, its record, and what it keeps over a retry. The tests use
the fake agent: no paid model run."""

from __future__ import annotations

import asyncio
import json

from api_helpers import R
from engine_stubs import Harness
from test_api_integration import live  # noqa: F401  (fixture)

from mifal import model_override as mo
from mifal.models import OPUS as OPUS_ID
from mifal.models import SONNET as SONNET_ID
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.coder_tip import planner_boost_line
from mifal.runtime.status_comment import render
from mifal.schemas import PlannerBoostRecord, RunRecord, RuntimeSettings, StepRecord
from mifal.settings import load_repo_settings, load_settings, save_repo_settings, tip_conflict
from mifal.workflows import WorkflowStore

FABLE_ID = "claude-fable-5-2"


def decide(mode, number=2, model=SONNET_ID, effort="medium"):
    return mo.decide_planner_boost(mode, number, model, effort)


# ---- the decision ------------------------------------------------------------------------------------------------


def test_off_changes_nothing_and_records_nothing():
    assert decide("off") == (SONNET_ID, "medium", None)
    assert decide("off", 3, OPUS_ID, None) == (OPUS_ID, None, None)


def test_on_runs_the_planner_on_opus_at_high_for_every_ticket():
    for number in (2, 3, 4, 5):
        model, effort, rec = decide("on", number)
        assert (model, effort) == (OPUS_ID, "high")
        assert rec is not None and (rec.mode, rec.group, rec.from_.model, rec.from_.effort) == ("on", "boosted", SONNET_ID, "medium")
        assert (rec.to.model, rec.to.effort) == (OPUS_ID, "high")


def test_compare_boosts_the_half_with_number_div_2_odd_and_the_other_stays():
    assert [mo.in_boosted_group(n) for n in range(8)] == [False, False, True, True, False, False, True, True]
    boosted = decide("compare", 2)
    assert boosted[:2] == (OPUS_ID, "high") and boosted[2] is not None and boosted[2].group == "boosted"
    stays = decide("compare", 4)
    assert stays[:2] == (SONNET_ID, "medium") and stays[2] is not None
    assert (stays[2].group, stays[2].reason) == ("stays", "compare: stays on sonnet · medium")
    assert stays[2].from_ == stays[2].to


def test_over_400_ticket_numbers_the_groups_are_equal_and_each_has_as_many_even_as_odd():
    numbers = range(1000, 1400)
    boosted = [n for n in numbers if mo.in_boosted_group(n)]
    stays = [n for n in numbers if not mo.in_boosted_group(n)]
    assert (len(boosted), len(stays)) == (200, 200)
    for group in (boosted, stays):
        assert sum(n % 2 == 0 for n in group) == sum(n % 2 == 1 for n in group) == 100
    # the Coder's comparisons split by even and odd: the Planner's split never lines up with them
    assert {n % 2 for n in boosted} == {0, 1}


def test_a_planner_is_never_lowered():
    # Opus at medium: the model stays, the effort rises
    model, effort, rec = decide("on", 2, OPUS_ID, "medium")
    assert (model, effort) == (OPUS_ID, "high") and rec is not None and rec.group == "own_setting"
    # Sonnet at max: the model rises, the effort stays at max
    model, effort, rec = decide("on", 2, SONNET_ID, "max")
    assert (model, effort) == (OPUS_ID, "max") and rec is not None and rec.group == "own_setting"
    # Opus at xhigh: nothing to raise
    model, effort, rec = decide("compare", 2, OPUS_ID, "xhigh")
    assert (model, effort) == (OPUS_ID, "xhigh") and rec is not None and rec.group == "own_setting" and rec.from_ == rec.to
    assert rec.reason == "your setting"
    # a model that is not Sonnet or Haiku (Fable) stays; the effort rises
    model, effort, rec = decide("on", 2, FABLE_ID, "low")
    assert (model, effort) == (FABLE_ID, "high") and rec is not None and rec.group == "own_setting"
    # the half that stays is never raised, and an own setting stays left out of the comparison
    model, effort, rec = decide("compare", 4, OPUS_ID, "medium")
    assert (model, effort) == (OPUS_ID, "medium") and rec is not None and rec.group == "own_setting"
    # no effort at all counts as below high
    assert decide("on", 2, SONNET_ID, None)[:2] == (OPUS_ID, "high")


def test_the_mode_a_ticket_started_with_is_kept():
    on = PlannerBoostRecord(mode="on", group="boosted", reason="r")
    cmp = PlannerBoostRecord(mode="compare", group="stays", reason="r")
    pin = mo.pin_planner_boost
    assert pin("off", on, False, None) == "on"  # the run's own record beats the live setting (a restart)
    assert pin("on", cmp, False, None) == "compare"
    assert pin("on", None, True, on) == "off"  # a Planner step of this run already ran without one
    assert pin("off", None, False, cmp) == "compare"  # a retry or a re-plan: an earlier run's record
    assert pin("compare", None, False, None) == "compare"  # a ticket that never had one follows the live setting
    assert pin("off", None, False, None) == "off"


def test_a_workflow_without_a_coder_is_not_a_normal_run(tmp_path):
    h = Harness(tmp_path)
    graph = WorkflowStore(h.project).version("default", 1).graph.model_copy(deep=True)
    assert mo.has_coder_node(h.project, graph)
    coder = [n for n in graph.nodes if n.type == "agent" and n.name == "Coder"]
    assert coder
    graph.nodes = [n for n in graph.nodes if n not in coder]
    assert not mo.has_coder_node(h.project, graph)


# ---- the setting -------------------------------------------------------------------------------------------------


def set_repo(project, **kw) -> None:
    save_repo_settings(project, load_repo_settings(project).model_copy(update=kw))


def test_the_setting_merges_global_and_repo(project):
    assert load_settings(project).planner_boost == "off"
    set_repo(project, planner_boost="compare")
    assert load_settings(project).planner_boost == "compare"
    set_repo(project, planner_boost=None)
    assert load_settings(project).planner_boost == "off"


def test_planner_boost_and_tip_effort_can_both_compare_but_not_the_two_tips(live):
    body = live.get("/api/settings").json()
    assert body["planner_boost"] == "off"
    ok = live.put("/api/settings", json={**body, "planner_boost": "compare", "tip_effort": "compare"})
    assert ok.status_code == 200 and ok.json()["planner_boost"] == "compare" and ok.json()["tip_effort"] == "compare"
    assert live.put("/api/settings", json={**body, "planner_boost": "compare", "tip_model": "compare"}).status_code == 200
    refused = live.put("/api/settings", json={**body, "planner_boost": "compare", "tip_effort": "compare", "tip_model": "compare"})
    assert refused.status_code == 409 and refused.json()["detail"] == tip_conflict("compare", "compare")
    assert live.get("/api/settings").json()["planner_boost"] == "compare"  # the refused save changed nothing


def test_the_repo_override_and_inherit(live):
    body = live.get("/api/settings").json()
    live.put("/api/settings", json={**body, "planner_boost": "on"})
    got = live.put(f"{R}/settings", json={"planner_boost": "compare", "tip_effort": "compare"})
    assert got.status_code == 200
    view = live.get(f"{R}/settings").json()
    assert view["overrides"]["planner_boost"] == "compare" and view["effective"]["planner_boost"] == "compare"
    assert live.put(f"{R}/settings", json={"planner_boost": None}).status_code == 200
    assert live.get(f"{R}/settings").json()["effective"]["planner_boost"] == "on"  # inherits the global value


# ---- the engine --------------------------------------------------------------------------------------------------


def planners(h: Harness, n: int, seq: int | None = None) -> list[StepRecord]:
    return [s for s in h.record(n, seq).steps if s.role == "planner" and s.node_type == "agent"]


def others(h: Harness, n: int, seq: int | None = None) -> list[StepRecord]:
    return [s for s in h.record(n, seq).steps if s.node_type == "agent" and s.role != "planner"]


def stored(h: Harness, n: int, seq: int | None = None) -> dict | None:
    rec = h.record(n, seq)
    return json.loads(h.paths.run_json(str(n), rec.seq).read_text()).get("planner_boost")


def test_off_starts_the_planner_as_before_and_records_nothing(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue("Rework the queue")
        await h.run_to_idle()
        assert [(s.model, s.effort) for s in planners(h, n)] == [(SONNET_ID, "medium")]
        assert stored(h, n) is None and not [e for e in h.events(n) if e["type"] == "planner.boost"]
        assert "**Planner:**" not in render(h.record(n))
        await h.rt.stop()

    asyncio.run(main())


def test_on_raises_the_planner_only_and_says_so(tmp_path):
    async def main():
        h = Harness(tmp_path, runtime_settings={"planner_boost": "on"})
        await h.rt.start()
        n = h.issue("Rework the queue")
        await h.run_to_idle()
        rec = h.record(n)
        assert [(s.model, s.effort) for s in planners(h, n)] == [(OPUS_ID, "high")]
        coders_and_reviewers = others(h, n)
        assert coders_and_reviewers and all(s.model == SONNET_ID for s in coders_and_reviewers), [(s.node_name, s.model) for s in coders_and_reviewers]
        assert rec.planner_boost is not None and (rec.planner_boost.mode, rec.planner_boost.group) == ("on", "boosted")
        data = stored(h, n)
        assert data is not None and data["from"] == {"model": SONNET_ID, "effort": "medium"} and data["to"] == {"model": OPUS_ID, "effort": "high"}
        events = [e for e in h.events(n) if e["type"] == "planner.boost"]
        assert len(events) == 1 and events[0]["data"]["to"]["model"] == OPUS_ID
        assert planner_boost_line(rec) == "ran: opus · high (stronger Planner)"
        await h.rt.stop()

    asyncio.run(main())


def test_compare_boosts_half_of_the_tickets_and_the_others_stay(tmp_path):
    async def main():
        h = Harness(tmp_path, runtime_settings={"planner_boost": "compare"})
        await h.rt.start()
        numbers = [h.issue(f"Rework the queue {i}") for i in range(4)]
        await h.run_to_idle()
        for n in numbers:
            rec = h.record(n)
            boosted = mo.in_boosted_group(n)
            assert rec.planner_boost is not None and rec.planner_boost.group == ("boosted" if boosted else "stays")
            assert [(s.model, s.effort) for s in planners(h, n)] == [(OPUS_ID, "high") if boosted else (SONNET_ID, "medium")]
            assert bool([e for e in h.events(n) if e["type"] == "planner.boost"]) is boosted  # said only when it raised
            line = planner_boost_line(rec)
            assert line == ("ran: opus · high (comparison)" if boosted else "ran: sonnet · medium (comparison: stays on sonnet · medium)")
        assert {mo.in_boosted_group(n) for n in numbers} == {True, False}
        await h.rt.stop()

    asyncio.run(main())


FAILING_UX = [{"match": {"node": "UX review"}, "error": "boom"}]


def test_a_retry_from_scratch_and_a_re_plan_keep_the_group_after_the_setting_changes(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=FAILING_UX, runtime_settings={"planner_boost": "on"})
        await h.rt.start()
        n = h.issue("Rework the queue")
        await h.run_to_idle()
        assert h.record(n).status == "failed" and h.record(n).planner_boost is not None
        set_repo(h.project, planner_boost="off")  # the owner turns it off while the ticket is failed
        h.ports.agents = FakeAgentRunner(None)
        await h.rt.retry_issue(n, "scratch")  # a retry from scratch is a new run with a new Planner step
        await h.rt.run_until_idle(30)
        again = h.record(n)
        assert again.seq == 2 and [(s.model, s.effort) for s in planners(h, n)] == [(OPUS_ID, "high")]
        assert again.planner_boost is not None and again.planner_boost.mode == "on"
        assert len([e for e in h.events(n) if e["type"] == "planner.boost"]) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_a_resume_carries_the_record_with_the_planner_step(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=FAILING_UX, runtime_settings={"planner_boost": "compare"})
        await h.rt.start()
        numbers = [h.issue(f"Rework {i}") for i in range(4)]
        await h.run_to_idle()
        before = {k: h.record(k).planner_boost for k in numbers}
        set_repo(h.project, planner_boost="off")
        h.ports.agents = FakeAgentRunner(None)
        for k in numbers:
            assert before[k] is not None
            await h.rt.retry_issue(k, "resume")
        await h.rt.run_until_idle(30)
        for k in numbers:
            after = h.record(k)
            assert after.seq == 2 and after.planner_boost == before[k]  # the Planner step is copied, not re-run
            assert len(planners(h, k)) == 1
        await h.rt.stop()

    asyncio.run(main())


def test_a_ticket_that_started_with_off_stays_off_when_the_setting_turns_on(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=FAILING_UX)
        await h.rt.start()
        n = h.issue("Rework the queue")
        await h.run_to_idle()
        assert h.record(n).planner_boost is None
        set_repo(h.project, planner_boost="on")
        h.ports.agents = FakeAgentRunner(None)
        await h.rt.retry_issue(n, "resume")  # the Planner step is copied: it ran without
        await h.rt.run_until_idle(30)
        resumed = h.record(n)
        assert resumed.status == "succeeded" and resumed.planner_boost is None
        assert [(s.model, s.effort) for s in planners(h, n)] == [(SONNET_ID, "medium")]
        await h.rt.stop()

    asyncio.run(main())


def test_a_planner_at_max_effort_is_not_lowered_and_is_left_out(tmp_path):
    async def main():
        h = Harness(tmp_path, runtime_settings={"planner_boost": "on", "default_effort": "max"})
        await h.rt.start()
        n = h.issue("Rework the queue")
        await h.run_to_idle()
        rec = h.record(n).planner_boost
        assert rec is not None and rec.group == "own_setting"  # max is high or more: the owner's own setting
        assert (rec.from_.model, rec.from_.effort) == (SONNET_ID, "max")
        assert [(s.model, s.effort) for s in planners(h, n)] == [(OPUS_ID, "max")]  # the model rises, the effort is not lowered
        await h.rt.stop()

    asyncio.run(main())


def test_the_status_comment_says_it():
    boost = PlannerBoostRecord(mode="compare", group="boosted", reason="r", to={"model": OPUS_ID, "effort": "high"})  # type: ignore[arg-type]
    step = StepRecord(id="02-planner", index=2, node_id="p", node_name="Planner", node_type="agent", role="planner", model=OPUS_ID, effort="high", status="succeeded")
    rec = RunRecord(ticket="1", seq=1, kind="issue", status="running", created_at="2026-01-01T00:00:00+00:00", planner_boost=boost, steps=[step])
    assert "**Planner:** ran: opus · high (comparison)" in render(rec)
    assert "**Planner:**" not in render(rec.model_copy(update={"planner_boost": None}))


def test_the_setting_defaults_to_off():
    assert RuntimeSettings().planner_boost == "off"
