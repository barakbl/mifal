"""#940: a design ticket on a workflow with no Spec review is warned; the step can be added; missing seed agents are written."""

from __future__ import annotations

import asyncio

from engine_stubs import Harness

from mifal.initialize import write_missing_seed_agents
from mifal.profile import add_spec_review, workflows_without_spec_review
from mifal.runtime.spec_review import SPEC_WARNING, has_spec_review
from mifal.runtime.status_comment import render
from mifal.schemas import WorkflowGraph
from mifal.templates import add_spec_node
from mifal.workflows import WorkflowStore

DESIGN_BODY = "Build the screen.\n\n<!-- mifal:design 12-saved-filters -->\n"


def without_spec(graph: WorkflowGraph) -> WorkflowGraph:
    out = graph.model_copy(deep=True)
    out.nodes = [n for n in out.nodes if n.id != "n_rev_spec"]
    out.edges = [e for e in out.edges if "n_rev_spec" not in (e.source, e.target)]
    return out


def old_workflow(h: Harness) -> None:
    """The `default` workflow as it was before #606: a new active version without the Spec review."""
    store = WorkflowStore(h.project)
    v = store.publish("default", without_spec(store.latest("default").graph))
    store.set_active("default", v.version)


def test_add_spec_node_wires_it_between_run_tests_and_the_join(tmp_path):
    h = Harness(tmp_path)
    store = WorkflowStore(h.project)
    base = without_spec(store.latest("default").graph)
    assert not has_spec_review(base)
    out = add_spec_node(base)
    assert out is not None and has_spec_review(out)
    WorkflowGraph.model_validate(out.model_dump(mode="json"))
    pairs = {(e.source, e.target, e.outcome) for e in out.edges}
    assert ("n_tests", "n_rev_spec", "pass") in pairs and ("n_rev_spec", "n_join", "done") in pairs
    assert add_spec_node(out) is None  # already there
    assert add_spec_node(store.latest("default").graph) is None  # the template has it
    hand_made = base.model_copy(deep=True)
    hand_made.nodes = [n for n in hand_made.nodes if n.id != "n_tests"]
    assert add_spec_node(hand_made) is None


def test_a_design_ticket_on_a_workflow_without_a_spec_review_gets_the_warning(tmp_path):
    async def main():
        h = Harness(tmp_path)
        old_workflow(h)
        n = h.gh.add_issue("Design ticket", body=DESIGN_BODY, labels=("mifal:ready",)).number
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.warnings == [SPEC_WARNING]
        assert [e["message"] for e in h.events(n) if e["type"] == "warning"] == [SPEC_WARNING]
        assert f"⚠️ {SPEC_WARNING}" in render(rec)
        await h.rt.stop()

    asyncio.run(main())


def test_no_warning_with_a_spec_review_or_without_the_design_marker(tmp_path):
    async def main():
        h = Harness(tmp_path)
        with_spec = h.gh.add_issue("Design ticket", body=DESIGN_BODY, labels=("mifal:ready",)).number
        await h.rt.start()
        await h.run_to_idle()
        assert h.record(with_spec).warnings == []
        assert not [e for e in h.events(with_spec) if e["type"] == "warning"]
        old_workflow(h)
        plain = h.issue("Plain ticket")
        await h.run_to_idle()
        assert h.record(plain).warnings == []
        await h.rt.stop()

    asyncio.run(main())


def test_add_spec_review_makes_an_active_version_and_is_idempotent(tmp_path):
    h = Harness(tmp_path)
    old_workflow(h)
    store = WorkflowStore(h.project)
    assert workflows_without_spec_review(store, ["default"]) == ["default"]
    version, changed = add_spec_review(h.project, store, "default")
    assert changed and store.meta("default").active_version == version
    assert has_spec_review(store.active("default").graph)
    assert workflows_without_spec_review(store, ["default"]) == []
    assert add_spec_review(h.project, store, "default") == (version, False)


def test_missing_seed_agents_are_written_and_existing_files_never_change(tmp_path):
    h = Harness(tmp_path)
    agents = h.project.agents_dir
    (agents / "agent-spec.md").unlink()
    edited = agents / "agent-docs.md"
    edited.write_text("my own docs reviewer\n")
    assert write_missing_seed_agents(h.project) == ["agent-spec.md"]
    assert (agents / "agent-spec.md").is_file()
    assert edited.read_text() == "my own docs reviewer\n"
    assert write_missing_seed_agents(h.project) == []


def test_the_endpoint_adds_the_step_to_a_new_active_version_and_is_idempotent(client):
    from api_helpers import R, ctx_of

    store = ctx_of(client).workflows
    v = store.publish("default", without_spec(store.latest("default").graph))
    store.set_active("default", v.version)
    r = client.post(f"{R}/design/workflows/default/spec-review")
    assert r.status_code == 200, r.text
    assert r.json() == {"version": v.version + 1, "changed": True}
    assert store.meta("default").active_version == v.version + 1
    assert has_spec_review(store.active("default").graph)
    assert client.post(f"{R}/design/workflows/default/spec-review").json() == {"version": v.version + 1, "changed": False}
    assert client.post(f"{R}/design/workflows/nope/spec-review").status_code == 404


def test_the_endpoint_refuses_a_hand_made_graph(client):
    from api_helpers import R, ctx_of

    store = ctx_of(client).workflows
    graph = without_spec(store.latest("default").graph)
    graph.nodes = [n for n in graph.nodes if n.id != "n_join"]
    graph.edges = [e for e in graph.edges if "n_join" not in (e.source, e.target)]
    v = store.publish("default", graph)
    store.set_active("default", v.version)
    r = client.post(f"{R}/design/workflows/default/spec-review")
    assert r.status_code == 409 and r.json()["reason"] == "workflow_not_standard"


def test_the_hub_writes_missing_seed_agents_when_it_activates_a_repo(project, web_dist):
    from api_helpers import app_client

    (project.agents_dir / "agent-spec.md").unlink()
    (project.agents_dir / "agent-docs.md").write_text("my own docs reviewer\n")
    with app_client(project, web_dist, start_runtime=True):
        assert (project.agents_dir / "agent-spec.md").is_file()
        assert (project.agents_dir / "agent-docs.md").read_text() == "my own docs reviewer\n"
