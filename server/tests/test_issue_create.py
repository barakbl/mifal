"""The board's "New ticket": POST /issues (start / save for later) and the stateless draft chat."""

from __future__ import annotations

import json

import pytest
from api_helpers import R
from test_api_integration import live  # noqa: F401  (fixture)
from engine_stubs import wait_for_sync

from mifal.draft_chat import build_prompt
from mifal.github.fake import FakeGitHub
from mifal.runtime.paths import RuntimePaths
from mifal.schemas import DraftChatMessage, DraftChatRequest
from api_helpers import ctx_of


def _fake(live) -> FakeGitHub:
    return FakeGitHub(state_path=RuntimePaths(ctx_of(live).project).fake_github_state)


def _board(live) -> dict[int, str]:
    board = live.get(f"{R}/workflows/default/board").json()
    return {c["number"]: c["column"] for c in board["cards"]}


def test_save_for_later_lands_in_backlog_claimed_for_its_board(live):
    res = live.post(f"{R}/issues", json={"title": "  Fix   the login  ", "body": "## Summary\nx", "start": False,
                                         "workflow": "default"})
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["started"] is False and out["number"] > 4
    issue = _fake(live).get_issue(out["number"])
    assert issue.title == "Fix the login" and issue.body == "## Summary\nx"
    assert [x for x in issue.labels if x.startswith("mifal:")] == ["mifal:wf:default"]  # claimed, not started
    assert _board(live)[out["number"]] == "backlog"


def test_start_claims_the_issue_and_queues_a_run(live):
    res = live.post(f"{R}/issues", json={"title": "Add dark mode", "start": True, "workflow": "default"})
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["started"] is True and out["workflow"] == "default"
    assert "mifal:wf:default" in _fake(live).labels_of(out["number"])
    assert _board(live)[out["number"]] != "backlog"
    wait_for_sync(lambda: live.get(f"{R}/runs?ticket={out['number']}").json())


def test_start_without_a_workflow_uses_the_first_active_one(live):
    res = live.post(f"{R}/issues", json={"title": "Add dark mode", "start": True})
    assert res.status_code == 200 and res.json()["workflow"] == "default"


@pytest.mark.parametrize("title", ["", "   "])
def test_empty_title_is_rejected(live, title):
    assert live.post(f"{R}/issues", json={"title": title}).status_code in (422,)
    assert not any(c.startswith("create_issue") for c in _fake(live).state.calls)


def test_unknown_workflow_is_404(live):
    assert live.post(f"{R}/issues", json={"title": "x", "workflow": "nope"}).status_code == 404


def test_patch_updates_the_issue_in_place(live):
    created = live.post(f"{R}/issues", json={"title": "Old", "body": "old body", "workflow": "default"}).json()
    n = created["number"]
    count = len(_fake(live).state.issues)
    res = live.patch(f"{R}/issues/{n}", json={"title": "  New   title ", "body": "## Summary\nnew\n"})
    assert res.status_code == 200, res.text
    issue = _fake(live).get_issue(n)
    assert issue.title == "New title" and issue.body == "## Summary\nnew"
    assert len(_fake(live).state.issues) == count
    cards = live.get(f"{R}/workflows/default/board").json()["cards"]
    assert next(c for c in cards if c["number"] == n)["title"] == "New title"


def test_patch_unknown_issue_is_404(live):
    assert live.patch(f"{R}/issues/9999", json={"title": "x"}).status_code == 404


@pytest.mark.parametrize("title", ["", "   "])
def test_patch_empty_title_is_422(live, title):
    assert live.patch(f"{R}/issues/1", json={"title": title}).status_code == 422


def test_patch_without_github_is_409(live):
    runtime = ctx_of(live).runtime
    runtime.ports.github = None
    assert live.patch(f"{R}/issues/1", json={"title": "x"}).status_code == 409


def test_chat_returns_a_proposal_in_fake_mode(live):
    res = live.post(f"{R}/issues/draft/chat", json={"title": "fix teh login", "summary": "it breaks", "messages": []})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["reply"] and body["proposal"]["title"].startswith("fix teh login")
    assert body["proposal"]["acceptance"]


def test_chat_can_say_nothing_needs_changing(live):
    res = live.post(f"{R}/issues/draft/chat", json={
        "title": "Good", "messages": [{"role": "user", "content": "[fake:good] review it"}]})
    assert res.status_code == 200 and res.json()["proposal"] is None


def test_chat_failure_is_a_clean_502(live):
    runtime = ctx_of(live).runtime

    class Boom:
        async def run(self, req, on_trace):
            from mifal.runtime.ports import AgentResult
            return AgentResult(status="error", error="model exploded")

    runtime.ports.agents = Boom()
    res = live.post(f"{R}/issues/draft/chat", json={"title": "x"})
    assert res.status_code == 502 and "model exploded" in res.json()["detail"]


def test_draft_prompt_lists_the_form_and_the_conversation():
    req = DraftChatRequest(title="T", summary="S", acceptance=["a", " "], context="",
                           messages=[DraftChatMessage(role="user", content="hi")])
    prompt = build_prompt(req)
    assert "Title: T" in prompt and "- [ ] a" in prompt and "Person: hi" in prompt
    assert json.dumps(prompt)  # plain text


def _lagging_sync(live, monkeypatch) -> None:
    """GitHub's list lags behind a create: the sync right after it does not see the new issue."""
    async def no_sync(*_a, **_k):
        return None

    monkeypatch.setattr(ctx_of(live).runtime, "sync_now", no_sync)


def test_a_create_is_placed_even_when_the_sync_does_not_see_the_new_issue_yet(live, monkeypatch):
    _lagging_sync(live, monkeypatch)
    before = len(_fake(live).state.issues)
    res = live.post(f"{R}/issues", json={"title": "Lagging list", "start": False, "workflow": "default"})
    assert res.status_code == 200, res.text
    n = res.json()["number"]
    assert len(_fake(live).state.issues) == before + 1  # one issue, no duplicate
    assert _board(live)[n] == "backlog"


def test_a_create_that_cannot_be_placed_says_the_issue_exists(live, monkeypatch):
    from mifal import triage as triage_mod

    async def refuse(*_a, **_k):
        raise triage_mod.TriageError(404, "not a ticket to triage", "not_found")

    monkeypatch.setattr(triage_mod, "triage_one", refuse)
    before = len(_fake(live).state.issues)
    res = live.post(f"{R}/issues", json={"title": "Not placed", "start": False, "workflow": "default"})
    assert res.status_code == 404
    body = res.json()
    assert body["reason"] == "created_not_placed" and body["board"] == "default"
    assert body["number"] > 4 and body["url"] and f"#{body['number']}" in body["detail"]
    assert len(_fake(live).state.issues) == before + 1
