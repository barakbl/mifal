"""Feature design: the `design` type, a run parked at the studio, studio jobs and the run budget."""

from __future__ import annotations

import asyncio

import pytest
from engine_stubs import Harness

from mifal import graph as graph_mod
from mifal import templates
from mifal.board import build_board
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.design_state import CHANGES_JSON, demo_file
from mifal.schemas import BUILTIN_TYPES, CloseReviewRequest, StartStudioJobRequest, WorkflowMeta
from mifal.studio import NotAStudioRun, Studio, StudioBudgetExceeded, StudioClosed, StudioError, spent_usd
from mifal.workflows import WorkflowStore


def run(coro):
    return asyncio.run(coro)


def setup_design(h: Harness) -> None:
    graph = templates.load_template("design", {})
    assert graph is not None
    store = WorkflowStore(h.project)
    store.create(WorkflowMeta(
        id="design", name="Feature design", description="Design", type="design", created_at="2026-01-01T00:00:09+00:00",
    ), graph)
    store.set_active("design", 1)


def studio_of(h: Harness) -> Studio:
    return Studio(h.project, h.rt.index, h.agents, h.bus)


def test_design_is_a_builtin_type_with_a_valid_template():
    t = next(t for t in BUILTIN_TYPES if t.id == "design")
    assert (t.name, t.icon, t.builtin, t.has_template) == ("Feature design", "palette", True, True)
    graph = templates.load_template("design", {})
    assert graph is not None
    assert [i for i in graph_mod.validate_graph(graph) if i.severity == "error"] == []
    assert [n.type for n in graph.nodes] == ["start", "studio", "end"]
    end = next(n for n in graph.nodes if n.type == "end")
    assert end.deliver is False


def test_a_studio_without_an_answered_edge_is_invalid():
    graph = templates.load_template("design", {})
    assert graph is not None
    graph.edges = [e for e in graph.edges if e.outcome != "answered"]
    assert any(i.code == "missing-edge" for i in graph_mod.validate_graph(graph))


def test_a_design_run_parks_frees_its_slot_and_shows_on_the_board(tmp_path):
    async def main():
        h = Harness(tmp_path, workflow=None, runtime_settings={"max_concurrent": 1})
        setup_design(h)
        await h.rt.start()
        n = h.issue("Design the settings page")
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "waiting" and rec.pr is None and rec.finished_at is None
        step = next(s for s in rec.steps if s.node_type == "studio")
        assert step.status == "waiting" and step.review.kind == "studio" and rec.waiting_step == step.id
        assert h.rt.index.active() == [] and h.rt.status().running == 0  # the slot is free
        assert h.paths.design_dir(str(n), rec.seq).joinpath(CHANGES_JSON).is_file()
        for sub in ("options", "reviews", "jobs"):
            assert h.paths.design_dir(str(n), rec.seq).joinpath(sub).is_dir()
        assert not any("mifal:review" in c for c in h.gh.comment_bodies(n))  # nobody can "reply" to continue a design
        assert "mifal:needs-input" in h.labels(n)
        board = build_board(h.project, h.engine, h.rt, "design")
        column = next(c for c in board.columns if c.kind == "review")
        card = next(c for c in board.cards if c.number == n)
        assert card.column == column.id
        await h.rt.stop()

    run(main())


def test_close_design_ends_the_run_creating_nothing(tmp_path):
    async def main():
        h = Harness(tmp_path, workflow=None)
        setup_design(h)
        await h.rt.start()
        n = h.issue("Design the settings page")
        await h.run_to_idle()
        summary = await h.rt.close_review(n, CloseReviewRequest(note="Not needed"))
        assert summary.status == "succeeded"
        rec = h.record(n)
        assert rec.pr is None and rec.waiting_step is None and rec.finished_at
        step = next(s for s in rec.steps if s.node_type == "studio")
        assert step.review.closed and step.status == "succeeded"
        assert h.gh.get_issue(n).state == "closed" and h.gh.list_prs() == []
        assert h.record(n).duration_ms is not None
        await h.rt.stop()

    run(main())


def test_studio_jobs_run_at_once_are_recorded_and_stop_at_the_budget(tmp_path):
    async def main():
        h = Harness(tmp_path, workflow=None, defaults={"cost_usd": 4.0})
        setup_design(h)
        await h.rt.start()
        n = h.issue("Design the settings page")
        await h.run_to_idle()
        studio = studio_of(h)
        assert studio.state(n).budget_usd == 10.0 and not studio.state(n).paused

        req = StartStudioJobRequest(kind="sketch", prompt="Sketch the header", max_turns=5, timeout_s=60, max_budget_usd=5)
        seen: list = []
        real = h.agents.run

        async def spy(request, on_trace):
            seen.append(request)
            return await real(request, on_trace)

        h.agents.run = spy  # type: ignore[method-assign]
        job = await studio.start_job(n, req)
        # outside the queue: the run stays parked and no run is queued or running
        assert h.record(n).status == "waiting" and h.rt.index.active() == []
        assert (seen[0].max_turns, seen[0].timeout_s, seen[0].max_budget_usd) == (5, 60, 5)
        assert job.status == "succeeded" and job.cost_usd == 4.0 and job.model and job.id == "j1"
        design = h.paths.design_dir(str(n), 1)
        assert (design / "jobs" / "j1" / "prompt.md").read_text().endswith("Sketch the header")
        assert (design / "jobs" / "j1" / "output.md").is_file() and (design / "jobs" / "j1" / "trace.jsonl").is_file()
        rec = h.record(n)
        assert rec.studio_jobs[0].output_file == "jobs/j1/output.md" and rec.cost_usd >= 4.0
        assert spent_usd(rec) == 4.0 and studio.state(n).spent_usd == 4.0

        await studio.start_job(n, req)  # $8 of $10
        # only $2 are left: the job's cap shrinks to it, so the budget cannot be passed
        await studio.start_job(n, req)
        assert seen[-1].max_budget_usd == 2.0
        state = studio.state(n)
        assert state.paused and state.remaining_usd == 0
        with pytest.raises(StudioBudgetExceeded) as err:
            await studio.start_job(n, req)
        assert err.value.reason == "budget_exhausted" and "raise" in str(err.value)
        assert len(h.record(n).studio_jobs) == 3

        with pytest.raises(StudioError):
            studio.raise_budget(n, 5)  # it only goes up
        state = studio.raise_budget(n, 20)
        assert state.budget_usd == 20 and not state.paused
        assert (await studio.start_job(n, req)).status == "succeeded"
        await h.rt.stop()

    run(main())


def test_parallel_jobs_hold_the_budget_back_together(tmp_path):
    async def main():
        h = Harness(tmp_path, workflow=None, defaults={"cost_usd": 1.0})
        setup_design(h)
        await h.rt.start()
        n = h.issue("Design the settings page")
        await h.run_to_idle()
        studio = studio_of(h)
        studio.raise_budget(n, 12)
        req = StartStudioJobRequest(prompt="x", max_budget_usd=5)
        jobs = await asyncio.gather(*(studio.start_job(n, req) for _ in range(3)), return_exceptions=True)
        ok = [j for j in jobs if not isinstance(j, Exception)]
        refused = [j for j in jobs if isinstance(j, StudioBudgetExceeded)]
        assert len(ok) + len(refused) == 3 and len(ok) >= 2  # $12 holds two caps of $5 and part of a third
        assert all(j.cap_usd <= 5 for j in ok)
        assert spent_usd(h.record(n)) <= 12
        await h.rt.stop()

    run(main())


def test_a_failed_job_is_recorded_and_frees_its_hold(tmp_path):
    async def main():
        h = Harness(tmp_path, workflow=None, responses=[{"match": {"role": "researcher"}, "error": "boom", "cost_usd": 0.5}])
        setup_design(h)
        await h.rt.start()
        n = h.issue("Design the settings page")
        await h.run_to_idle()
        studio = studio_of(h)
        job = await studio.start_job(n, StartStudioJobRequest(prompt="x", max_budget_usd=5))
        assert job.status == "failed" and job.error and "boom" in job.error
        assert spent_usd(h.record(n)) == job.cost_usd < 5  # the hold is replaced by the real cost
        await h.rt.stop()

    run(main())


def test_jobs_need_a_parked_design_run(tmp_path):
    async def main():
        h = Harness(tmp_path, workflow=None)
        setup_design(h)
        await h.rt.start()
        other = h.issue("Not a design")
        n = h.issue("Design the settings page")
        await h.run_to_idle()
        studio = studio_of(h)
        await h.rt.close_review(n, CloseReviewRequest())
        with pytest.raises(StudioClosed):
            await studio.start_job(n, StartStudioJobRequest(prompt="x"))
        with pytest.raises(NotAStudioRun):
            studio.state(999)
        assert other != n
        await h.rt.stop()

    run(main())


def test_demo_file_only_resolves_plain_files_inside_the_version(tmp_path):
    design = tmp_path / "design"
    v1 = design / "options" / "a" / "v1"
    (v1 / "sub").mkdir(parents=True)
    (v1 / "sub" / "x.html").write_text("x")
    (design / "secret.html").write_text("s")
    assert demo_file(design, "a", "v1", "sub/x.html") == v1 / "sub" / "x.html"
    for rel in ("", "/sub/x.html", "../../secret.html", "sub/../sub/x.html", "sub//x.html", "sub", "nope.html", "a\\b"):
        assert demo_file(design, "a", "v1", rel) is None, rel
    for option, version in (("..", "v1"), ("a", ".."), ("a", "v01"), ("A", "v1"), ("a/b", "v1"), ("a", "1")):
        assert demo_file(design, option, version, "sub/x.html") is None, (option, version)


def test_fake_agent_runner_is_used_by_the_harness(tmp_path):
    h = Harness(tmp_path)
    assert isinstance(h.agents, FakeAgentRunner)
