"""Rule parity with web/src/features/editor/model/validation.test.ts + runtime rules."""

from __future__ import annotations

from mifal.graph import flow_order, parallel_groups, validate_graph
from mifal.schemas import CheckSummary, WorkflowGraph

CHECKS = [
    CheckSummary(id=1, path="a.sh", name="a", missing=False, created_at=""),
    CheckSummary(id=2, path="b.sh", name="b", missing=True, created_at=""),
]
AGENTS = {"agent-planner.md", "agent-coder.md"}


def node(id: str, type: str, name: str, y: float = 0, **kw):
    return {"id": id, "type": type, "name": name, "position": {"x": 0, "y": y}, **kw}


def edge(id: str, s: str, t: str, outcome: str = "done", max_retries=None):
    return {"id": id, "source": s, "target": t, "outcome": outcome, "label": None, "max_retries": max_retries}


def sample() -> dict:
    return {
        "name": "s",
        "nodes": [
            node("n_start", "start", "Start", trigger_label="mifal:ready"),
            node("n_plan", "agent", "Planner", agent="agent-planner.md"),
            node("n_code", "agent", "Coder", agent="agent-coder.md"),
            node("n_tests", "check", "Run tests", check_id=1),
            node("n_end", "end", "Done"),
        ],
        "edges": [
            edge("e_1", "n_start", "n_plan"),
            edge("e_2", "n_plan", "n_code"),
            edge("e_3", "n_code", "n_tests"),
            edge("e_5", "n_tests", "n_end", "pass"),
            edge("e_4", "n_tests", "n_code", "fail", 3),
        ],
    }


def validate(data: dict, checks=CHECKS, agents=AGENTS):
    return validate_graph(WorkflowGraph.model_validate(data), checks, agents)


def codes(data: dict, **kw) -> list[str]:
    return [i.code for i in validate(data, **kw)]


def test_valid_graph_has_no_issues():
    assert validate(sample()) == []


def test_requires_exactly_one_start():
    none = sample()
    none["nodes"] = [n for n in none["nodes"] if n["type"] != "start"]
    none["edges"] = [e for e in none["edges"] if e["source"] != "n_start"]
    assert "no-start" in codes(none)
    two = sample()
    two["nodes"].append(node("n_s2", "start", "Start 2", y=99, trigger_label="x"))
    issues = [i for i in validate(two) if i.code == "multiple-start"]
    assert sorted(i.node_id for i in issues) == ["n_s2", "n_start"]
    assert issues[0].severity == "error"


def test_warns_on_unreachable_and_missing_end():
    f = sample()
    f["nodes"].append(node("n_x", "end", "Orphan", y=200))
    unreachable = next(i for i in validate(f) if i.code == "unreachable")
    assert (unreachable.severity, unreachable.node_id) == ("warning", "n_x")
    no_end = sample()
    no_end["nodes"] = [n for n in no_end["nodes"] if n["type"] != "end"]
    no_end["edges"] = [e for e in no_end["edges"] if e["target"] != "n_end"]
    assert next(i for i in validate(no_end) if i.code == "no-end").severity == "warning"


def test_reachability_follows_cycles():
    assert "unreachable" not in codes(sample())


def test_empty_and_duplicate_names_case_insensitive():
    f = sample()
    f["nodes"][1]["name"] = "  "
    f["nodes"][2]["name"] = "start"
    c = codes(f)
    assert "empty-name" in c
    assert c.count("duplicate-name") == 2


def test_requires_agent_and_check_fields():
    f = sample()
    f["nodes"][1]["agent"] = None
    f["nodes"][3]["check_id"] = None
    c = codes(f)
    assert "agent-missing" in c and "check-missing" in c


def test_unknown_and_missing_file_checks():
    f = sample()
    f["nodes"][3]["check_id"] = 2
    assert "check-file-missing" in codes(f)
    f["nodes"][3]["check_id"] = 99
    assert "check-unknown" in codes(f)
    assert "check-unknown" not in codes(f, checks=None)


def test_unknown_agent_file_is_an_error_only_when_agents_given():
    f = sample()
    f["nodes"][1]["agent"] = "agent-nope.md"
    issue = next(i for i in validate(f) if i.code == "agent-unknown")
    assert issue.severity == "error" and issue.node_id == "n_plan"
    assert "agent-unknown" not in codes(f, agents=None)


def test_feedback_target_must_be_agent_or_check():
    f = sample()
    f["nodes"][0]["feedback_target"] = "n_code"
    assert "feedback-target" not in codes(f)
    for bad in ("n_end", "n_start", "n_nope"):
        f["nodes"][0]["feedback_target"] = bad
        assert "feedback-target" in codes(f), bad


def test_requires_pass_fail_on_checks_and_done_on_agents_and_start():
    f = sample()
    f["edges"] = [e for e in f["edges"] if e["id"] not in ("e_5", "e_1")]
    missing = [i for i in validate(f) if i.code == "missing-edge"]
    assert sorted(i.node_id for i in missing) == ["n_start", "n_tests"]
    assert '"pass"' in next(i for i in missing if i.node_id == "n_tests").message


def test_edge_outcomes_duplicates_and_parallel_fanout():
    f = sample()
    f["edges"] += [
        edge("e_bad", "n_plan", "n_end", "pass"),
        edge("e_fan", "n_plan", "n_end", "done"),
        edge("e_dup", "n_plan", "n_end", "done"),
    ]
    issues = validate(f)
    assert next(i for i in issues if i.code == "bad-outcome").edge_id == "e_bad"
    assert [i.edge_id for i in issues if i.code == "duplicate-edge"] == ["e_dup"]


def test_join_inputs_and_edges():
    f = sample()
    f["nodes"].append(node("n_join", "join", "All reviews"))
    f["edges"].append(edge("e_j1", "n_plan", "n_join"))
    mine = [i for i in validate(f) if i.node_id == "n_join"]
    assert sorted(i.code for i in mine) == ["join-inputs", "missing-edge", "missing-edge"]
    f["edges"] += [edge("e_j2", "n_code", "n_join"), edge("e_j3", "n_join", "n_end", "pass"), edge("e_j4", "n_join", "n_code", "fail", 3)]
    assert [i for i in validate(f) if i.node_id == "n_join"] == []


def test_end_output_and_dangling_edges():
    f = sample()
    f["edges"] += [edge("e_end", "n_end", "n_code"), edge("e_gone", "n_code", "n_nope")]
    c = codes(f)
    assert "end-output" in c and "dangling-edge" in c


def test_empty_graph_reports_only_no_start():
    issues = validate_graph(WorkflowGraph())
    assert [(i.code, i.severity) for i in issues] == [("no-start", "error")]


# -- flow order + parallel groups -----------------------------------------------------------------


def test_flow_order_ignores_back_edges_and_orders_by_y():
    f = WorkflowGraph.model_validate(sample())
    assert flow_order(f) == ["n_start", "n_plan", "n_code", "n_tests", "n_end"]
    ys = sample()
    ys["nodes"].append(node("n_b", "agent", "B", y=-50, agent="agent-coder.md"))
    ys["nodes"].append(node("n_a", "agent", "A", y=50, agent="agent-coder.md"))
    ys["edges"] += [edge("x1", "n_start", "n_a"), edge("x2", "n_start", "n_b")]
    order = flow_order(WorkflowGraph.model_validate(ys))
    assert order[:4] == ["n_start", "n_plan", "n_b", "n_a"] or order.index("n_b") < order.index("n_a")


def test_flow_order_uses_longest_path_and_skips_unreachable():
    d = sample()
    d["edges"].append(edge("shortcut", "n_start", "n_end"))
    d["nodes"].append(node("n_orphan", "agent", "Orphan", agent="agent-coder.md"))
    order = flow_order(WorkflowGraph.model_validate(d))
    assert order[-1] == "n_end" and "n_orphan" not in order


def test_flow_order_without_start_is_empty():
    assert flow_order(WorkflowGraph()) == []


def reviewers_graph(lead_checks: bool = False) -> WorkflowGraph:
    d = sample()
    d["nodes"] += [
        node("r1", "agent", "R1", y=10, agent="agent-coder.md"),
        node("r2", "agent", "R2", y=-10, agent="agent-coder.md"),
        node("n_join", "join", "All reviews"),
    ]
    d["edges"] = [e for e in d["edges"] if e["id"] != "e_5"] + [
        edge("p1", "n_tests", "r1", "pass"), edge("p2", "n_tests", "r2", "pass"),
        edge("j1", "r1", "n_join"), edge("j2", "r2", "n_join"),
        edge("j3", "n_join", "n_end", "pass"), edge("j4", "n_join", "n_code", "fail", 3),
    ]
    return WorkflowGraph.model_validate(d)


def test_parallel_groups_merge_fanout_to_same_join():
    assert parallel_groups(reviewers_graph()) == [("n_join", ["r2", "r1"])]


def test_parallel_groups_ignore_fanout_with_different_joins_or_checks():
    f = reviewers_graph()
    f.edges = [e for e in f.edges if e.id != "j2"]  # r2 no longer reaches the join
    assert parallel_groups(f) == []
    assert parallel_groups(WorkflowGraph.model_validate(sample())) == []


# ---- Prod verify: the "After merge" section ----------------------------------------------------------------------


def with_prod(data: dict, **kw) -> dict:
    data["nodes"].append(node("n_pv", "prod_verify", "Prod verify", y=500, **kw))
    return data


def test_prod_verify_sits_outside_the_flow_without_connections():
    data = with_prod(sample(), suites=["api"], wait_s=30)
    assert validate(data) == []  # not "unreachable", not an orphan
    g = WorkflowGraph.model_validate(data)
    assert "n_pv" not in flow_order(g)
    assert parallel_groups(g) == []


def test_only_one_prod_verify_node():
    data = with_prod(sample())
    data["nodes"].append(node("n_pv2", "prod_verify", "Prod verify 2", y=600))
    issues = [i for i in validate(data) if i.code == "multiple-prod-verify"]
    assert sorted(i.node_id for i in issues) == ["n_pv", "n_pv2"] and issues[0].severity == "error"


def test_prod_verify_takes_no_connections():
    into = with_prod(sample())
    into["edges"].append(edge("e_in", "n_code", "n_pv"))
    out = with_prod(sample())
    out["edges"].append(edge("e_out", "n_pv", "n_end"))
    for data in (into, out):
        issue = next(i for i in validate(data) if i.code == "prod-verify-edge")
        assert issue.severity == "error" and issue.node_id == "n_pv"


def test_prod_verify_settings_are_checked():
    import pytest
    from pydantic import ValidationError

    for bad in ({"wait_s": -1}, {"wait_s": 3601}, {"suites": ["everything"]}):
        with pytest.raises(ValidationError):
            WorkflowGraph.model_validate(with_prod(sample(), **bad))
    node_ = WorkflowGraph.model_validate(with_prod(sample())).nodes[-1]
    assert (node_.suites, node_.wait_s, node_.on_failure) == ([], 0, None)
