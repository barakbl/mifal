"""Issue #827: the Planner's Coder tip: validation, the plan comment, the run API and the Model tips report."""

from __future__ import annotations

import json
import logging
import os

import pytest
from test_dashboard import dash, t, two  # noqa: F401  (`two` is a fixture)

from mifal.runtime import status_comment
from mifal.runtime.coder_tip import coder_tip_line
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.roles import normalize_planner, planner_schema
from mifal.runtime.runindex import RunIndex, save_record
from mifal.schemas import CoderTip, PlannerOutput, Risk, RunRecord, StepRecord

RISK = {"level": "low", "note": "n"}


def plan(tip) -> PlannerOutput:
    return PlannerOutput.model_validate({"risk": RISK, "plan_md": "p", "coder_tip": tip})


def test_planner_output_with_and_without_a_tip():
    assert PlannerOutput.model_validate({"risk": RISK}).coder_tip is None
    p = plan({"model": "opus", "effort": "high", "why": "state machine"})
    assert p.coder_tip == CoderTip(model="opus", effort="high", why="state machine")
    assert PlannerOutput.model_validate_json(p.model_dump_json()).coder_tip == p.coder_tip  # planner.json round trip


def test_invalid_values_drop_the_tip_not_the_plan(caplog):
    caplog.set_level(logging.WARNING)
    for bad in (
        {"model": "gpt", "effort": "high", "why": "x"}, {"model": "opus", "effort": "huge", "why": "x"},
        {"model": "opus", "effort": "high", "why": "  "}, "opus", {},
    ):
        p = plan(bad)
        assert p.coder_tip is None and p.plan_md == "p" and p.risk.level == "low"
    assert "unknown model" in caplog.text and "unknown effort" in caplog.text and "empty why" in caplog.text


def test_a_full_model_id_maps_to_the_family_and_why_is_cleaned():
    p = plan({"model": "Claude-Opus-5-5", "effort": "MAX", "why": " a \n b "})
    assert p.coder_tip == CoderTip(model="opus", effort="max", why="a b")


def test_normalize_planner_keeps_the_tip_and_the_schema_has_it():
    p, _ = normalize_planner(plan({"model": "sonnet", "effort": "low", "why": "docs"}), ["code"], 0)
    assert p.coder_tip is not None and p.coder_tip.model == "sonnet"
    assert "coder_tip" in planner_schema(["code"], 0)["properties"]


def record(tip, steps=()) -> RunRecord:
    return RunRecord(ticket="7", seq=1, kind="issue", status="running", coder_tip=tip, steps=list(steps),
                     created_at=t(9), risk=Risk(level="low", note=""))


def coder(i, model, effort, status="succeeded", **kw) -> StepRecord:
    return StepRecord(id=f"{i:02d}-coder", index=i, node_id=f"c{i}", node_type="agent", node_name="Coder", role="coder",
                      status=status, model=model, effort=effort, started_at=t(9), **kw)  # type: ignore[arg-type]


TIP = CoderTip(model="opus", effort="high", why="concurrency in 6 files")


def test_the_plan_comment_shows_the_tip_and_what_ran():
    assert "Coder tip" not in status_comment.render(record(None))
    before = status_comment.render(record(TIP))
    assert "**Coder tip:** opus · high — concurrency in 6 files" in before and "ran:" not in before
    after = status_comment.render(record(TIP, [coder(1, "claude-sonnet-5-5", "medium")]))
    assert "opus · high — concurrency in 6 files, ran: sonnet · medium" in after
    assert coder_tip_line(record(None)) == ""


def test_the_line_says_when_the_ticket_own_setting_or_low_effort_left_the_run_out():
    from mifal.schemas import TipEffortRecord
    rec = record(TIP, [coder(1, "claude-sonnet-5-5", "low")])
    rec.tip_effort = TipEffortRecord(mode="on", hard=True, group="low", own_setting=True, to="low")
    assert coder_tip_line(rec).endswith("ran: sonnet · low (your setting)")
    rec.tip_effort = TipEffortRecord(mode="compare", hard=True, group="low", own_setting=False, to="low")
    assert coder_tip_line(rec).endswith("(low effort: left out of the comparison)")


def test_the_run_api_carries_the_tip(client, two):
    a, _ = two
    rec = record(TIP, [coder(1, "claude-sonnet-5-5", "medium")])
    save_record(RuntimePaths(a.project), rec)
    RunIndex(a.project, a.engine).upsert(rec)
    d = client.get("/api/repos/test/runs/7/1").json()
    assert d["record"]["coder_tip"]["model"] == "opus"
    assert d["record"]["steps"][0]["model"] == "claude-sonnet-5-5"


def seed(ctx, ticket, tip, ran, *, status="succeeded", cost=1.0, extra=()):
    steps = [] if ran is None else [coder(1, ran[0], ran[1])]
    rec = RunRecord(ticket=ticket, seq=1, kind="issue", status=status, created_at=t(9), started_at=t(9), finished_at=t(9, 13),
                    coder_tip=tip, cost_usd=cost, steps=steps + list(extra))  # type: ignore[arg-type]
    save_record(RuntimePaths(ctx.project), rec)
    RunIndex(ctx.project, ctx.engine).upsert(rec)


def test_the_report_groups_and_averages(client, two):
    a, b = two
    ci = StepRecord(id="02-ci", index=2, node_id="ci", node_type="check", node_name="CI", check_kind="ci",
                    status="failed", started_at=t(9))
    rv = StepRecord(id="03-rv", index=3, node_id="rv", node_type="agent", node_name="Review", role="reviewer",
                    status="succeeded", verdict="approve", started_at=t(9))
    seed(a, "1", CoderTip(model="opus", effort="high", why="w"), ("claude-sonnet-5-5", "medium"), cost=2.0, extra=[ci, rv])
    seed(a, "2", CoderTip(model="opus", effort="high", why="w"), ("claude-sonnet-5-5", "medium"), cost=4.0)
    seed(a, "3", CoderTip(model="sonnet", effort="low", why="w"), ("claude-sonnet-5-5", "low"))
    seed(b, "4", CoderTip(model="opus", effort="max", why="w"), ("claude-opus-5-5", "max"))
    seed(b, "5", CoderTip(model="opus", effort="max", why="w"), None)  # no Coder step yet
    seed(b, "6", None, ("claude-sonnet-5-5", "low"))  # no tip: not in the report
    groups = {g["key"]: g for g in dash(client)["breakdowns"]["model_tips"]}
    assert set(groups) == {"tip_opus_ran_sonnet", "tip_sonnet_ran_sonnet", "matched", "other"}
    g = groups["tip_opus_ran_sonnet"]
    assert g["label"] == "tip opus, ran sonnet" and g["count"] == 2
    assert g["avg_cost_usd"] == 3.0 and g["avg_ci_failures"] == 0.5 and g["avg_review_rounds"] == 0.5
    assert g["avg_coder_rounds"] == 1.0
    row = next(r for r in g["runs"] if r["ticket"] == "1")
    assert (row["tip"], row["ran"], row["ci_failures"], row["review_rounds"], row["outcome"]) == (
        "opus · high", "sonnet · medium", 1, 1, "succeeded")
    assert groups["matched"]["runs"][0]["ticket"] == "4" and groups["other"]["runs"][0]["ran"] is None
    assert groups["tip_sonnet_ran_sonnet"]["count"] == 1
    assert all(r["ticket"] != "6" for gg in groups.values() for r in gg["runs"])


def test_the_owner_chose_group(client, two):
    """Issue #832: a run with an owner change is its own group, with or without a tip, and says if it followed the tip."""
    from mifal.schemas import ModelChange, ModelEffort

    a, _ = two
    change = ModelChange(at=t(9), to=ModelEffort(model="opus", effort="high"), first_step="01-coder", followed_tip=True)
    rec = RunRecord(ticket="8", seq=1, kind="issue", status="succeeded", created_at=t(9), started_at=t(9), finished_at=t(9, 13),
                    coder_tip=TIP, steps=[coder(1, "claude-opus-5-5", "high")], model_changes=[change])
    plain = rec.model_copy(update={"ticket": "9", "coder_tip": None})
    for r in (rec, plain):
        save_record(RuntimePaths(a.project), r)
        RunIndex(a.project, a.engine).upsert(r)
    groups = dash(client)["breakdowns"]["model_tips"]
    assert [g["key"] for g in groups] == ["owner_chose"] and groups[0]["label"] == "owner chose" and groups[0]["count"] == 2
    row = next(r for r in groups[0]["runs"] if r["ticket"] == "8")
    assert (row["owner_change"], row["followed_tip"], row["ran"]) == ("opus · high", True, "opus · high")
    assert json.loads(RuntimePaths(a.project).run_json("8", 1).read_text())["model_changes"][0]["from"] == {"model": None, "effort": None}


def test_no_tips_no_groups(client, two):
    assert dash(client)["breakdowns"]["model_tips"] == []


def test_a_run_stores_the_tip_in_planner_json_and_the_comment(tmp_path):
    """The fake planner emits a tip on `[fake:tip:opus:high]`: it reaches run.json, planner.json and the comment."""
    import asyncio

    from engine_stubs import Harness
    from test_prod_verify_agents import PLAIN

    async def main():
        h = Harness(tmp_path, responses=[PLAIN])
        await h.rt.start()
        n = h.issue("Rework the queue [fake:tip:opus:high]")
        m = h.issue("Plain ticket")
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.coder_tip is not None and (rec.coder_tip.model, rec.coder_tip.effort) == ("opus", "high")
        planner = next(s for s in rec.steps if s.files.planner)
        stored = PlannerOutput.model_validate_json((h.paths.step_dir(str(n), 1, planner.id) / "planner.json").read_text())
        assert stored.coder_tip == rec.coder_tip
        assert "**Coder tip:** opus · high" in status_comment.render(rec)
        assert h.record(m).coder_tip is None
        await h.rt.stop()

    asyncio.run(main())


# issue #894: read_tip_run caches by (path, mtime, size)
def _tip_json(paths, ticket, seq, tip_model, cost=1.0):
    path = paths.run_json(ticket, seq)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"status": "succeeded", "cost_usd": cost, "coder_tip": {"model": tip_model} if tip_model else None, "steps": []}), encoding="utf-8")
    return path


@pytest.fixture
def tip_cache(project):
    from mifal import dashboard_tips
    dashboard_tips.clear_tip_cache()
    yield dashboard_tips, RuntimePaths(project)
    dashboard_tips.clear_tip_cache()


def _count_reads(monkeypatch):
    from pathlib import Path
    reads = []
    real = Path.read_text

    def counting(self, *a, **kw):
        reads.append(self)
        return real(self, *a, **kw)

    monkeypatch.setattr(Path, "read_text", counting)
    return reads


def test_an_unchanged_run_json_is_read_once(tip_cache, monkeypatch):
    mod, paths = tip_cache
    _tip_json(paths, "1", 1, "opus")
    reads = _count_reads(monkeypatch)
    a = mod.read_tip_run(paths, "r", "R", "1", 1, False)
    b = mod.read_tip_run(paths, "r2", "R2", "1", 1, False)
    assert len(reads) == 1
    assert a[0].tip == b[0].tip == "opus" and a[0] is not b[0]
    assert (a[0].repo, b[0].repo, b[0].repo_name, b[0].ticket, b[0].seq) == ("r", "r2", "R2", "1", 1)


def test_a_changed_mtime_rereads(tip_cache, monkeypatch):
    mod, paths = tip_cache
    path = _tip_json(paths, "1", 1, "opus")
    first = mod.read_tip_run(paths, "r", "R", "1", 1, False)
    st = path.stat()
    _tip_json(paths, "1", 1, "opus", cost=2.0)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    reads = _count_reads(monkeypatch)
    second = mod.read_tip_run(paths, "r", "R", "1", 1, False)
    assert len(reads) == 1
    assert first[0].cost_usd == 1.0 and second[0].cost_usd == 2.0


def test_a_run_without_a_tip_is_cached_and_merged_overrides_outcome(tip_cache, monkeypatch):
    mod, paths = tip_cache
    _tip_json(paths, "1", 1, None)
    _tip_json(paths, "2", 1, "sonnet")
    reads = _count_reads(monkeypatch)
    assert mod.read_tip_run(paths, "r", "R", "1", 1, False) is None
    assert mod.read_tip_run(paths, "r", "R", "1", 1, False) is None
    assert len(reads) == 1
    assert mod.read_tip_run(paths, "r", "R", "2", 1, False)[0].outcome == "succeeded"
    assert mod.read_tip_run(paths, "r", "R", "2", 1, True)[0].outcome == "merged"
    assert mod.read_tip_run(paths, "r", "R", "2", 1, False)[0].outcome == "succeeded"
