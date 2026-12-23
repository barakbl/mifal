"""Issue #1308: the Planner's effort tip: the decision, the record, the dialog and preset, and `<synthetic>`."""

from __future__ import annotations

import asyncio
import json

import pytest
from api_helpers import R, ctx_of
from engine_stubs import Harness, ScriptedChecks
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import seed
from test_merge_manager import merge_manager, merge_on  # noqa: F401  (fixture)
from test_merge_stage import Fixer, fake, landed_pr, merge, moving, set_resolver, shell_exits, stage_env  # noqa: F401

from mifal import merge_stage
from mifal import model_override as mo
from mifal.agents import AgentMeta
from mifal.runtime import coder_preset
from mifal.runtime.coder_tip import coder_tip_line, ran_of
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.runindex import save_record
from mifal.schemas import CoderTip, RepoSettings, RunRecord, RuntimeSettings, StepRecord
from mifal.settings import load_repo_settings, load_settings, save_repo_settings

OPUS = CoderTip(model="opus", effort="high", why="state machine")
XHIGH = CoderTip(model="sonnet", effort="xhigh", why="wide")
MAX = CoderTip(model="sonnet", effort="max", why="wide")
EASY = CoderTip(model="sonnet", effort="medium", why="docs")
LOW_OPUS = CoderTip(model="opus", effort="low", why="x")


def set_mode(project, mode: str) -> None:
    save_repo_settings(project, load_repo_settings(project).model_copy(update={"tip_effort": mode}))


def settings(mode: str, effort: str | None = None) -> RuntimeSettings:
    return RuntimeSettings(tip_effort=mode, default_effort=effort)


def meta(effort: str | None) -> AgentMeta:
    return AgentMeta(file="coder.md", name="coder", role=None, tools=None, max_turns=None, timeout_s=None, model=None, body="", effort=effort)


def effort_of(mode, tip, number=2, node=None, file=None, override=None, default=None):
    return mo.resolve_coder(node, None if node is None else node, meta(file) if file else None, settings(mode, default),
                            None, override, tip, number)[1]


# ---- the decision, one test per rule ---------------------------------------------------------------------------


def test_off_changes_nothing_and_sends_the_explicit_default_effort():  # #1349: every step sends an effort
    assert effort_of("off", OPUS) == "medium"
    assert effort_of("off", OPUS, default="low") == "low"
    assert mo.resolve_coder_decision(None, None, None, settings("off"), None, None, OPUS, 2)[2] is None


def test_on_raises_a_hard_ticket_to_high():
    assert effort_of("on", OPUS, 3) == "high" and effort_of("on", OPUS, 2) == "high"
    rec = mo.resolve_coder_decision(None, None, None, settings("on", "low"), None, None, OPUS, 3)[2]
    assert rec is not None and (rec.mode, rec.hard, rec.group, rec.from_, rec.to) == ("on", True, "high", "low", "high")
    assert "raised" in rec.reason


def record_of(mode, tip, number, configured=None, model=None, effort=None, node_effort=None):
    return mo.resolve_coder_decision(None, node_effort, meta(configured) if configured else None, settings(mode),
                                     model, effort, tip, number)[2]


def test_the_group_follows_the_effort_that_ran():
    rec = record_of("compare", OPUS, 5, configured="high")  # odd, already at high: ran high
    assert rec is not None and (rec.group, rec.own_setting) == ("high", False)
    rec = record_of("on", OPUS, 3, effort="low")  # the owner's low wins: left out
    assert rec is not None and (rec.group, rec.own_setting, rec.to) == ("low", True, "low")
    rec = record_of("on", OPUS, 3, model="sonnet")  # model only, still the ticket's own setting
    assert rec is not None and (rec.own_setting, rec.group) == (True, "high")
    rec = record_of("compare", OPUS, 5, configured="low")  # low from the agent file: left out, not the owner
    assert rec is not None and (rec.group, rec.own_setting) == ("low", False)
    even, odd = record_of("compare", OPUS, 4), record_of("compare", OPUS, 5)  # nothing configured
    assert even is not None and odd is not None and (even.group, odd.group) == ("high", "medium")


def test_compare_even_runs_high_and_odd_stays():
    assert effort_of("compare", OPUS, 4) == "high"
    assert effort_of("compare", OPUS, 5) == "medium"
    odd = mo.resolve_coder_decision(None, None, None, settings("compare", "low"), None, None, OPUS, 5)[2]
    assert odd is not None and (odd.group, odd.from_, odd.to, odd.reason) == ("low", "low", "low", "compare: stays on low")
    assert effort_of("compare", OPUS, 5) == effort_of("compare", OPUS, 5)  # the same number, the same group


def test_an_opus_tip_is_hard_even_at_low_effort_and_the_model_never_changes():
    model, effort, rec, _ = mo.resolve_coder_decision(None, None, None, settings("on"), None, None, LOW_OPUS, 2)
    assert effort == "high" and model == "claude-sonnet-5-6" and rec is not None and rec.hard


def test_xhigh_and_max_tips_give_high():
    assert effort_of("on", XHIGH) == "high" and effort_of("on", MAX) == "high"


def test_an_easy_tip_changes_nothing_and_never_lowers():
    assert effort_of("on", EASY) == "medium"
    assert effort_of("on", EASY, node="high") == "high"
    rec = mo.resolve_coder_decision(None, None, None, settings("on"), None, None, EASY, 2)[2]
    assert rec is not None and (rec.hard, rec.group) == (False, "easy")


def test_no_tip_is_as_today():
    assert effort_of("on", None) == "medium"  # explicit medium: nothing configured
    assert effort_of("on", None, default="low") == "low"
    assert effort_of("off", None) == "medium"


def test_the_ticket_override_beats_the_tip():
    assert effort_of("on", OPUS, override="low") == "low"
    rec = mo.resolve_coder_decision(None, None, None, settings("on"), None, "low", OPUS, 2)[2]
    assert rec is not None and rec.reason == "the ticket's own setting wins"


def test_a_node_or_agent_file_already_high_or_more_stays():
    assert effort_of("on", OPUS, node="high") == "high"
    assert effort_of("on", OPUS, node="max") == "max"
    assert effort_of("on", OPUS, file="xhigh") == "xhigh"
    assert effort_of("on", OPUS, default="max") == "max"
    assert effort_of("on", OPUS, node="low") == "high"  # the tip beats the node when it raises


def test_nothing_configured_starts_medium_explicitly_with_on_and_compare():
    assert effort_of("on", EASY) == "medium" and effort_of("compare", EASY) == "medium"
    assert effort_of("compare", OPUS, 5) == "medium"
    assert effort_of("off", EASY) == "medium"


def test_the_setting_merges_global_and_repo(project):
    assert load_settings(project).tip_effort == "off"
    set_mode(project, "compare")
    assert load_settings(project).tip_effort == "compare"


# ---- the engine ------------------------------------------------------------------------------------------------


def coders(h: Harness, n: int) -> list[StepRecord]:
    return [s for s in h.record(n).steps if s.role == "coder"]


def test_a_hard_ticket_with_on_runs_first_and_fix_rounds_at_high_and_records_it(tmp_path):
    async def main():
        h = Harness(tmp_path, checks=ScriptedChecks({"lint.sh": ["fail", "pass"]}), runtime_settings={"tip_effort": "on"})
        await h.rt.start()
        n = h.issue("Rework the queue [fake:tip:opus:high]")
        await h.run_to_idle()
        rec = h.record(n)
        cs = coders(h, n)
        assert len(cs) >= 2 and all(s.effort == "high" for s in cs), [(s.node_name, s.effort) for s in cs]
        assert all(s.model == "claude-sonnet-5-6" for s in cs)
        assert rec.tip_effort is not None and (rec.tip_effort.mode, rec.tip_effort.group, rec.tip_effort.to) == ("on", "high", "high")
        stored = json.loads(h.paths.run_json(str(n), rec.seq).read_text())["tip_effort"]
        assert stored["from"] == "medium" and stored["to"] == "high" and stored["hard"] is True
        assert [e_["type"] for e_ in h.events(n) if e_["type"] == "tip.effort"] == ["tip.effort"]
        assert "ran: sonnet · high (raised by the tip)" in coder_tip_line(rec)
        await h.rt.stop()

    asyncio.run(main())


def test_a_ticket_without_a_tip_starts_medium_explicitly_with_on(tmp_path):
    async def main():
        h = Harness(tmp_path, runtime_settings={"tip_effort": "on"})
        await h.rt.start()
        n = h.issue("Plain ticket")
        await h.run_to_idle()
        assert [s.effort for s in coders(h, n)] == ["medium"]
        await h.rt.stop()

    asyncio.run(main())


def test_off_sends_the_default_effort_and_records_it(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue("Rework the queue [fake:tip:opus:high]")
        await h.run_to_idle()
        assert h.record(n).tip_effort is None and all(s.effort == "medium" for s in coders(h, n))
        await h.rt.stop()

    asyncio.run(main())


def test_a_retry_in_compare_stays_in_its_group(tmp_path):
    async def main():
        h = Harness(tmp_path, runtime_settings={"tip_effort": "compare"})
        await h.rt.start()
        n = h.issue("Rework the queue [fake:tip:opus:high]")
        await h.run_to_idle()
        first = h.record(n).tip_effort
        assert first is not None and first.group == ("high" if n % 2 == 0 else "medium")
        # the decision depends on the ticket number alone: a retry (a new run) or a restart gives the same answer
        again = mo.resolve_coder_decision(None, None, None, load_settings(h.project), None, None, OPUS, n)[2]
        assert again is not None and again.group == first.group and again.to == first.to
        await h.rt.stop()

    asyncio.run(main())


# ---- the dialog and the send-back preset ----------------------------------------------------------------------


def run_with_tip(live, number: int, tip: CoderTip = OPUS) -> None:
    ctx = ctx_of(live)
    rec = RunRecord(ticket=str(number), seq=1, kind="issue", status="running", created_at="2026-01-01T00:00:00+00:00", coder_tip=tip)
    save_record(RuntimePaths(ctx.project), rec)
    ctx.runtime.index.upsert(rec)


def test_the_dialog_shows_the_effort_that_will_run(live):
    seed(live, 611, "low")
    run_with_tip(live, 611)
    assert live.get(f"{R}/issues/611/model").json()["effective_effort"] == "medium"  # off: the explicit default
    set_mode(ctx_of(live).project, "on")
    got = live.get(f"{R}/issues/611/model").json()
    assert got["effective_effort"] == "high" and got["default_effort"] == "high" and got["effort"] is None
    live.put(f"{R}/issues/611/model", json={"model": None, "effort": "low"})  # the person's choice wins
    assert live.get(f"{R}/issues/611/model").json()["effective_effort"] == "low"
    pair = mo.current_pair(ctx_of(live).engine, ctx_of(live).project, ctx_of(live).workflows, 611)
    assert pair is not None and pair.effort == "low"
    live.put(f"{R}/issues/611/model", json={"model": None, "effort": None})
    pair = mo.current_pair(ctx_of(live).engine, ctx_of(live).project, ctx_of(live).workflows, 611)
    assert pair is not None and pair.effort == "high"


def test_the_send_back_preset_current_shows_the_tip_effort(live):
    seed(live, 612, "low")
    run_with_tip(live, 612)
    set_mode(ctx_of(live).project, "on")
    ctx = ctx_of(live)
    current = mo.current_pair(ctx.engine, ctx.project, ctx.workflows, 612)
    assert current is not None and current.effort == "high"
    # `for_issue` takes `current` from the same function (no review waits here, so it answers None)
    assert coder_preset.for_issue(ctx, 612) is None


# ---- the merge stage's fix round ---------------------------------------------------------------------------------


def test_a_merge_stage_fix_round_runs_at_high(live, moving, stage_env, monkeypatch):
    shell_exits(monkeypatch, [1, 1, 0])
    pr, _ = landed_pr(live, 420, "medium")
    ctx = ctx_of(live)
    merge_manager._write_mark(ctx.engine, 420, {"pr": pr, "sha": fake(live).get_pr(pr).head_sha, "run": 1})
    save_record(RuntimePaths(ctx.project), RunRecord(ticket="420", seq=1, kind="issue", status="succeeded", created_at="2026-01-01T00:00:00+00:00", coder_tip=OPUS))
    real = merge_stage.load_settings  # the repo setting, without rewriting the repo's merge settings
    monkeypatch.setattr(merge_stage, "load_settings", lambda *a, **kw: real(*a, **kw).model_copy(update={"tip_effort": "on"}))
    fixer = Fixer()
    set_resolver(live, fixer)
    merge(live, 420)
    assert len(fixer.requests) == 1 and fixer.requests[0].effort == "high"


# ---- `<synthetic>` -----------------------------------------------------------------------------------------------


def test_a_synthetic_model_is_never_recorded(tmp_path, monkeypatch):
    from claude_agent_sdk import AssistantMessage
    from runner_helpers import Collector, agent_request

    from mifal.runtime import agent_sdk

    class Client:
        def __init__(self, options) -> None:
            pass

        async def connect(self) -> None:
            pass

        async def query(self, prompt) -> None:
            pass

        async def receive_response(self):
            yield AssistantMessage(content=[], model="claude-sonnet-5-5")
            yield AssistantMessage(content=[], model="<synthetic>")  # Claude Code's own last message
            raise RuntimeError("stop")

        async def disconnect(self) -> None:
            pass

    monkeypatch.setattr(agent_sdk, "ClaudeSDKClient", Client)
    res = asyncio.run(agent_sdk.SdkAgentRunner().run(agent_request(tmp_path), Collector()))
    assert res.model == "claude-sonnet-5-5"


def test_ran_of_ignores_synthetic_and_uses_the_started_model():
    steps = [StepRecord(id="04-coder", index=4, node_id="c", node_name="Coder", node_type="agent", role="coder",
                        model="<synthetic>", model_started="claude-opus-5-5", effort="high")]
    assert ran_of(steps) == ("opus", "high")
    steps[0].model_started = None
    assert ran_of(steps) == (None, "high")


def test_a_stored_synthetic_run_is_grouped_by_its_started_model_or_unknown(tmp_path):
    from mifal import dashboard_tips

    def write(ticket, started):
        paths = RuntimePaths(_project(tmp_path))
        path = paths.run_json(ticket, 1)
        path.parent.mkdir(parents=True, exist_ok=True)
        step = {"role": "coder", "index": 1, "attempt": 1, "status": "succeeded", "model": "<synthetic>", "effort": "medium"}
        if started:
            step["model_started"] = started
        path.write_text(json.dumps({"status": "succeeded", "coder_tip": {"model": "opus", "effort": "high", "why": "x"}, "steps": [step]}), encoding="utf-8")
        return paths

    dashboard_tips.clear_tip_cache()
    p1 = write("1", "claude-sonnet-5-5")
    row, ran = dashboard_tips.read_tip_run(p1, "r", "r", "1", 1, False)
    assert ran == "sonnet" and row.ran == "sonnet · medium"
    p2 = write("2", None)
    row, ran = dashboard_tips.read_tip_run(p2, "r", "r", "2", 1, False)
    assert ran is None and row.ran == "medium"
    assert dashboard_tips._group_key(row.tip, ran) == "other"
    dashboard_tips.clear_tip_cache()


def _project(tmp_path):
    from mifal.config import load_project
    from engine_stubs import make_repo, seed_repo

    root = tmp_path / "p"
    if not root.exists():
        make_repo(root)
        seed_repo(load_project(root))
    return load_project(root)
