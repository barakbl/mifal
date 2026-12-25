"""Phase 5 runtime support: roles, brief, labels, status comment, fake agent, templates, graph rules, SDK options."""

from __future__ import annotations

import asyncio
from pathlib import Path

import jsonschema
import pytest
from claude_agent_sdk import ClaudeAgentOptions
from runner_helpers import Collector, agent_request

from mifal import agents as agents_mod
from mifal import graph as graph_mod
from mifal.config import Project
from mifal.schemas import PlannerQuestion
from mifal.runtime import labels, roles
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.agent_sdk import build_options
from mifal.runtime.brief import (
    BriefContext,
    ResearchBriefContext,
    build_brief,
    build_research_brief,
)
from mifal.runtime.ports import GhIssueDetail
from mifal.runtime.status_comment import (
    is_mifal_comment,
    render,
    render_review_comment,
    review_marker,
)
from mifal.schemas import (
    AgentNode,
    PlannerOutput,
    ResearchFinding,
    ResearchItem,
    ResearchSource,
    Risk,
    RunRecord,
    StepRecord,
    StepReview,
)
from mifal.templates import (
    UnknownTemplate,
    ensure_template_files,
    has_template,
    list_templates,
    load_template,
    template_count,
)


def run(runner, req):
    c = Collector()
    return asyncio.run(runner.run(req, c)), c


# ---- roles ----


def test_planner_schema_and_normalize() -> None:
    schema = roles.planner_schema(["research", "ask"], 4)
    assert schema["properties"]["next"]["enum"] == ["code", "research", "ask"]
    assert schema["properties"]["research_questions"]["maxItems"] == 4
    jsonschema.validate({"plan_md": "p", "risk": {"level": "low", "note": ""}, "next": "ask",
                         "questions": [{"id": "q1", "question": "q", "options": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}]}]},
                        schema)
    only_code = roles.planner_schema([], 4)
    assert only_code["properties"]["next"]["enum"] == ["code"]

    out = PlannerOutput(plan_md="p", risk=Risk(level="low"), next="research", research_questions=["a", "b", "c"])
    fixed, note = roles.normalize_planner(out, ["research"], 2)
    assert fixed.next == "research" and fixed.research_questions == ["a", "b"] and note is None
    fixed, note = roles.normalize_planner(out, [], 2)
    assert fixed.next == "code" and fixed.research_questions == [] and note
    empty = out.model_copy(update={"research_questions": []})
    assert roles.normalize_planner(empty, ["research"], 2)[0].next == "code"
    assert roles.fallback_planner("text") is None and roles.fallback_planner("placeholder") is None
    fb = roles.fallback_planner("text " * 80)
    assert fb.plan_md.startswith("text") and fb.risk.level == "medium" and fb.risk.note == "The planner did not return a risk rank"


def test_research_tools_and_denied() -> None:
    assert "WebSearch" in roles.research_tools(False) and "Bash(curl:*)" not in roles.research_tools(False)
    assert "Bash(curl:*)" in roles.research_tools(True)
    assert roles.denied_tools_for("coder") == roles.DENIED_TOOLS
    d = roles.denied_tools_for("researcher")
    assert "WebFetch" not in d and "WebSearch" not in d and "Bash(curl:*)" in d
    assert "Bash(curl:*)" not in roles.denied_tools_for("researcher", allow_curl=True)
    assert "Bash(git push:*)" in d
    assert roles.tools_for("researcher", None) == roles.research_tools(False)
    assert roles.RESEARCH_SCHEMA["properties"]["answer_md"]


def test_resolve_effort_and_meta(project: Project) -> None:
    meta = agents_mod.AgentMeta(file="a.md", name="A", role=None, tools=None, max_turns=None, timeout_s=None,
                                model=None, body="", effort="high")
    assert roles.resolve_effort("low", meta, "max") == "low"
    assert roles.resolve_effort(None, meta, "max") == "high"
    assert roles.resolve_effort(None, None, "max") == "max"
    assert roles.resolve_effort(None, None, None) == "medium"
    assert roles.resolve_effort(None, None, None, "claude-sonnet-5-6") == "medium"
    # an id outside Sonnet/Opus (custom, Fable, Haiku) gets no fallback effort, only one that is set
    assert roles.resolve_effort(None, None, None, "claude-fable-5-1") is None
    assert roles.resolve_effort("high", None, None, "claude-fable-5-1") == "high"
    project.agents_dir.mkdir(parents=True, exist_ok=True)
    (project.agents_dir / "agent-x.md").write_text("---\nrole: researcher\neffort: xhigh\n---\nbody")
    (project.agents_dir / "agent-y.md").write_text("---\neffort: huge\n---\nbody")
    x = agents_mod.load_agent_meta(project, "agent-x.md")
    assert x.effort == "xhigh" and roles.resolve_role(
        AgentNode(id="n", type="agent", name="N", position={"x": 0, "y": 0}), None, x) == "researcher"
    assert agents_mod.load_agent_meta(project, "agent-y.md").effort is None


def test_render_research_and_review_md() -> None:
    items = [
        ResearchItem(index=2, question="Q2?", finding=None),
        ResearchItem(index=1, question="Q1?", finding=ResearchFinding(
            answer_md="A1", sources=[ResearchSource(title="Doc", url="https://example.invalid/x")], confidence="high")),
    ]
    md = roles.render_research_md(items)
    assert md.index("## Q1?") < md.index("## Q2?") and "[Doc](https://example.invalid/x)" in md and "failed" in md
    r = StepReview(kind="questions", questions=["a?", "b?"], instructions="Please answer.")
    assert roles.render_review_md(r, None) == "Please answer.\n\n1. a?\n2. b?\n"
    assert "report" in roles.render_review_md(StepReview(kind="verify"), "report")


def test_the_github_text_of_a_full_question_has_the_parts_in_order_and_an_old_one_is_unchanged() -> None:
    """#1474: the comment on GitHub shows the parts in one order, the pick last; an old question reads as it did."""
    from test_question_shape import full

    q = full()
    md = roles.render_review_md(StepReview(kind="questions", questions=[q.question], question_items=[q]), None)
    order = ["Where we are:", "What:", "Why it matters:", "What should count", "Count it as a result", "You get:", "The catch:", "Easy to change later", "mifal would pick:"]
    at = [md.index(x) for x in order]
    assert at == sorted(at) and md.rstrip().endswith("or answer in your own words") and "(recommended)" not in md
    assert md.index("mifal would pick:") < md.index("or answer in your own words")
    old = PlannerQuestion.model_validate({"id": "q1", "question": "Which?", "options": [
        {"id": "a", "label": "A", "description": "First."}, {"id": "b", "label": "B"}], "recommended": "a"})
    md_old = roles.render_review_md(StepReview(kind="questions", questions=["Which?"], question_items=[old]), None)
    assert "1. Which?" in md_old and "- **A**: First. (recommended)" in md_old and "Where we are" not in md_old


# ---- sdk options ----


def test_build_options_effort_and_denied(tmp_path: Path) -> None:
    o = build_options(agent_request(tmp_path))
    assert isinstance(o, ClaudeAgentOptions) and o.effort is None and o.disallowed_tools == roles.DENIED_TOOLS
    o = build_options(agent_request(tmp_path, effort="high", disallowed_tools=["X"]))
    assert o.effort == "high" and o.disallowed_tools == ["X"]


# ---- labels ----


def test_labels_phase5() -> None:
    assert labels.on_risk(["mifal:risk:low", "x"], "high") == labels.LabelChange(
        add=("mifal:risk:high",), remove=("mifal:risk:low", "mifal:risk:medium"))
    held = ["mifal:in-progress", "mifal:risk:high", labels.NEEDS_INPUT, "mifal:coding"]
    ok = labels.on_success(held, "mifal:done")
    assert "mifal:risk:high" not in ok.remove and labels.NEEDS_INPUT in ok.remove and "mifal:coding" in ok.remove
    bad = labels.on_failure(held, "mifal:ready")
    assert "mifal:risk:high" not in bad.remove and labels.NEEDS_INPUT in bad.remove and labels.FAILED in bad.add
    assert "mifal:risk:high" not in labels.on_edge(held, "mifal:fixing").remove
    assert labels.on_wait([]).add == (labels.NEEDS_INPUT,) and labels.on_continue([]).remove == (labels.NEEDS_INPUT,)
    names = {n: c for n, c, _ in labels.required_labels([])}
    assert names["mifal:risk:low"] == "0e8a16" and names["mifal:risk:medium"] == "fbca04"
    assert names["mifal:risk:high"] == "d93f0b" and names[labels.NEEDS_INPUT] == "8a63d2"


# ---- status comment ----


def test_status_comment_phase5() -> None:
    waiting = StepRecord(id="03-ask", index=3, node_id="a", node_type="review", node_name="Planner questions",
                         status="waiting", review=StepReview(kind="questions", questions=["q"]))
    research = StepRecord(id="02-r", index=2, node_id="r", node_type="research", node_name="Research",
                          status="running", agents=[{"index": i, "question": "q", "status": "running", "dir": f"agents/0{i}"} for i in (1, 2)])
    rec = RunRecord(ticket="7", seq=1, kind="issue", created_at="t", status="waiting", steps=[research, waiting],
                    risk=Risk(level="high", note="Touches payments"))
    body = render(rec)
    assert "**Risk:** High: Touches payments" in body
    assert "Waiting for your answer" in body and "(2 agents)" in body
    c = render_review_comment(rec, waiting, "1. q?")
    assert c.startswith(review_marker("7", 1, "03-ask")) and "mifal needs your input" in c
    assert "Reply to this comment on GitHub, or answer in mifal. Replying continues the run." in c
    assert is_mifal_comment(c)
    verify = waiting.model_copy(update={"review": StepReview(kind="verify")})
    assert "please verify the task" in render_review_comment(rec, verify, "r")
    approval = waiting.model_copy(update={"review": StepReview(kind="approval")})
    assert "waiting for your review" in render_review_comment(rec, approval, "r")


# ---- brief ----


def _step(index: int, name: str, ntype: str, **kw) -> StepRecord:
    base = dict(id=f"{index:02d}-{name.lower()}", index=index, node_id=name.lower(), node_type=ntype, node_name=name,
                status="succeeded", summary=f"{name} done")
    base.update(kw)
    return StepRecord.model_validate(base)


def _ctx(project: Project, tmp_path: Path, steps, current, **kw) -> BriefContext:
    run_dir = tmp_path / "run"
    for s in steps:
        d = run_dir / "steps" / s.id
        d.mkdir(parents=True, exist_ok=True)
        (d / "output.md").write_text(f"output of {s.node_name}\n")
    rec = RunRecord(ticket="7", seq=1, kind="issue", created_at="t", steps=[*steps, current], base_sha="abc")
    node = AgentNode.model_validate({"id": current.node_id, "type": "agent", "name": current.node_name,
                                     "position": {"x": 0, "y": 0}})
    base = dict(project=project, run=rec, run_dir=run_dir, workflow=None, node=node, step=current,
                role=current.role or "planner", agent_body="", issue=GhIssueDetail(number=7, title="T", body="B"),
                worktree=tmp_path / "wt", reason=None, findings=[], feedback=None)
    base.update(kw)
    return BriefContext(**base)


def test_planner_brief_options(project: Project, tmp_path: Path) -> None:
    cur = _step(9, "Planner", "agent", role="planner", status="running", node_id="n_plan")
    ctx = _ctx(project, tmp_path, [], cur, planner_options=["code", "research", "ask"], research_left=1, max_research=6)
    b = build_brief(ctx)
    assert "risk" in b.system_prompt and "low" in b.system_prompt
    assert "up to 6 focused research questions" in b.prompt and "rounds left: 1" in b.prompt
    assert "ask the person up to 10 questions" in b.prompt
    only = build_brief(_ctx(project, tmp_path, [], cur, planner_options=["code"]))
    assert "`research`" not in only.prompt and "`ask`" not in only.prompt and "`code`" in only.prompt
    no_ask = build_brief(_ctx(project, tmp_path, [], cur, planner_options=["code", "research"]))
    assert "`ask`" not in no_ask.prompt


def test_brief_progress_phase5(project: Project, tmp_path: Path) -> None:
    review = StepReview(kind="questions", questions=["Which format?"], answers=["ISO"], answered_at="t")
    verify = StepReview(kind="verify", note="It is a real bug", answered_at="t")
    steps = [
        _step(1, "Planner", "agent", role="planner", node_id="n_plan"),
        _step(2, "Research", "research", node_id="n_research"),
        _step(3, "Planner questions", "review", node_id="n_ask", review=review),
        _step(4, "Coder", "agent", role="coder", node_id="n_code", outcome="no_changes"),
        _step(5, "Verify task", "review", node_id="n_verify", review=verify),
    ]
    cur = _step(6, "Planner", "agent", role="planner", status="running", node_id="n_plan")
    p = build_brief(_ctx(project, tmp_path, steps, cur, planner_options=["code"])).prompt
    assert "Research findings" in p and "output of Research" in p
    assert "Which format?" in p and "Answer: ISO" in p
    assert "Verified by the person: It is a real bug" in p
    assert "The Coder made no changes" in p and "output of Coder" in p


def test_research_brief(project: Project, tmp_path: Path) -> None:
    plan = _step(1, "Planner", "agent", role="planner", node_id="n_plan")
    d = tmp_path / "run" / "steps" / plan.id
    d.mkdir(parents=True)
    (d / "output.md").write_text("THE PLAN")
    rec = RunRecord(ticket="7", seq=1, kind="issue", created_at="t", steps=[plan])
    ctx = ResearchBriefContext(
        project=project, run=rec, run_dir=tmp_path / "run", node_name="Research", step=plan, question="Q two?",
        index=2, siblings=["Q one?", "Q two?", "Q three?"], issue=GhIssueDetail(number=7, title="T", body="B"),
        agent_body="PERSONA", allow_curl=True)
    b = build_research_brief(ctx)
    assert b.system_prompt.startswith("PERSONA") and "GET or HEAD" in b.system_prompt
    assert "THE PLAN" in b.prompt and "yours is #2" in b.prompt and "2. Q two?  **(yours)**" in b.prompt
    assert "## Your question (#2)\n\nQ two?" in b.prompt and "# Issue #7: T" in b.prompt
    no_curl = build_research_brief(ResearchBriefContext(**{**ctx.__dict__, "allow_curl": False}))
    assert "GET or HEAD" not in no_curl.system_prompt


# ---- fake agent ----

_SCHEMA = roles.planner_schema(["research", "ask"], 3)


def _planner_req(tmp_path: Path, prompt: str, schema=_SCHEMA):
    return agent_request(tmp_path, role="planner", node_name="Planner", prompt=prompt, output_schema=schema)


def test_fake_planner_markers(tmp_path: Path) -> None:
    fake = FakeAgentRunner()
    plain, _ = run(fake, _planner_req(tmp_path, "# Issue #7: Add\n\nbody"))
    assert plain.structured["next"] == "code" and plain.structured["risk"]["level"] == "low"
    plan_file = tmp_path / "step" / "plan.md"
    assert plain.text == plan_file.read_text() and "plan_md" not in plain.structured and len(plain.text) >= roles.PLAN_MIN
    res, _ = run(fake, _planner_req(tmp_path, "# Issue #7: Add [fake:research]\n"))
    assert res.structured["next"] == "research" and len(res.structured["research_questions"]) == 3
    jsonschema.validate(res.structured, _SCHEMA)
    again, _ = run(fake, _planner_req(tmp_path, "# Issue #7: Add [fake:research]\n\n### 02 Research\n\n**Research findings**"))
    assert again.structured["next"] == "code"
    no_opt, _ = run(fake, _planner_req(tmp_path, "# Issue #7: x [fake:research]\n", roles.planner_schema([], 3)))
    assert no_opt.structured["next"] == "code"
    ask, _ = run(fake, _planner_req(tmp_path, "# Issue #7: x [fake:ask]\n"))
    assert ask.structured["next"] == "ask" and len(ask.structured["questions"]) == 2
    done, _ = run(fake, _planner_req(tmp_path, "# Issue #7: x [fake:ask]\n1. q\n   Answer: yes"))
    assert done.structured["next"] == "code"
    high, _ = run(fake, _planner_req(tmp_path, "# Issue #7: x [fake:risk:high]\n"))
    assert high.structured["risk"]["level"] == "high"


def test_fake_researcher_noop_and_match_keys(tmp_path: Path) -> None:
    script = tmp_path / "s.yaml"
    script.write_text(
        "defaults: {delay_s: 0.0}\nresponses:\n"
        "  - match: {role: researcher, index: 2}\n    structured: {answer_md: second, sources: []}\n"
        "  - match: {role: researcher, question: pricing}\n    structured: {answer_md: price, sources: []}\n")
    fake = FakeAgentRunner(script)
    prompt = "## Your question (#1)\n\nWhat is the pricing?\n\n## Your step\n"
    r1, _ = run(fake, agent_request(tmp_path, role="researcher", node_name="Research #1", prompt=prompt,
                                    output_schema=roles.RESEARCH_SCHEMA))
    assert r1.structured["answer_md"] == "price"
    r2, _ = run(fake, agent_request(tmp_path, role="researcher", node_name="Research #2", prompt="x",
                                    output_schema=roles.RESEARCH_SCHEMA))
    assert r2.structured["answer_md"] == "second"
    r3, _ = run(FakeAgentRunner(), agent_request(tmp_path, role="researcher", node_name="Research #3", prompt="x",
                                                 output_schema=roles.RESEARCH_SCHEMA))
    jsonschema.validate(r3.structured, roles.RESEARCH_SCHEMA)
    assert r3.structured["sources"][0]["url"].startswith("https://example.invalid/")
    wt = tmp_path / "wt"
    run(FakeAgentRunner(), agent_request(tmp_path, prompt="# Issue #7: x [fake:noop]\n"))
    assert not (wt / "MIFAL_FAKE.md").exists()
    run(FakeAgentRunner(), agent_request(tmp_path, prompt="# Issue #7: x [fake:noop]\nVerified by the person: ok"))
    assert (wt / "MIFAL_FAKE.md").exists()


# ---- templates ----


def test_templates_folder_layout(project: Project) -> None:
    assert has_template("dev") and has_template("input") and not has_template("custom")
    assert template_count("dev") == 2 and template_count("custom") == 0
    infos = list_templates()
    assert [(i.type, i.id, i.name) for i in infos] == [
        ("design", "studio", "Feature design"), ("dev", "standard", "Development"), ("dev", "lean", "Lean development"),
        ("input", "single-agent", "Single agent"),
        ("net", "stage", "Safety net"), ("publish", "publish", "Publish"), ("release", "changelog-release", "Release"), ("research", "deep-research", "Deep research")]
    assert list_templates("dev")[0].node_count == 22 and list_templates("nope") == []
    assert all(n.check_id is None for i in infos for n in i.graph.nodes if n.type == "check")
    g = load_template("dev", {"run-tests.sh": 1, "lint.sh": 2}, "standard")
    assert g is not None and g.model_dump() == load_template("dev", {"run-tests.sh": 1, "lint.sh": 2}).model_dump()
    assert {"n_research", "n_ask", "n_verify"} <= {n.id for n in g.nodes}
    with pytest.raises(UnknownTemplate):
        load_template("dev", {}, "nope")
    assert load_template("custom", {}, "x") is None

    project.agents_dir.mkdir(parents=True, exist_ok=True)
    (project.agents_dir / "agent-researcher.md").unlink(missing_ok=True)
    written = ensure_template_files(project, g)
    assert "agent-researcher.md" in written and (project.agents_dir / "agent-researcher.md").is_file()
    (project.agents_dir / "agent-researcher.md").write_text("custom")
    assert "agent-researcher.md" not in ensure_template_files(project, g)
    assert (project.agents_dir / "agent-researcher.md").read_text() == "custom"


# ---- graph validation ----

_ROLES = {"agent-planner.md": "planner", "agent-coder.md": "coder", "agent-reviewer.md": "reviewer",
          "agent-ui.md": "reviewer", "agent-ux.md": "reviewer", "agent-security.md": "reviewer", "agent-docs.md": "reviewer",
          "agent-migration.md": "reviewer", "agent-spec.md": "reviewer", "agent-researcher.md": "researcher"}


def _dev_graph():
    return load_template("dev", {"run-tests.sh": 1, "lint.sh": 2})


def codes(issues):
    return sorted((i.severity, i.code) for i in issues)


def test_dev_template_is_valid() -> None:
    assert graph_mod.validate_graph(_dev_graph(), None, set(_ROLES), _ROLES) == []


def test_research_review_rules() -> None:
    g = _dev_graph()
    nodes = [n for n in g.nodes if n.id not in ("n_research",)]
    edges = [e for e in g.edges if e.id not in ("e_research_plan", "e_plan_research")]
    broken = g.model_copy(update={"nodes": [*nodes, next(n for n in g.nodes if n.id == "n_research")], "edges": edges})
    assert ("error", "missing-edge") in codes(graph_mod.validate_graph(broken, None, set(_ROLES), _ROLES))
    assert ("warning", "unreachable") in codes(graph_mod.validate_graph(broken, None, set(_ROLES), _ROLES))

    edges = [e for e in g.edges if e.id != "e_ask_plan"]
    issues = graph_mod.validate_graph(g.model_copy(update={"edges": edges}), None, set(_ROLES), _ROLES)
    assert any(i.code == "missing-edge" and i.node_id == "n_ask" for i in issues)

    # research edge to a non-research node; ask edge to a non-review node
    edges = [e.model_copy(update={"target": "n_code"}) if e.id in ("e_plan_research", "e_plan_ask") else e for e in g.edges]
    issues = graph_mod.validate_graph(g.model_copy(update={"edges": edges}), None, set(_ROLES), _ROLES)
    assert sum(1 for i in issues if i.code == "bad-outcome") == 2

    # roles: research from a coder, no_changes from a reviewer
    roles_bad = {**_ROLES, "agent-planner.md": "coder", "agent-coder.md": "reviewer"}
    issues = graph_mod.validate_graph(g, None, set(_ROLES), roles_bad)
    assert sum(1 for i in issues if i.code == "bad-outcome") == 3  # research, ask, no_changes
    assert graph_mod.validate_graph(g, None, set(_ROLES), None) == []  # roles unknown: rules skipped

    # research-input: an edge other than a planner's `research` edge
    extra = g.edges[0].model_copy(update={"id": "e_x", "source": "n_start", "target": "n_research", "outcome": "done"})
    issues = graph_mod.validate_graph(g.model_copy(update={"edges": [*g.edges, extra]}), None, set(_ROLES), _ROLES)
    assert ("warning", "research-input") in codes(issues)


def test_flow_order_keeps_research_nodes() -> None:
    g = _dev_graph()
    order = graph_mod.flow_order(g)
    assert {"n_research", "n_ask", "n_verify"} <= set(order) and order[0] == "n_start"
    assert order.index("n_plan") < order.index("n_research") < order.index("n_code") < order.index("n_ask")
