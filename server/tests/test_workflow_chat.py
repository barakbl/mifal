"""The workflow editor's stateless chat: POST /workflows/{id}/chat."""

from __future__ import annotations

from api_helpers import R, ctx_of
from test_api_integration import live  # noqa: F401  (fixture)

from mifal.schemas import DraftChatMessage, WorkflowChatRequest
from mifal.workflow_chat import build_prompt
from mifal.workflows import empty_graph


def _graph() -> dict:
    return empty_graph().model_dump(mode="json")


def test_chat_returns_a_valid_proposal_in_fake_mode(live):
    res = live.post(f"{R}/workflows/default/chat", json={"graph": _graph(), "messages": []})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["reply"]
    names = [n["name"] for n in body["proposal"]["nodes"]]
    assert "Done (reviewed)" in names
    assert len(body["proposal"]["edges"]) == 1


def test_chat_can_give_advice_only(live):
    res = live.post(f"{R}/workflows/default/chat", json={
        "graph": _graph(), "messages": [{"role": "user", "content": "[fake:good] any tips?"}]})
    assert res.status_code == 200 and res.json()["proposal"] is None


def test_invalid_proposal_is_dropped_but_the_reply_is_kept(live):
    res = live.post(f"{R}/workflows/default/chat", json={
        "graph": _graph(), "messages": [{"role": "user", "content": "[fake:bad] edit it"}]})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["proposal"] is None and "could not produce a valid edit" in body["reply"]


def test_unknown_workflow_is_404(live):
    assert live.post(f"{R}/workflows/nope/chat", json={"graph": _graph()}).status_code == 404


def test_agent_failure_is_a_clean_502(live):
    class Boom:
        async def run(self, req, on_trace):
            from mifal.runtime.ports import AgentResult
            return AgentResult(status="error", error="model exploded")

    ctx_of(live).runtime.ports.agents = Boom()
    res = live.post(f"{R}/workflows/default/chat", json={"graph": _graph()})
    assert res.status_code == 502 and "model exploded" in res.json()["detail"]


def test_prompt_has_the_graph_the_names_and_the_conversation():
    req = WorkflowChatRequest(graph=empty_graph(), messages=[DraftChatMessage(role="user", content="hi")])
    prompt = build_prompt(req, ["agent-coder.md"], ["lint"])
    assert "n_start" in prompt and "agent-coder.md" in prompt and "lint" in prompt and "Person: hi" in prompt


def test_proposal_with_an_unknown_agent_is_dropped():
    from mifal.workflow_chat import _usable_proposal

    g = empty_graph().model_dump(mode="json")
    g["nodes"].append({"id": "a1", "type": "agent", "name": "Ghost", "agent": "ghost.md", "position": {"x": 0, "y": 200}})
    g["edges"].append({"id": "e9", "source": g["nodes"][0]["id"], "target": "a1", "outcome": "done"})
    assert _usable_proposal(g, None, {"agent-coder.md"}, None) is None


def test_oversized_graph_is_rejected(live):
    g = _graph()
    g["nodes"] = g["nodes"] + [{**g["nodes"][0], "id": f"n{i}", "name": f"n{i}"} for i in range(201)]
    assert live.post(f"{R}/workflows/default/chat", json={"graph": g, "messages": []}).status_code == 422
