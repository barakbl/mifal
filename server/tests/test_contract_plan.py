"""Issue #624: contract fragments in the plan: schema, normalisation, the briefs, the template and its migration, seeds."""

from __future__ import annotations

import hashlib

from engine_stubs import Harness

from mifal.initialize import OLD_AGENT_SEED_HASHES, _seed_files, refresh_seed_agents
from mifal.profile import migrate_contract_node
from mifal.runtime.agent_fake import fake_contracts
from mifal.runtime.roles import MAX_CONTRACTS, normalize_contracts, normalize_planner, planner_schema
from mifal.schemas import CheckNode, ContractFragment, PlannerOutput, Risk
from mifal.templates import add_ci_node, add_contract_node, load_template
from mifal.workflows import WorkflowStore


def frag(**kw) -> ContractFragment:
    base = fake_contracts("[fake:contract]")[0]
    return ContractFragment.model_validate({**base, **kw})


def test_the_schema_accepts_fragments_and_old_planner_json_without_them():
    base = {"risk": {"level": "low", "note": ""}}
    assert PlannerOutput.model_validate(base).contracts == []
    got = PlannerOutput.model_validate({**base, "contracts": [frag().model_dump()]})
    assert got.contracts[0].format == "openapi" and got.contracts[0].breaking == []
    assert planner_schema(["code"], 3)["properties"]["contracts"]["maxItems"] == MAX_CONTRACTS


def test_normalize_keeps_a_valid_fragment_per_format_and_slugifies():
    openapi, asyncapi = (ContractFragment.model_validate(f) for f in fake_contracts("[fake:contract] [fake:contract-sse]"))
    got = normalize_contracts([openapi.model_copy(update={"slug": " Fake  Items!! "}), openapi, asyncapi])
    assert [(c.format, c.slug) for c in got] == [("openapi", "fake-items"), ("asyncapi", "fake-stream")]  # one per format
    assert got[0].content.endswith("\n")
    assert normalize_contracts([openapi.model_copy(update={"slug": "!!!"})])[0].slug == "api"
    assert normalize_contracts(None) == [] and normalize_contracts("x") == []


def test_normalize_drops_stubs_broken_yaml_and_the_wrong_version_or_format():
    ok = frag()
    assert normalize_contracts([ok.model_copy(update={"content": "placeholder"})]) == []
    assert normalize_contracts([ok.model_copy(update={"content": "openapi: [unclosed"})]) == []
    assert normalize_contracts([ok.model_copy(update={"content": "- a\n- list of things\n- not a mapping"})]) == []
    assert normalize_contracts([ok.model_copy(update={"content": ok.content.replace("3.1.0", "3.0.3")})]) == []  # OpenAPI 3.1 only
    assert normalize_contracts([ok.model_copy(update={"format": "asyncapi"})]) == []  # an OpenAPI document called AsyncAPI
    assert len(normalize_contracts([ok.model_copy(update={"breaking": ["  removes   a ", "TBD"]})])) == 1
    assert normalize_contracts([ok.model_copy(update={"breaking": ["  removes   a ", "TBD"]})])[0].breaking == ["removes a"]


def test_normalize_planner_normalises_contracts():
    out = PlannerOutput(risk=Risk(level="low", note=""), contracts=[frag(), frag(content="placeholder", format="asyncapi")])
    fixed, _ = normalize_planner(out, ["code"], 3)
    assert [c.format for c in fixed.contracts] == ["openapi"]


def test_the_dev_template_runs_contract_tests_between_run_tests_and_the_reviewers():
    g = load_template("dev", {})
    node = next(n for n in g.nodes if n.id == "n_contract")
    assert isinstance(node, CheckNode) and node.check_kind == "contract" and node.name == "Contract tests"
    edges = {(e.source, e.target, e.outcome) for e in g.edges}
    assert ("n_tests", "n_contract", "pass") in edges and ("n_contract", "n_code", "fail") in edges
    assert {t for s, t, o in edges if s == "n_contract" and o == "pass"} == {"n_net"}  # #693: the net check sits in between
    assert {t for s, t, o in edges if s == "n_net" and o == "pass"} == {
        "n_rev_code", "n_rev_ui", "n_rev_ux", "n_rev_sec", "n_rev_docs", "n_rev_mig", "n_rev_spec"}
    assert not any(s == "n_tests" and t.startswith("n_rev") for s, t, _ in edges)
    assert add_contract_node(g) is None  # idempotent


def test_add_contract_node_moves_an_old_graph_and_leaves_a_hand_made_one():
    old = load_template("dev", {})
    from contract_helpers import without_contract

    old = without_contract(old)
    new = add_contract_node(old)
    assert new is not None
    by = {n.id: n for n in new.nodes}
    assert by["n_contract"].position.x == by["n_tests"].position.x + 448
    assert by["n_rev_code"].position.x == by["n_tests"].position.x + 896 and by["n_join"].position.x == by["n_rev_code"].position.x + 448
    assert {(e.source, e.target) for e in new.edges if e.id.startswith("e_tests_rev_")} == {("n_contract", t) for t in (
        "n_rev_code", "n_rev_ui", "n_rev_ux", "n_rev_sec", "n_rev_docs", "n_rev_mig", "n_rev_spec")}
    assert old.model_dump() == without_contract(load_template("dev", {})).model_dump()  # the input is not changed
    hand_made = load_template("input", {})
    assert add_contract_node(hand_made) is None


def test_the_ci_node_sits_in_the_reviewers_column_after_the_contract_step():
    g = load_template("dev", {})
    with_ci = add_ci_node(g)
    assert with_ci is not None
    by = {n.id: n for n in with_ci.nodes}
    assert by["n_ci"].position.x == by["n_rev_code"].position.x and by["n_ci"].position.y > by["n_rev_spec"].position.y
    assert ("n_tests", "n_ci", "pass") in {(e.source, e.target, e.outcome) for e in with_ci.edges}
    # CI first, then the contract step: the same layout
    from contract_helpers import without_contract

    both = add_contract_node(add_ci_node(without_contract(load_template("dev", {}))))
    assert both is not None
    b = {n.id: n for n in both.nodes}
    assert b["n_ci"].position.x == b["n_rev_code"].position.x == b["n_contract"].position.x + 448


def test_the_migration_adds_the_step_once_as_a_new_active_version(tmp_path):
    from contract_helpers import without_contract

    h = Harness(tmp_path)
    store = WorkflowStore(h.project)
    assert migrate_contract_node(h.project, store) == []  # the seeded default has the step already
    store.publish("default", without_contract(store.latest("default").graph), "old shape")
    store.set_active("default", 2)
    notes = migrate_contract_node(h.project, store)
    assert len(notes) == 1 and "(active)" in notes[0]
    assert store.meta("default").active_version == 3
    assert any(isinstance(n, CheckNode) and n.check_kind == "contract" for n in store.active("default").graph.nodes)
    assert not any(isinstance(n, CheckNode) and n.check_kind == "contract" for n in store.version("default", 2).graph.nodes)
    store.publish("default", without_contract(store.latest("default").graph), "removed by a person")
    assert migrate_contract_node(h.project, store) == []  # once: a person who removes the step keeps it removed


def test_old_unedited_seeds_are_refreshed_and_the_shipped_ones_are_not_in_their_lists(project):
    current = dict(_seed_files("agents"))
    for name in ("agent-planner.md", "agent-coder.md", "agent-reviewer.md", "agent-spec.md"):
        assert hashlib.sha256(current[name].encode()).hexdigest() not in OLD_AGENT_SEED_HASHES[name]
        assert "API contract" in current[name] or name == "agent-planner.md"
    assert "## API contract" in current["agent-planner.md"] and "`contracts`" in current["agent-planner.md"]
    (project.agents_dir / "agent-coder.md").write_text("my coder\n")
    assert refresh_seed_agents(project) == []  # an edited file is never touched
