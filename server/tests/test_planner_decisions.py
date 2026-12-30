"""Issue #621: the Planner's decision list: schema, normalisation, briefs, decisions.json, PR body, seed refresh."""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any

from engine_stubs import Harness
from test_issue_changes import PAD, Spy

from mifal.initialize import OLD_AGENT_SEED_HASHES, refresh_seed_agents
from mifal.runtime.brief import HANDOFF_REQUEST
from mifal.runtime.roles import MAX_DECISIONS, normalize_decisions, normalize_planner, planner_schema
from mifal.runtime.where_to_look import parse_handoff
from mifal.schemas import Decision, DecisionChange, Handoff, PlannerOutput, PlannerQuestion, Risk


def run(coro):
    return asyncio.run(coro)


def dec(i: str = "d1", **kw: Any) -> Decision:
    base: dict[str, Any] = {"id": i, "title": f"Title {i}", "choice": f"Choice {i}", "alternatives": ["Other"], "reason": "Because."}
    return Decision(**{**base, **kw})


def test_schema_accepts_a_list_an_empty_list_and_a_missing_one():
    base = {"risk": {"level": "low", "note": ""}}
    got = PlannerOutput.model_validate({**base, "decisions": [dec().model_dump()]})
    assert got.decisions[0].kind == "technical" and got.decisions[0].reversible is True
    assert PlannerOutput.model_validate({**base, "decisions": []}).decisions == []
    assert PlannerOutput.model_validate(base).decisions == []  # an old planner.json
    assert "decisions" in planner_schema(["code"], 3)["properties"]
    assert planner_schema(["code"], 3)["properties"]["decisions"]["maxItems"] == MAX_DECISIONS


def test_normalize_drops_stubs_and_empty_entries_and_trims():
    items = [
        dec("a", title="  Retry   of POST  "), dec("b", title="", choice=""), dec("c", choice="placeholder"), dec("d", choice="TBD"),
        dec("e", alternatives=["1", "", "2", "3", "4"], reason="n/a"),
    ]
    got = normalize_decisions(items)
    assert [d.id for d in got] == ["a", "e"]
    assert got[0].title == "Retry of POST"
    assert got[1].alternatives == ["1", "2", "3"] and got[1].reason == ""


def test_a_decision_without_a_title_gets_one_from_what_it_has():
    """#1580: the title comes from the question, else the old question text, else the choice, as one line."""
    ask = PlannerQuestion(question="Which\n  transport should it use?", options=[])
    long_choice = "Use a very long choice " * 20
    got = normalize_decisions([
        dec("a", title="", ask=ask), dec("b", title="", question="The ticket's own text"), dec("c", title="", choice="  Plain\ntext "),
        dec("d", title="placeholder", choice=long_choice), dec("e", title="", ask=PlannerQuestion(question="  ")),
    ])
    assert [d.title for d in got][:3] == ["Which transport should it use?", "The ticket's own text", "Plain text"]
    assert len(got[3].title) <= 120 and got[3].title.startswith("Use a very long choice") and got[3].title.endswith("…")
    assert got[4].title == "Choice e"  # an empty question is no title
    assert all("\n" not in d.title for d in got)
    assert [d.title_from_question for d in got] == [True, False, False, False, False]
    assert "title_from_question" not in got[0].model_dump() and "title_from_question" not in Decision.model_json_schema()["properties"]


def test_the_planner_schema_requires_title_and_choice_for_a_decision():
    for options in (["code"], ["code", "ask"]):
        item = planner_schema(options, 3)["properties"]["decisions"]["items"]
        assert {"title", "choice"} <= set(item["required"]) and {"title", "choice"} <= set(item["properties"]), options
        assert ("ask" in item["properties"]) == ("ask" in options)


def test_normalize_makes_ids_unique_and_caps_the_list():
    got = normalize_decisions([dec("x"), dec("x"), dec("")])
    ids = [d.id for d in got]
    assert len(set(ids)) == 3 and ids[0] == "x"
    assert len(normalize_decisions([dec(f"i{n}") for n in range(30)])) == MAX_DECISIONS
    assert normalize_decisions(None) == [] and normalize_decisions("nope") == []


def test_normalize_planner_normalises_decisions():
    out = PlannerOutput(risk=Risk(level="low", note=""), decisions=[dec("a"), dec("b", choice="")])
    fixed, _ = normalize_planner(out, ["code"], 3)
    assert [d.id for d in fixed.decisions] == ["a"]


def test_parse_handoff_reads_decision_changes_and_drops_bad_ones():
    text = "```mifal-handoff\n" + json.dumps({"decision_changes": [
        {"id": "d1", "new_choice": "Plain text", "why": "Client cannot parse JSON"}, {"id": "d2"}, "x", {"id": "", "new_choice": "y"},
    ]}) + "\n```"
    h = parse_handoff(text)
    assert h is not None and h.decision_changes == [DecisionChange(id="d1", new_choice="Plain text", why="Client cannot parse JSON")]
    assert h.deviations == [] and parse_handoff("```mifal-handoff\n" + json.dumps({"decision_changes": [{"id": "d2"}]}) + "\n```") is None
    assert "decision_changes" in HANDOFF_REQUEST and Handoff().decision_changes == []


def planner(decisions: list[dict[str, Any]]) -> dict[str, Any]:
    out = {"plan_md": "## Brief" + PAD, "risk": {"level": "low", "note": ""}, "next": "code", "decisions": decisions}
    return {"match": {"role": "planner"}, "structured": out}


DECISIONS = [
    {"id": "d1", "title": "Error format", "choice": "Problem JSON", "alternatives": ["Plain text"], "reason": "Clients parse it.",
     "risk": "low", "reversible": True, "kind": "technical"},
    {"id": "d2", "title": "Retry of POST /issues/batch", "choice": "Idempotency key", "alternatives": ["No retry", "Dedupe"],
     "reason": "Timeouts.", "risk": "high", "reversible": False, "kind": "product"},
]


def test_a_run_saves_the_decisions_and_shows_them_to_the_coder_reviewers_and_the_pr(tmp_path):
    async def main():
        handoff = "Done.\n\n```mifal-handoff\n" + json.dumps({"decision_changes": [{"id": "d1", "new_choice": "Plain text", "why": "Legacy client"}]}) + "\n```"
        h = Harness(tmp_path, responses=[
            planner(DECISIONS),
            {"match": {"role": "coder"}, "text": handoff, "edits": [{"path": "src/a.py", "content": "a\n"}]},
        ])
        spy = Spy(h.agents)
        h.ports.agents = spy  # type: ignore[assignment]
        n = h.issue()
        await h.rt.start()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        pstep = next(s for s in rec.steps if s.role == "planner")
        saved = json.loads((h.paths.step_dir(str(n), 1, pstep.id) / "decisions.json").read_text())
        assert [d["id"] for d in saved] == ["d1", "d2"]
        coder = spy.prompts("coder")[0]
        assert "## Decisions (fixed)" in coder and "Idempotency key" in coder and "decision_changes" in coder
        reviews = spy.prompts("reviewer")
        assert reviews and all("Flag code that contradicts" in p and "Problem JSON" in p for p in reviews)
        coder_step = next(s for s in rec.steps if s.role == "coder")
        assert coder_step.handoff is not None and coder_step.handoff.decision_changes[0].id == "d1"
        body = h.gh.state.prs[0].body
        assert "## Decisions" in body
        lines = body.split("## Decisions")[1].split("\n## ")[0].strip().splitlines()
        assert lines[0].startswith("- **Retry of POST /issues/batch**") and "high risk, irreversible" in lines[0]  # high risk first
        assert "needs your approval before merge" in lines[0] and "approval" not in lines[1]  # issue #622: autonomy 3
        assert lines[1].startswith("- **Error format**") and "changed by the Coder: Plain text" in lines[1]
        await h.rt.stop()

    run(main())


def test_no_decisions_means_no_section_anywhere(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[planner([]), {"match": {"role": "coder"}, "text": "Done.", "edits": [{"path": "src/a.py", "content": "a\n"}]}])
        spy = Spy(h.agents)
        h.ports.agents = spy  # type: ignore[assignment]
        n = h.issue()
        await h.rt.start()
        await h.run_to_idle()
        assert h.record(n).status == "succeeded"
        assert "## Decisions" not in spy.prompts("coder")[0]
        assert "## Decisions" not in h.gh.state.prs[0].body
        await h.rt.stop()

    run(main())


def test_the_planner_request_is_in_the_planner_brief(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[planner([]), {"match": {"role": "coder"}, "text": "Done.", "edits": [{"path": "src/a.py", "content": "a\n"}]}])
        spy = Spy(h.agents)
        h.ports.agents = spy  # type: ignore[assignment]
        h.issue()
        await h.rt.start()
        await h.run_to_idle()
        assert "Set `decisions` to every decision a reviewer would want to see" in spy.prompts("planner")[0]
        await h.rt.stop()

    run(main())


def test_an_unedited_old_planner_prompt_is_refreshed_and_an_edited_one_is_not(project, monkeypatch) -> None:
    path = project.agents_dir / "agent-planner.md"
    old = "an older planner seed\n"
    monkeypatch.setitem(OLD_AGENT_SEED_HASHES, "agent-planner.md", frozenset({hashlib.sha256(old.encode()).hexdigest()}))
    path.write_text(old)
    assert refresh_seed_agents(project) == ["Updated agents/agent-planner.md (the Planner lists its decisions, writes an API contract and suggests the Coder's model and effort, a design ticket's plan states its layout, and a question for the owner has one shape: where we are, what, why it matters, the answers with what you get and the catch, and the pick last; it now runs the newest Sonnet or Opus)"]
    assert "## Decisions" in path.read_text()
    assert refresh_seed_agents(project) == []
    path.write_text("my own planner\n")
    assert refresh_seed_agents(project) == [] and path.read_text() == "my own planner\n"


def test_the_shipped_planner_seed_is_not_in_its_own_old_hash_list() -> None:
    from mifal.initialize import _seed_files

    new = dict(_seed_files("agents"))["agent-planner.md"]
    assert hashlib.sha256(new.encode()).hexdigest() not in OLD_AGENT_SEED_HASHES["agent-planner.md"]


def test_a_plan_that_changes_the_layout_records_a_high_risk_product_decision_and_a_layout_section(tmp_path):
    from test_spec_review import design_1014_body

    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.gh.add_issue("Build", body=design_1014_body() + "\n[fake:layout-modal]\n", labels=("mifal:ready",)).number
        await h.run_to_idle()
        rec = h.record(n)
        pstep = next(s for s in rec.steps if s.role == "planner")
        saved = json.loads((h.paths.step_dir(str(n), 1, pstep.id) / "decisions.json").read_text())
        assert any(d["kind"] == "product" and d["risk"] == "high" and not d["reversible"] for d in saved)
        plan = (h.paths.step_dir(str(n), 1, pstep.id) / "output.md").read_text()
        assert "## Layout" in plan and "modal" in plan
        # autonomy 3 (the default): the high-risk decision holds the merge until the person approves (docs/autonomy.md)
        assert rec.status == "succeeded", rec.error
        pr_body = h.gh.state.prs[0].body
        line = next(ln for ln in pr_body.split("## Decisions")[1].splitlines() if "high risk" in ln)
        assert "needs your approval before merge" in line
        await h.rt.stop()

    run(main())
