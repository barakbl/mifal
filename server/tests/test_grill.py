"""The chats' "Grill me" flow: POST /grill/questions, /grill/research, /grill/finish."""

from __future__ import annotations

from api_helpers import R, ctx_of
from test_api_integration import live  # noqa: F401  (fixture)

from mifal.runtime.ports import AgentResult
from mifal.workflows import empty_graph


def _ticket() -> dict:
    return {"kind": "ticket", "draft": {"title": "Add dark mode", "summary": "Users want it."}}


def _workflow() -> dict:
    return {"kind": "workflow", "graph": empty_graph().model_dump(mode="json")}


def _spy(live, structured: dict | None = None):
    seen: list = []
    inner = ctx_of(live).runtime.ports.agents

    class Spy:
        async def run(self, req, on_trace):
            seen.append(req)
            if structured is not None:
                return AgentResult(status="ok", structured=structured)
            return await inner.run(req, on_trace)

    ctx_of(live).runtime.ports.agents = Spy()
    return seen


def test_question_count_follows_the_level(live):
    for level, n in (("quick", 3), ("normal", 6), ("deep", 10)):
        res = live.post(f"{R}/grill/questions", json={"context": _ticket(), "level": level, "text": "hi"})
        assert res.status_code == 200, res.text
        qs = res.json()["questions"]
        assert len(qs) == n
        assert all(2 <= len(q["options"]) <= 5 for q in qs)


def test_default_level_is_normal(live):
    res = live.post(f"{R}/grill/questions", json={"context": _workflow()})
    assert res.status_code == 200 and len(res.json()["questions"]) == 6


def test_options_are_deduplicated_ids_are_generated_and_extra_questions_dropped(live):
    q = {"id": "x", "text": "  Which?  ", "why": "w", "options": [
        {"id": "z", "label": "A"}, {"id": "z", "label": "a"}, {"id": "y", "label": "  "}, {"id": "k", "label": "B"}]}
    bad = {"id": "y", "text": "Only one option", "options": [{"id": "1", "label": "A"}, {"id": "2", "label": "a"}]}
    _spy(live, {"questions": [q, bad, q, q, q]})
    res = live.post(f"{R}/grill/questions", json={"context": _ticket(), "level": "quick"})
    assert res.status_code == 200, res.text
    qs = res.json()["questions"]
    assert [x["id"] for x in qs] == ["q1", "q2", "q3"]  # the bad one was dropped, capped at 3
    assert qs[0]["text"] == "Which?"
    assert [o["label"] for o in qs[0]["options"]] == ["A", "B"]
    assert [o["id"] for o in qs[0]["options"]] == ["o1", "o2"]


def test_no_usable_questions_is_502(live):
    _spy(live, {"questions": [{"id": "a", "text": "x", "options": [{"id": "1", "label": "A"}, {"id": "2", "label": "A"}]}]})
    assert live.post(f"{R}/grill/questions", json={"context": _ticket()}).status_code == 502


def test_research_uses_the_einstein_model_and_web_tools(live):
    seen = _spy(live)
    question = {"id": "q1", "text": "Which?", "options": [{"id": "o1", "label": "A"}, {"id": "o2", "label": "B"}]}
    res = live.post(f"{R}/grill/research", json={"context": _ticket(), "question": question})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["suggested_option_id"] == "o1" and body["answer"] and body["context_notes"]
    req = seen[-1]
    assert req.model == "claude-fable-5-2" == body["model"]
    assert req.role == "researcher" and "WebSearch" in req.tools


def test_research_reads_the_model_from_the_agent_file_and_falls_back(live):
    project = ctx_of(live).project
    path = project.root / ".mifal" / "agents" / "agent-einstein.md"
    seen = _spy(live)
    question = {"id": "q1", "text": "Which?", "options": [{"id": "o1", "label": "A"}, {"id": "o2", "label": "B"}]}
    path.write_text(path.read_text().replace("model: claude-fable-5-2", "model: claude-test-einstein"))
    assert live.post(f"{R}/grill/research", json={"context": _ticket(), "question": question}).status_code == 200
    assert seen[-1].model == "claude-test-einstein"
    path.unlink()
    assert live.post(f"{R}/grill/research", json={"context": _ticket(), "question": question}).status_code == 200
    assert seen[-1].model == "claude-fable-5-2"


def test_research_drops_an_unknown_suggested_option(live):
    _spy(live, {"suggested_option_id": "nope", "answer": "Because.", "context_notes": ""})
    question = {"id": "q1", "text": "Which?", "options": [{"id": "o1", "label": "A"}, {"id": "o2", "label": "B"}]}
    body = live.post(f"{R}/grill/research", json={"context": _ticket(), "question": question}).json()
    assert body["suggested_option_id"] is None


def test_finish_for_a_ticket_returns_a_proposal_and_changes_nothing(live):
    answers = [{"question": "Q?", "answer": "A", "source": "option"}]
    before = ctx_of(live).project.root / ".mifal" / "workflows"
    snapshot = sorted(p.name for p in before.rglob("*"))
    res = live.post(f"{R}/grill/finish", json={"context": _ticket(), "answers": answers})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["summary"] and body["suggestions"]
    assert body["proposal_draft"]["title"] == "Add dark mode (grilled)" and body["proposal_graph"] is None
    assert sorted(p.name for p in before.rglob("*")) == snapshot


def test_finish_for_a_workflow_returns_a_valid_graph(live):
    res = live.post(f"{R}/grill/finish", json={"context": _workflow(), "answers": []})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["proposal_draft"] is None
    assert "Done (reviewed)" in [n["name"] for n in body["proposal_graph"]["nodes"]]


def test_finish_drops_an_invalid_graph(live):
    graph = empty_graph().model_dump(mode="json")
    graph["edges"].append({"id": "e_bad", "source": "nope", "target": "nada", "outcome": "done"})
    _spy(live, {"summary": "Done.", "suggestions": ["x"], "proposal_graph": graph})
    body = live.post(f"{R}/grill/finish", json={"context": _workflow(), "answers": []}).json()
    assert body["proposal_graph"] is None and "could not produce a valid edit" in body["summary"]


def test_context_must_match_its_kind(live):
    for ctx in ({"kind": "ticket"}, {"kind": "workflow"}, {**_ticket(), "graph": _workflow()["graph"]},
                {"kind": "workflow", "draft": {"title": "x"}}):
        assert live.post(f"{R}/grill/questions", json={"context": ctx}).status_code == 422


def test_unknown_level_is_422(live):
    assert live.post(f"{R}/grill/questions", json={"context": _ticket(), "level": "insane"}).status_code == 422


def test_agent_failure_is_a_clean_502(live):
    class Boom:
        async def run(self, req, on_trace):
            return AgentResult(status="error", error="model exploded")

    ctx_of(live).runtime.ports.agents = Boom()
    for path, body in (("questions", {"context": _ticket()}),
                       ("finish", {"context": _ticket(), "answers": []}),
                       ("research", {"context": _ticket(), "question": {
                           "id": "q", "text": "?", "options": [{"id": "1", "label": "A"}, {"id": "2", "label": "B"}]}})):
        res = live.post(f"{R}/grill/{path}", json=body)
        assert res.status_code == 502 and "model exploded" in res.json()["detail"], path


def test_research_output_is_capped_to_what_finish_accepts(live):
    seen = _spy(live, {"suggested_option_id": None, "answer": "a" * 5000, "context_notes": "n" * 9000})
    question = {"id": "q1", "text": "Which?", "options": [{"id": "o1", "label": "A"}, {"id": "o2", "label": "B"}]}
    body = live.post(f"{R}/grill/research", json={"context": _ticket(), "question": question}).json()
    assert len(body["answer"]) == 1500 and len(body["context_notes"]) == 3900
    assert "WebSearch" not in seen[-1].disallowed_tools and "Bash(curl:*)" in seen[-1].disallowed_tools
    finish = {"context": _ticket(), "answers": [
        {"question": "Which?", "answer": body["answer"], "source": "research", "notes": body["context_notes"]}]}
    assert live.post(f"{R}/grill/finish", json=finish).status_code != 422  # the spy answers it with research output


def test_lenient_question_output_is_cleaned_not_rejected(live):
    many = [{"id": str(i), "label": f"opt{i}"} for i in range(8)]
    long_q = {"text": "t" * 900, "options": many}
    one = {"text": "one option", "options": [{"id": "1", "label": "A"}]}
    _spy(live, {"questions": [one, long_q]})
    res = live.post(f"{R}/grill/questions", json={"context": _ticket(), "level": "quick"})
    assert res.status_code == 200, res.text
    qs = res.json()["questions"]
    assert len(qs) == 1 and len(qs[0]["text"]) == 500 and len(qs[0]["options"]) == 5


def _feature(text: str = "") -> dict:
    return {"kind": "feature", "feature": {"title": "Saved searches", "body": f"Let people save a search. {text}"}}


def test_feature_question_count_follows_the_level_and_the_prompt_is_about_a_feature(live):
    seen = _spy(live)
    for level, n in (("quick", 3), ("normal", 6), ("deep", 10)):
        res = live.post(f"{R}/grill/questions", json={"context": _feature(), "level": level})
        assert res.status_code == 200, res.text
        qs = res.json()["questions"]
        assert len(qs) == n and all(2 <= len(q["options"]) <= 5 for q in qs)
    req = seen[0]
    assert "FEATURE" in req.system_prompt and "empty, loading, error, many items" in req.system_prompt
    assert "Saved searches" in req.prompt


def test_feature_research_works(live):
    seen = _spy(live)
    question = {"id": "q1", "text": "Which?", "options": [{"id": "o1", "label": "A"}, {"id": "o2", "label": "B"}]}
    res = live.post(f"{R}/grill/research", json={"context": _feature(), "question": question})
    assert res.status_code == 200, res.text
    assert seen[0].role == "researcher" and "Saved searches" in seen[0].prompt


def _answers() -> list[dict]:
    return [{"question": "Who?", "answer": "Members", "source": "option"}]


def test_feature_finish_returns_a_brief_with_the_ui_flag_and_no_ticket_draft(live):
    res = live.post(f"{R}/grill/finish", json={"context": _feature(), "answers": _answers()})
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["proposal_draft"] is None and out["proposal_graph"] is None
    brief = out["brief"]
    assert brief["has_ui"] is True and brief["summary"] and brief["goals"] and brief["screens"][0]["states"]
    assert out["brief_markdown"].startswith("# Design brief") and "## Out of scope" in out["brief_markdown"]
    assert brief["out_of_scope"] and brief["open_questions"] and brief["data_shown"] and brief["constraints"]


def test_feature_finish_can_say_there_is_no_ui(live):
    res = live.post(f"{R}/grill/finish", json={"context": _feature(), "answers": [], "text": "[fake:no-ui]"})
    assert res.status_code == 200, res.text
    assert res.json()["brief"]["has_ui"] is False


def test_feature_finish_without_a_usable_brief_says_so(live):
    _spy(live, {"summary": "Decided.", "proposal_brief": {"summary": "  "}})
    out = live.post(f"{R}/grill/finish", json={"context": _feature(), "answers": []}).json()
    assert out["brief"] is None and "could not produce a design brief" in out["summary"]
    _spy(live, {"summary": "Decided."})
    assert live.post(f"{R}/grill/finish", json={"context": _feature(), "answers": []}).json()["brief"] is None


def test_feature_finish_redacts_the_brief(live):
    secret = "ghp_" + "b" * 36
    _spy(live, {"summary": "ok", "proposal_brief": {"summary": f"Use {secret}", "goals": [f"g {secret}", ""]}})
    brief = live.post(f"{R}/grill/finish", json={"context": _feature(), "answers": []}).json()["brief"]
    assert secret not in str(brief) and brief["goals"] != []


def test_a_feature_context_needs_its_field_and_no_other(live):
    for ctx in (
        {"kind": "feature"},
        {**_feature(), "draft": {"title": "x"}},
        {"kind": "ticket", "draft": {"title": "x"}, "feature": {"title": "x"}},
    ):
        assert live.post(f"{R}/grill/questions", json={"context": ctx}).status_code == 422
