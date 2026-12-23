"""Issue #832: a ticket's Coder model and effort: precedence, the next Coder step, the record, the API, the estimate."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from api_helpers import R, ctx_of
from engine_stubs import Harness, ScriptedChecks
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import seed

from mifal import model_override as mo
from mifal.agents import AgentMeta
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.runindex import save_record
from mifal.schemas import ModelEffort, RunRecord, RuntimeSettings, StepRecord

SETTINGS = RuntimeSettings()  # default model claude-sonnet-5-6
FILE = AgentMeta(file="coder.md", name="coder", role=None, tools=None, max_turns=None, timeout_s=None, model="claude-haiku-5-5", body="", effort="low")


def run(coro):
    return asyncio.run(coro)


# ---- precedence ----------------------------------------------------------------------------------------------


def test_precedence_override_node_file_default():
    assert mo.resolve_coder(None, None, None, SETTINGS) == (SETTINGS.default_model, SETTINGS.default_effort or "medium")
    assert mo.resolve_coder(None, None, FILE, SETTINGS) == ("claude-haiku-5-5", "low")  # the agent file
    assert mo.resolve_coder("claude-sonnet-5-6", "high", FILE, SETTINGS) == ("claude-sonnet-5-6", "high")  # the node
    assert mo.resolve_coder("claude-sonnet-5-6", "high", FILE, SETTINGS, "opus", "max") == ("claude-opus-5-6", "max")


def test_model_and_effort_override_separately():
    assert mo.resolve_coder("claude-sonnet-5-6", "high", FILE, SETTINGS, "opus", None) == ("claude-opus-5-6", "high")
    assert mo.resolve_coder("claude-sonnet-5-6", "high", FILE, SETTINGS, None, "low") == ("claude-sonnet-5-6", "low")


# ---- the API -------------------------------------------------------------------------------------------------


def test_the_api_validates_and_resets(live):
    seed(live, 601, "low")
    got = live.get(f"{R}/issues/601/model").json()
    assert got["model"] is None and got["effort"] is None and got["effective_model"] == got["default_model"] == "sonnet"
    put = live.put(f"{R}/issues/601/model", json={"model": "opus", "effort": "high"})
    assert put.status_code == 200 and put.json()["model"] == "opus" and put.json()["effective_effort"] == "high"
    assert live.get(f"{R}/issues/601/model").json()["effective_model"] == "opus"
    assert live.put(f"{R}/issues/601/model", json={"model": "gpt", "effort": None}).status_code == 422
    assert live.put(f"{R}/issues/601/model", json={"model": None, "effort": "huge"}).status_code == 422
    assert live.put(f"{R}/issues/9999/model", json={"model": "opus"}).status_code == 404
    assert live.get(f"{R}/issues/9999/model").status_code == 404
    reset = live.put(f"{R}/issues/601/model", json={"model": None, "effort": None}).json()
    assert reset["model"] is None and reset["effective_model"] == "sonnet"
    engine = ctx_of(live).engine
    assert mo.get_ticket(engine, 601) == (None, None)
    pending = mo.take_pending(engine, 601)  # the two changes wait for the next Coder step
    assert [(c.to.model, c.to.effort) for c in pending] == [("opus", "high"), ("sonnet", RuntimeSettings().default_effort or "medium")]
    assert pending[0].from_.model == "sonnet" and mo.take_pending(engine, 601) == []


def test_an_unchanged_put_records_nothing(live):
    seed(live, 602, "low")
    live.put(f"{R}/issues/602/model", json={"model": None, "effort": None})
    assert mo.take_pending(ctx_of(live).engine, 602) == []


def test_the_change_is_an_event_of_the_latest_run(live):
    seed(live, 603, "low")
    ctx = ctx_of(live)
    paths = RuntimePaths(ctx.project)
    rec = RunRecord(ticket="603", seq=1, kind="issue", status="running", created_at="2026-01-01T00:00:00+00:00")
    save_record(paths, rec)
    ctx.runtime.index.upsert(rec)
    assert live.put(f"{R}/issues/603/model", json={"model": "opus", "effort": "high"}).status_code == 200
    events = [json.loads(x) for x in paths.events("603", 1).read_text().splitlines()]
    assert [e["type"] for e in events] == ["model.changed"] and events[0]["data"]["to"]["model"] == "opus"


# ---- the engine ----------------------------------------------------------------------------------------------


def coder_models(h: Harness, n: int) -> list[tuple[str | None, str | None]]:
    return [(s.model, s.effort) for s in h.record(n).steps if s.role == "coder"]


def change(h: Harness, n: int, fam: str | None, effort: str | None) -> None:
    """What `PUT /issues/{n}/model` does to the engine's state."""
    before = mo.get_ticket(h.engine, n)
    assert mo.set_ticket(h.engine, n, fam, effort)
    mo.add_pending(h.engine, n, ModelEffort(model=before[0], effort=before[1]), ModelEffort(model=fam, effort=effort))


def test_a_queued_ticket_uses_it_from_its_first_coder_step(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue("Do a small thing", labels=())
        await h.rt.sync_now()
        change(h, n, "opus", "max")
        h.gh.add_labels(n, ["mifal:ready"])
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded"
        assert coder_models(h, n)[0] == ("claude-opus-5-6", "max")
        [c] = rec.model_changes
        assert c.first_step == next(s.id for s in rec.steps if s.role == "coder")
        assert c.to == ModelEffort(model="opus", effort="max") and c.by == "owner"
        assert [e["type"] for e in h.events(n) if e["type"] == "model.applied"] == ["model.applied"]
        assert "model_changes" in json.loads(h.paths.run_json(str(n), rec.seq).read_text())
        await h.rt.stop()

    run(main())


def test_a_change_mid_run_applies_at_the_next_coder_step(tmp_path):
    async def main():
        h = Harness(tmp_path, checks=ScriptedChecks({"lint.sh": ["fail", "pass"]}))  # a failed lint: a second Coder round
        await h.rt.start()
        seen: list[tuple[str, str | None]] = []
        n = h.issue("Do a small thing", labels=())
        await h.rt.sync_now()
        real = h.agents.run

        async def spy(req: Any, sink: Any) -> Any:
            if req.role == "coder":
                seen.append((req.model, req.effort))
                if len(seen) == 1:  # the owner moves the sliders while the first Coder step is running
                    change(h, n, "opus", "high")
            return await real(req, sink)

        h.agents.run = spy  # type: ignore[method-assign]
        h.gh.add_labels(n, ["mifal:ready"])
        await h.run_to_idle()
        rec = h.record(n)
        coders = [s for s in rec.steps if s.role == "coder"]
        assert len(coders) >= 2, [s.node_name for s in rec.steps]
        assert seen[0][0] == "claude-sonnet-5-6" and coders[0].model == "claude-sonnet-5-6"  # finished on its model
        assert (coders[1].model, coders[1].effort) == ("claude-opus-5-6", "high")  # the next step uses the new one
        [c] = rec.model_changes
        assert c.first_step == coders[1].id and c.to == ModelEffort(model="opus", effort="high")
        await h.rt.stop()

    run(main())


def test_it_lasts_after_the_run_and_resets_to_default(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue("Do a small thing", labels=())
        await h.rt.sync_now()
        change(h, n, "opus", None)
        h.gh.add_labels(n, ["mifal:ready"])
        await h.run_to_idle()
        await h.rt.sync_now()
        assert mo.get_ticket(h.engine, n) == ("opus", None)  # a sync, a retry or a feedback run keeps it
        assert mo.resolve_for_ticket(h.engine, n, None, None, None, SETTINGS)[0] == "claude-opus-5-6"
        change(h, n, None, None)
        assert mo.resolve_for_ticket(h.engine, n, None, None, None, SETTINGS)[0] == "claude-sonnet-5-6"
        [reset] = [(c.to.model, c.to.effort) for c in mo.take_pending(h.engine, n)]  # the first run consumed the first
        assert reset == (None, None)
        await h.rt.stop()

    run(main())


# ---- the estimate --------------------------------------------------------------------------------------------


def seed_costs(paths: RuntimePaths, ticket: str, rows: list[tuple[str, str, float]]) -> None:
    steps = [
        StepRecord(
            id=f"{i:02d}-coder", index=i, node_id=f"c{i}", node_type="agent", node_name="Coder", role="coder",
            status="succeeded", model=model, effort=effort, cost_usd=cost,  # type: ignore[arg-type]
            started_at=f"2026-01-01T00:{i:02d}:00+00:00",
        )
        for i, (model, effort, cost) in enumerate(rows, 1)
    ]
    save_record(paths, RunRecord(ticket=ticket, seq=1, kind="issue", status="succeeded", steps=steps,
                                 created_at="2026-01-01T00:00:00+00:00"))


def test_the_estimate_from_history(live):
    seed(live, 604, "low")
    paths = RuntimePaths(ctx_of(live).project)
    seed_costs(paths, "1", [("claude-sonnet-5-6", "medium", 1.0)] * 5 + [("claude-opus-5-6", "high", 5.0)] * 6)
    est = mo.estimate(paths, ("claude-sonnet-5-6", "medium"), ("claude-opus-5-6", "high"))
    assert (est.from_usd, est.to_usd, est.basis, est.cheaper) == (1.0, 5.0, "history", False)
    assert (est.from_samples, est.to_samples) == (5, 6)
    back = mo.estimate(paths, ("claude-opus-5-6", "high"), ("claude-sonnet-5-6", "medium"))
    assert back.cheaper and back.from_usd == 5.0 and back.to_usd == 1.0


def test_the_estimate_falls_back_to_the_price_ratio_with_little_history(live):
    seed(live, 605, "low")
    paths = RuntimePaths(ctx_of(live).project)
    seed_costs(paths, "1", [("claude-sonnet-5-6", "medium", 0.9)] * 5 + [("claude-opus-5-6", "high", 1.8)] * 2)
    est = mo.estimate(paths, ("claude-sonnet-5-6", "medium"), ("claude-opus-5-6", "high"))
    assert est.basis == "price_ratio" and est.to_samples == 2 and est.from_usd == 0.9
    assert mo.PRICE_RATIO["opus"] == 2.0  # Opus costs 2x Sonnet (#1349)
    assert est.to_usd == pytest.approx(1.8)  # derived from the repo's Coder cost: 2 x Sonnet's 0.9
    empty = mo.estimate(RuntimePaths(ctx_of(live).project), ("claude-sonnet-5-6", "low"), ("claude-opus-5-6", "low"))
    assert empty.basis == "price_ratio"


def test_the_estimate_api(live):
    seed(live, 606, "low")
    got = live.get(f"{R}/issues/606/model/estimate", params={"model": "opus", "effort": "high"})
    assert got.status_code == 200 and got.json()["basis"] == "price_ratio" and got.json()["from_usd"] is None
    assert live.get(f"{R}/issues/606/model/estimate", params={"model": "gpt"}).status_code == 422
    assert live.get(f"{R}/issues/9999/model/estimate").status_code == 404


def test_the_averages_are_kept_per_model_id(live):
    seed(live, 606, "low")
    paths = RuntimePaths(ctx_of(live).project)
    seed_costs(paths, "1", [("claude-sonnet-5-5", "medium", 1.0)] * 5 + [("claude-sonnet-5-6", "medium", 3.0)] * 5)
    old = mo.estimate(paths, ("claude-sonnet-5-5", "medium"), ("claude-sonnet-5-6", "medium"))
    assert (old.from_usd, old.to_usd, old.basis) == (1.0, 3.0, "history")  # not mixed into 2.0
    assert (old.from_model, old.to_model) == ("claude-sonnet-5-5", "claude-sonnet-5-6")
    few = mo.estimate(paths, ("claude-sonnet-5-5", "medium"), ("claude-opus-5-6", "medium"))
    assert few.basis == "price_ratio" and few.to_model == "claude-opus-5-6"
