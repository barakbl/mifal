"""Issue #1350: the Planner's model tip: Off / On / Compare, the record, one comparison at a time, the dialog and the
dashboard's two groups. The tests use the fake agent: no paid model run."""

from __future__ import annotations

import asyncio
import json

import pytest
from api_helpers import R, ctx_of
from engine_stubs import Harness, ScriptedChecks
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import seed

from mifal import dashboard_model as dm
from mifal import model_override as mo
from mifal.agents import AgentMeta
from mifal.models import OPUS as OPUS_ID
from mifal.runtime.coder_tip import coder_tip_line
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.runindex import save_record
from mifal.schemas import CoderTip, RunRecord, RuntimeSettings, StepRecord
from mifal.schemas.model_override import TipEffortRecord, TipModelRecord
from mifal.settings import load_repo_settings, load_settings, save_repo_settings, tip_conflict

OPUS = CoderTip(model="opus", effort="high", why="state machine")
SONNET_HIGH = CoderTip(model="sonnet", effort="xhigh", why="wide")  # hard for the effort, not for the model
EASY = CoderTip(model="sonnet", effort="medium", why="docs")
SONNET_ID = "claude-sonnet-5-6"


def settings(model: str, effort: str = "off", default_model: str = SONNET_ID) -> RuntimeSettings:
    return RuntimeSettings(tip_model=model, tip_effort=effort, default_model=default_model)


def meta(model: str | None) -> AgentMeta:
    return AgentMeta(file="coder.md", name="coder", role=None, tools=None, max_turns=None, timeout_s=None, model=model, body="")


def model_of(mode, tip, number=2, node=None, file=None, override=None, default_model=SONNET_ID, effort="off"):
    return mo.resolve_coder(node, None, meta(file) if file else None, settings(mode, effort, default_model), override, None, tip, number)[0]


def record_of(mode, tip, number=2, **kw):
    return mo.resolve_coder_decision(None, None, None, settings(mode), kw.get("override"), None, tip, number)[3]


# ---- the decision, one test per rule ---------------------------------------------------------------------------


def test_off_changes_nothing_and_records_nothing():
    assert model_of("off", OPUS) == SONNET_ID
    assert record_of("off", OPUS) is None


def test_on_raises_a_ticket_whose_tip_says_opus_even_or_odd():
    assert model_of("on", OPUS, 2) == OPUS_ID and model_of("on", OPUS, 3) == OPUS_ID
    rec = record_of("on", OPUS, 3)
    assert rec is not None and (rec.mode, rec.hard, rec.group, rec.from_, rec.to) == ("on", True, "opus", SONNET_ID, OPUS_ID)
    assert rec.reason.startswith("raised") and rec.own_setting is False


def test_on_leaves_an_easy_ticket_and_a_ticket_without_a_tip_alone():
    assert model_of("on", EASY) == SONNET_ID and model_of("on", None) == SONNET_ID
    assert model_of("on", SONNET_HIGH) == SONNET_ID  # an effort alone never moves the model
    rec = record_of("on", EASY)
    assert rec is not None and rec.group == "easy" and not rec.hard
    assert record_of("on", None).group == "easy"  # type: ignore[union-attr]


def test_compare_gives_opus_to_even_ticket_numbers_only():
    assert model_of("compare", OPUS, 2) == OPUS_ID and model_of("compare", OPUS, 4) == OPUS_ID
    assert model_of("compare", OPUS, 3) == SONNET_ID and model_of("compare", OPUS, 7) == SONNET_ID
    odd = record_of("compare", OPUS, 3)
    assert odd is not None and (odd.group, odd.mode, odd.reason) == ("sonnet", "compare", "compare: stays on sonnet")
    assert record_of("compare", OPUS, 2).group == "opus"  # type: ignore[union-attr]


def test_a_tip_of_sonnet_never_moves_a_coder_off_opus():
    for mode in ("on", "compare"):
        for number in (2, 3):
            assert model_of(mode, EASY, number, node=OPUS_ID) == OPUS_ID
            assert model_of(mode, EASY, number, file=OPUS_ID) == OPUS_ID
            assert model_of(mode, EASY, number, default_model=OPUS_ID) == OPUS_ID
    assert model_of("compare", OPUS, 3, node=OPUS_ID) == OPUS_ID  # an odd ticket on an Opus node stays on Opus
    rec = record_of("on", OPUS)
    assert rec is not None
    again = mo.resolve_coder_decision(OPUS_ID, None, None, settings("on"), None, None, OPUS, 2)[3]
    assert again is not None and again.reason == "already on opus" and again.group == "opus"


def test_the_ticket_own_choice_wins_over_the_tip():
    assert model_of("on", OPUS, override="sonnet") == SONNET_ID
    assert model_of("compare", OPUS, 2, override="sonnet") == SONNET_ID
    assert model_of("compare", OPUS, 3, override="opus") == OPUS_ID
    rec = record_of("on", OPUS, override="sonnet")
    assert rec is not None and rec.own_setting and rec.reason == "the ticket's own setting wins"


def test_the_tip_beats_the_node_and_the_agent_file_when_it_raises():
    assert model_of("on", OPUS, node="claude-sonnet-5-5") == OPUS_ID
    assert model_of("on", OPUS, file="claude-sonnet-5-5") == OPUS_ID


def test_the_effort_is_resolved_for_the_model_that_runs():
    assert mo.resolve_coder_decision(None, None, None, settings("on", "on"), None, None, OPUS, 2)[:2] == (OPUS_ID, "high")


def test_both_comparisons_at_runtime_leave_the_model_alone():  # an old config; the page and the API refuse to save it
    model, _, effort_rec, model_rec = mo.resolve_coder_decision(None, None, None, settings("compare", "compare"), None, None, OPUS, 2)
    assert model == SONNET_ID and model_rec is None and effort_rec is not None


def test_the_conflict_sentence():
    assert tip_conflict("compare", "compare")
    assert "one comparison at a time" in (tip_conflict("compare", "compare") or "").lower()
    for pair in (("on", "compare"), ("compare", "on"), ("off", "compare"), ("compare", "off"), ("on", "on"), (None, None)):
        assert tip_conflict(*pair) is None


def set_modes(project, **kw) -> None:
    save_repo_settings(project, load_repo_settings(project).model_copy(update=kw))


def test_the_setting_merges_global_and_repo(project):
    assert load_settings(project).tip_model == "off"
    set_modes(project, tip_model="compare")
    assert load_settings(project).tip_model == "compare"
    set_modes(project, tip_model="on")
    assert load_settings(project).tip_model == "on"  # the repo's value beats the global one


# ---- the engine ------------------------------------------------------------------------------------------------


def coders(h: Harness, n: int) -> list[StepRecord]:
    return [s for s in h.record(n).steps if s.role == "coder"]


def test_on_runs_first_and_fix_rounds_on_opus_and_records_it(tmp_path):
    async def main():
        h = Harness(tmp_path, checks=ScriptedChecks({"lint.sh": ["fail", "pass"]}), runtime_settings={"tip_model": "on"})
        await h.rt.start()
        n = h.issue("Rework the queue [fake:tip:opus:high]")
        await h.run_to_idle()
        rec = h.record(n)
        cs = coders(h, n)
        assert len(cs) >= 2 and all(s.model == OPUS_ID for s in cs), [(s.node_name, s.model) for s in cs]
        assert rec.tip_model is not None and (rec.tip_model.mode, rec.tip_model.group, rec.tip_model.to) == ("on", "opus", OPUS_ID)
        stored = json.loads(h.paths.run_json(str(n), rec.seq).read_text())["tip_model"]
        assert stored["from"] == SONNET_ID and stored["to"] == OPUS_ID and stored["hard"] is True
        assert [e["type"] for e in h.events(n) if e["type"] == "tip.model"] == ["tip.model"]
        assert "ran: opus · " in coder_tip_line(rec) and "(raised by the tip)" in coder_tip_line(rec)
        await h.rt.stop()

    asyncio.run(main())


def test_off_and_an_easy_tip_run_on_the_default_model(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue("Rework the queue [fake:tip:opus:high]")
        await h.run_to_idle()
        off = h.record(n).tip_model  # off is pinned too (mode "off"), and says nothing on the run page or the dashboard
        assert off is not None and (off.mode, off.group, off.hard) == ("off", "easy", False)
        assert all(s.model == SONNET_ID for s in coders(h, n)) and "(" not in coder_tip_line(h.record(n)).split("ran:")[-1]
        await h.rt.stop()
        h2 = Harness(tmp_path / "two", runtime_settings={"tip_model": "on"})
        await h2.rt.start()
        m = h2.issue("Fix a typo [fake:tip:sonnet:medium]")
        await h2.run_to_idle()
        assert all(s.model == SONNET_ID for s in coders(h2, m)) and h2.record(m).tip_model.group == "easy"  # type: ignore[union-attr]
        await h2.rt.stop()

    asyncio.run(main())


def test_a_run_that_started_keeps_its_model_even_when_the_setting_changes():
    off = TipModelRecord(mode="off", hard=False, group="easy", from_=SONNET_ID, to=SONNET_ID)
    on = RuntimeSettings(tip_model="on")
    pinned = mo.pin_tip_model(on, off)  # started with the tip off, then the owner turned it on
    assert pinned.tip_model == "off"
    assert mo.resolve_coder_decision(None, None, None, pinned, None, None, OPUS, 2)[0] == SONNET_ID
    assert mo.resolve_coder_decision(None, None, None, on, None, None, OPUS, 2)[0] == OPUS_ID  # not pinned: it would raise
    raised = model_rec(mode="on")  # started on, then turned off or to compare
    for live_mode in ("off", "compare"):
        pinned = mo.pin_tip_model(RuntimeSettings(tip_model=live_mode), raised)
        assert pinned.tip_model == "on"
        assert mo.resolve_coder_decision(None, None, None, pinned, None, None, OPUS, 3)[0] == OPUS_ID
    assert mo.pin_tip_model(on, None) is on  # no record yet: the first Coder step decides


def test_compare_splits_by_ticket_number_and_a_retry_keeps_its_group(tmp_path):
    async def main():
        h = Harness(tmp_path, runtime_settings={"tip_model": "compare"})
        await h.rt.start()
        n = h.issue("Rework the queue [fake:tip:opus:high]")
        await h.run_to_idle()
        first = h.record(n).tip_model
        assert first is not None and first.group == ("opus" if n % 2 == 0 else "sonnet")
        assert all(s.model == (OPUS_ID if n % 2 == 0 else SONNET_ID) for s in coders(h, n))
        # the group depends on the ticket number alone: a retry (a new run) or a restart gives the same answer
        again = mo.resolve_coder_decision(None, None, None, load_settings(h.project), None, None, OPUS, n)[3]
        assert again is not None and again.group == first.group and again.to == first.to
        await h.rt.stop()

    asyncio.run(main())


def test_the_cost_limit_stops_a_run_with_the_model_tip_as_without_it(tmp_path):
    async def outcome(root, mode):
        h = Harness(root, runtime_settings={"tip_model": mode, "limits": {"run_max_cost_usd": 0.0001}})
        await h.rt.start()
        n = h.issue("Rework the queue [fake:tip:opus:high]")
        await h.run_to_idle()
        rec = h.record(n)
        got = (rec.status, rec.limits.run_max_cost_usd, [e["type"] for e in h.events(n) if e["type"] == "limit.hit"])
        await h.rt.stop()
        return got

    off = asyncio.run(outcome(tmp_path / "off", "off"))
    on = asyncio.run(outcome(tmp_path / "on", "on"))
    assert on == off and on[1] == 0.0001 and on[2] == ["limit.hit"]


# ---- one comparison at a time ------------------------------------------------------------------------------------


def test_the_global_settings_refuse_two_comparisons(live):
    body = live.get("/api/settings").json()
    ok = live.put("/api/settings", json={**body, "tip_effort": "compare", "tip_model": "on"})
    assert ok.status_code == 200 and ok.json()["tip_model"] == "on"
    refused = live.put("/api/settings", json={**body, "tip_effort": "compare", "tip_model": "compare"})
    assert refused.status_code == 409 and refused.json()["detail"] == tip_conflict("compare", "compare")
    assert live.get("/api/settings").json()["tip_model"] == "on"  # nothing was saved
    assert live.put("/api/settings", json={**body, "tip_effort": "on", "tip_model": "compare"}).status_code == 200


def test_the_repo_settings_refuse_two_comparisons_with_what_is_inherited(live):
    body = live.get("/api/settings").json()
    live.put("/api/settings", json={**body, "tip_effort": "compare"})
    # the repo inherits Compare for the effort: its own model Compare would make two comparisons
    refused = live.put(f"{R}/settings", json={"tip_model": "compare"})
    assert refused.status_code == 409 and refused.json()["detail"] == tip_conflict("compare", "compare")
    assert live.put(f"{R}/settings", json={"tip_model": "on"}).status_code == 200
    assert live.get(f"{R}/settings").json()["overrides"]["tip_model"] == "on"
    # the repo's effort Off lets its model be Compare although the global effort is Compare
    assert live.put(f"{R}/settings", json={"tip_effort": "off", "tip_model": "compare"}).status_code == 200
    # a repo whose model inherits a global Compare cannot turn the effort to Compare
    live.put("/api/settings", json={**body, "tip_effort": "off", "tip_model": "compare"})
    refused = live.put(f"{R}/settings", json={"tip_effort": "compare"})
    assert refused.status_code == 409


# ---- the dialog and the run page ---------------------------------------------------------------------------------


def run_with_tip(live, number: int, tip: CoderTip = OPUS) -> None:
    ctx = ctx_of(live)
    rec = RunRecord(ticket=str(number), seq=1, kind="issue", status="running", created_at="2026-01-01T00:00:00+00:00", coder_tip=tip)
    save_record(RuntimePaths(ctx.project), rec)
    ctx.runtime.index.upsert(rec)


def test_the_dialog_shows_the_model_that_will_run(live):
    seed(live, 621, "low")
    run_with_tip(live, 621)
    assert live.get(f"{R}/issues/621/model").json()["effective_model"] == "sonnet"
    set_modes(ctx_of(live).project, tip_model="on")
    got = live.get(f"{R}/issues/621/model").json()
    assert got["effective_model"] == "opus" and got["default_model"] == "opus" and got["model"] is None
    live.put(f"{R}/issues/621/model", json={"model": "sonnet", "effort": None})  # the person's choice wins
    assert live.get(f"{R}/issues/621/model").json()["effective_model"] == "sonnet"
    ctx = ctx_of(live)
    pair = mo.current_pair(ctx.engine, ctx.project, ctx.workflows, 621)
    assert pair is not None and pair.model == "sonnet"
    live.put(f"{R}/issues/621/model", json={"model": None, "effort": None})
    pair = mo.current_pair(ctx.engine, ctx.project, ctx.workflows, 621)
    assert pair is not None and pair.model == "opus"


def step(model: str) -> StepRecord:
    return StepRecord(id="04-coder", index=4, node_id="c", node_name="Coder", node_type="agent", role="coder", model=model, effort="high")


def tip_line(model: TipModelRecord | None, effort: TipEffortRecord | None = None, ran: str = OPUS_ID) -> str:
    rec = RunRecord(ticket="1", seq=1, kind="issue", status="running", created_at="2026-01-01T00:00:00+00:00", coder_tip=OPUS,
                    tip_model=model, tip_effort=effort, steps=[step(ran)])
    return coder_tip_line(rec)


def model_rec(**kw) -> TipModelRecord:
    base = dict(mode="on", hard=True, group="opus", from_=SONNET_ID, to=OPUS_ID, reason="raised to opus by the tip")
    return TipModelRecord(**{**base, **kw})  # type: ignore[arg-type]


def test_the_run_page_line_says_what_ran_and_why():
    assert tip_line(None) == "opus · high — state machine, ran: opus · high"
    assert tip_line(model_rec()).endswith("ran: opus · high (raised by the tip)")
    stays = model_rec(mode="compare", group="sonnet", to=SONNET_ID, reason="compare: stays on sonnet")
    assert tip_line(stays, ran=SONNET_ID).endswith("ran: sonnet · high (compare: stays on Sonnet)")
    assert tip_line(model_rec(own_setting=True, reason="the ticket's own setting wins")).endswith("(your setting)")
    raised_both = TipEffortRecord(mode="on", hard=True, group="high", from_="medium", to="high", reason="raised to high by the tip")
    assert tip_line(model_rec(), raised_both).count("raised by the tip") == 1


# ---- the dashboard -----------------------------------------------------------------------------------------------


def run(group="opus", *, rounds=1, coder_cost=1.0, cost=3.0, ms=60_000, status="succeeded", own=False, changes=False, hard=True) -> dict:
    steps = [{"role": "coder", "index": i + 1, "attempt": i + 1, "status": "succeeded", "cost_usd": coder_cost / rounds} for i in range(rounds)]
    data: dict = {"status": status, "cost_usd": cost, "duration_ms": ms, "steps": steps,
                  "tip_model": {"mode": "compare", "hard": hard, "group": group, "own_setting": own, "reason": "r"}}
    if changes:
        data["model_changes"] = [{"at": "t", "by": "owner", "to": {"model": "opus", "effort": "max"}}]
    return data


def test_the_dashboard_compares_the_two_groups():
    runs = [dm.parse_run(r) for r in (
        run("opus", rounds=1, coder_cost=2.0, cost=6.0, ms=100), run("opus", rounds=3, coder_cost=4.0, cost=10.0, ms=300, status="failed"),
        run("sonnet", rounds=2, coder_cost=1.0, cost=3.0, ms=200), run("sonnet", own=True), run("opus", changes=True),
    )]
    cmp = dm.compare([r for r in runs if r is not None])
    g = {x.key: x for x in cmp.groups}
    assert (g["opus"].runs, g["sonnet"].runs, cmp.owner_excluded) == (2, 1, 2)
    assert g["opus"].one_round_share == 0.5 and g["opus"].avg_coder_rounds == 2.0
    assert g["opus"].median_coder_cost_usd == 3.0 and g["opus"].median_run_cost_usd == 8.0 and g["opus"].median_run_ms == 200
    assert g["sonnet"].one_round_share == 0.0 and g["sonnet"].avg_coder_rounds == 2.0
    assert not g["opus"].enough and not cmp.enough  # fewer than 10 runs in a group: too few to tell


def test_ten_runs_in_each_group_are_enough():
    runs = [dm.parse_run(run(k)) for k in ("opus", "sonnet") for _ in range(10)]
    cmp = dm.compare([r for r in runs if r is not None])
    assert [g.enough for g in cmp.groups] == [True, True] and cmp.enough
    nine = [dm.parse_run(run(k)) for k in ("opus", "sonnet") for _ in range(9)]
    assert not dm.compare([r for r in nine if r is not None]).enough


def test_runs_without_a_record_or_an_opus_tip_or_not_finished_are_not_counted():
    assert dm.parse_run({"status": "succeeded", "steps": []}) is None
    assert dm.parse_run(run("opus", hard=False)) is None
    assert dm.parse_run(run("easy")) is None
    assert dm.parse_run({**run("opus"), "tip_model": {"mode": "off", "hard": False, "group": "easy"}}) is None  # a pinned off
    assert dm.parse_run(run("opus", status="running")) is None
    assert dm.compare([]).groups == []


def test_the_dashboard_endpoint_carries_the_comparison(live):
    body = live.get("/api/dashboard").json()
    assert body["breakdowns"]["model_comparison"] == {"groups": [], "owner_excluded": 0, "enough": False}


@pytest.fixture(autouse=True)
def _fresh_cache():
    dm.clear_cache()
    yield
    dm.clear_cache()
