"""Deep-research workflow type: template, planner routing to three methods, no PR, research.md, run chat tickets."""

from __future__ import annotations

import asyncio
from typing import Any

from engine_stubs import Harness

from mifal import graph as graph_mod
from mifal import templates
from mifal.agents import load_agent_meta
from mifal.run_chat import _Action, valid_actions
from mifal.runtime.paths import RESEARCH_MD
from mifal.runtime.redact import Redactor
from mifal.schemas import BUILTIN_TYPES, WorkflowMeta

PAD = "\n\n" + "Detail of the brief. " * 20  # plans under 300 chars are stubs


def run(coro):
    return asyncio.run(coro)


def planner(next_: str, **extra: Any) -> dict[str, Any]:
    return {"match": {"role": "planner"}, "structured": {
        "plan_md": "## Brief" + PAD, "risk": {"level": "low", "note": ""}, "next": next_, **extra}}


def setup(h: Harness) -> None:
    graph = templates.load_template("research", {})
    assert graph is not None
    templates.ensure_template_files(h.project, graph)
    from mifal.workflows import WorkflowStore

    store = WorkflowStore(h.project)
    store.create(WorkflowMeta(
        id="research", name="Research", description="Deep research", type="research", created_at="2026-01-01T00:00:09+00:00",
    ), graph)
    store.set_active("research", 1)


def test_research_is_a_builtin_type_with_a_valid_template():
    assert "research" in [t.id for t in BUILTIN_TYPES]
    graph = templates.load_template("research", {})
    assert graph is not None
    errors = [i for i in graph_mod.validate_graph(graph) if i.severity == "error"]
    assert errors == []
    end = next(n for n in graph.nodes if n.type == "end")
    assert end.deliver is False


def test_einstein_is_a_fable_researcher(tmp_path):
    h = Harness(tmp_path)
    graph = templates.load_template("research", {})
    templates.ensure_template_files(h.project, graph)
    meta = load_agent_meta(h.project, "agent-einstein.md")
    assert meta is not None and meta.role == "researcher" and meta.model == "claude-fable-5-2"
    assert "WebSearch" in (meta.tools or [])
    assert "design system" in meta.body.lower()


def _run_method(tmp_path, next_: str, extra: dict[str, Any], expected_steps: list[str]):
    async def main():
        h = Harness(tmp_path, responses=[planner(next_, **extra)], workflow=None)
        setup(h)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        names = [s.node_name for s in rec.steps]
        for name in expected_steps:
            assert name in names, names
        assert rec.pr is None
        doc = h.paths.run_dir(str(n), rec.seq) / RESEARCH_MD
        assert doc.is_file() and doc.read_text().strip()
        await h.rt.stop()
    run(main())


def test_single_method(tmp_path):
    _run_method(tmp_path, "code", {}, ["Research planner", "Single researcher", "Done"])


def test_swarm_method(tmp_path):
    _run_method(
        tmp_path, "research", {"research_questions": ["What is X?", "What is Y?"]},
        ["Research planner", "Research swarm", "Research writer", "Done"],
    )


def test_einstein_method(tmp_path):
    _run_method(tmp_path, "deep", {}, ["Research planner", "Einstein", "Done"])


def test_deep_is_downgraded_when_no_deep_edge_exists():
    from mifal.runtime.roles import normalize_planner
    from mifal.schemas import PlannerOutput, Risk

    out = PlannerOutput(plan_md="x", risk=Risk(level="low"), next="deep")
    fixed, note = normalize_planner(out, ["code"], 10)
    assert fixed.next == "code" and note
    fixed, note = normalize_planner(out, ["code", "deep"], 10)
    assert fixed.next == "deep" and note is None


def test_deep_edge_only_from_a_planner():
    graph = templates.load_template("research", {})
    roles = {"agent-research-planner.md": "planner", "agent-einstein.md": "researcher",
             "agent-researcher-solo.md": "researcher", "agent-researcher-writer.md": "researcher"}
    assert [i for i in graph_mod.validate_graph(graph, agent_roles=roles) if i.severity == "error"] == []
    roles["agent-research-planner.md"] = "coder"
    codes = [i.code for i in graph_mod.validate_graph(graph, agent_roles=roles) if i.severity == "error"]
    assert "bad-outcome" in codes


def test_research_run_may_propose_several_tickets(tmp_path):
    from mifal.schemas import RunRecord

    h = Harness(tmp_path)
    rec = RunRecord.model_construct(kind="issue", status="succeeded", seq=1)
    actions = [_Action(type="open_ticket", title=f"Adopt tokens {i}", body="b") for i in range(3)]
    plain = valid_actions(actions, rec, [], Redactor())
    assert len(plain) == 1 and plain[0].title.startswith("Research: ")
    many = valid_actions(actions, rec, [], Redactor(), research_run=True)
    assert [a.title for a in many] == ["Adopt tokens 0", "Adopt tokens 1", "Adopt tokens 2"]
    assert h  # harness kept for isolation of MIFAL_HOME
