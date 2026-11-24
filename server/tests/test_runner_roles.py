from __future__ import annotations

from pathlib import Path

import jsonschema
import pytest

from mifal.agents import AgentMeta, list_agents, load_agent_meta, strip_frontmatter
from mifal.config import Project
from mifal.runtime import roles
from mifal.schemas import (
    AgentNode,
    ExplorerOutput,
    Finding,
    RuntimeLimits,
    VerdictOutput,
    WorkflowGraph,
)


def node(i: str = "a1") -> AgentNode:
    return AgentNode.model_validate({"id": i, "type": "agent", "name": "N", "position": {"x": 0, "y": 0}})


def meta(**kw) -> AgentMeta:
    base = dict(file="a.md", name="A", role=None, tools=None, max_turns=None, timeout_s=None, model=None, body="")
    base.update(kw)
    return AgentMeta(**base)


def graph_with(edge_target_type: str) -> WorkflowGraph:
    return WorkflowGraph.model_validate({
        "name": "f",
        "nodes": [
            {"id": "a1", "type": "agent", "name": "N", "position": {"x": 0, "y": 0}},
            {"id": "t", "type": edge_target_type, "name": "T", "position": {"x": 0, "y": 0}},
        ],
        "edges": [{"id": "e", "source": "a1", "target": "t", "outcome": "done"}],
    })


def test_resolve_role() -> None:
    assert roles.resolve_role(node(), None, None) == "coder"
    assert roles.resolve_role(node(), graph_with("check"), None) == "coder"
    assert roles.resolve_role(node(), graph_with("join"), None) == "reviewer"
    assert roles.resolve_role(node(), graph_with("join"), meta(role="planner")) == "planner"
    assert roles.resolve_role(node(), graph_with("join"), meta()) == "reviewer"


def test_tools_and_write_role() -> None:
    assert roles.tools_for("coder", None) == roles.WRITE_TOOLS
    assert roles.tools_for("reviewer", None) == roles.READ_ONLY_TOOLS
    assert roles.tools_for("planner", meta(tools=["Read"])) == ["Read", "Write", "Edit"]  # + plan.md tools
    assert roles.tools_for("coder", meta(tools=[])) == roles.WRITE_TOOLS
    assert roles.is_write_role("coder")
    assert not any(roles.is_write_role(r) for r in ("planner", "reviewer", "explorer"))  # type: ignore[arg-type]
    assert roles.tools_for("coder", None) is not roles.WRITE_TOOLS  # callers may mutate


def test_step_limits() -> None:
    lim = RuntimeLimits(agent_max_turns=40, agent_timeout_s=900)
    assert roles.step_limits(None, lim) == (40, 900)
    assert roles.step_limits(meta(max_turns=5), lim) == (5, 900)
    assert roles.step_limits(meta(timeout_s=60), lim) == (40, 60)


def test_schemas_are_flat_and_validate() -> None:
    for schema in (roles.VERDICT_SCHEMA, roles.EXPLORER_SCHEMA):
        assert "$defs" not in str(schema) and "$ref" not in str(schema)
        jsonschema.Draft202012Validator.check_schema(schema)
    v = VerdictOutput(verdict="request_changes", summary="s", findings=[
        Finding(severity="blocking", summary="x", file="a.py", line=3, fix="y")])
    jsonschema.validate(v.model_dump(mode="json"), roles.VERDICT_SCHEMA)
    jsonschema.validate({"verdict": "approve", "summary": "ok", "files_read": [], "claims_checked": []}, roles.VERDICT_SCHEMA)
    with pytest.raises(jsonschema.ValidationError):  # the agent must show its work
        jsonschema.validate({"verdict": "approve", "summary": "ok"}, roles.VERDICT_SCHEMA)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"verdict": "maybe", "summary": "ok"}, roles.VERDICT_SCHEMA)
    ex = ExplorerOutput.model_validate({
        "summary_md": "# r", "commands": {"test": {"command": "pytest", "confidence": "high"}},
        "role_notes": {"coder": "n"}})
    jsonschema.validate(ex.model_dump(mode="json"), roles.EXPLORER_SCHEMA)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"summary_md": "x", "commands": {"deploy": {"command": "x", "confidence": "high"}}},
                            roles.EXPLORER_SCHEMA)


def test_merge_findings_order_and_reviewer() -> None:
    def f(sev: str, s: str) -> Finding:
        return Finding(severity=sev, summary=s)  # type: ignore[arg-type]

    a = VerdictOutput(verdict="request_changes", summary="", findings=[f("nice_to_have", "a1"), f("blocking", "a2")])
    b = VerdictOutput(verdict="request_changes", summary="", findings=[f("should_fix", "b1"), f("blocking", "b2")])
    merged = roles.merge_findings([("Code", a), ("Security", b)])
    assert [x.summary for x in merged] == ["a2", "b2", "b1", "a1"]
    assert [x.reviewer for x in merged] == ["Code", "Security", "Security", "Code"]
    assert a.findings[0].reviewer is None  # inputs untouched


def test_render_verdict_md() -> None:
    v = VerdictOutput(verdict="request_changes", summary="Needs work.", findings=[
        Finding(severity="should_fix", summary="Rename", file="a.py"),
        Finding(severity="blocking", summary="Crash", file="b.py", line=9, fix="Check None"),
    ])
    md = roles.render_verdict_md(v, "Code review")
    assert md.startswith("## Code review: Changes requested\n\nNeeds work.")
    assert md.index("### Blocking (1)") < md.index("### Should fix (1)")
    assert "- `b.py:9` Crash\n  - Fix: Check None" in md and "- `a.py` Rename" in md
    assert "Nice to have" not in md
    assert roles.render_verdict_md(VerdictOutput(verdict="approve", summary="Fine")) == "## Approved\n\nFine\n"


def test_first_line_summary() -> None:
    # body text wins over headings: "## Goal\n\nAdd X" summarises as "Add X", not "Goal"
    assert roles.first_line_summary("\n\n## Title here\nmore") == "more"
    assert roles.first_line_summary("## Goal\n\nAdd pagination.\n\n## Steps") == "Add pagination."
    assert roles.first_line_summary("# Only a heading") == "Only a heading"
    assert roles.first_line_summary("```\ncode\n```\n\nText after code") == "Text after code"
    assert roles.first_line_summary("---\n\n| a | b |") == "| a | b |"
    assert roles.first_line_summary("- **bold** item") == "**bold** item"
    assert roles.first_line_summary("") == ""
    out = roles.first_line_summary("x" * 300, 50)
    assert len(out) == 50 and out.endswith("…")


# ---- agents.py additions ----


def test_load_agent_meta_and_summary_role(project: Project) -> None:
    (project.agents_dir / "agent-x.md").write_text(
        "---\nname: X Agent\ndescription: d\nrole: planner\ntools: [Read, Grep]\nmax_turns: 7\n"
        "timeout_s: 90\nmodel: m1\n---\n\nBody text.\n")
    (project.agents_dir / "agent-bad.md").write_text(
        "---\nrole: wizard\ntools: 5\nmax_turns: -1\ntimeout_s: abc\n---\nB")
    m = load_agent_meta(project, "agent-x.md")
    assert m == AgentMeta(file="agent-x.md", name="X Agent", role="planner", tools=["Read", "Grep"],
                          max_turns=7, timeout_s=90, model="m1", body="Body text.")
    bad = load_agent_meta(project, "agent-bad.md")
    assert bad is not None and (bad.role, bad.tools, bad.max_turns, bad.timeout_s) == (None, None, None, None)
    assert load_agent_meta(project, "agent-missing.md") is None
    roles_by_file = {a.file: a.role for a in list_agents(project)}
    assert roles_by_file["agent-x.md"] == "planner"


def test_strip_frontmatter() -> None:
    assert strip_frontmatter("---\na: 1\n---\nbody") == "body"
    assert strip_frontmatter("no front") == "no front"


def test_load_agent_meta_rejects_traversal(project: Project, tmp_path: Path) -> None:
    from mifal.agents import InvalidAgentFile
    with pytest.raises(InvalidAgentFile):
        load_agent_meta(project, "../x.md")
