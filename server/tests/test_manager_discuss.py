"""Discuss on a manager item (#416, docs/manager.md): the run chat with the analysis, options and events of the problem,
and its proposed actions applied like a click on an option."""

from __future__ import annotations

import pytest
from manager_helpers import patch_action
from test_manager_agent import events, switch_on, waiting
from test_manager_detect import Clock, ctx  # noqa: F401  (fixture)
from test_manager_learning import REPO, options, raw_entries
from test_run_chat import Recorder

from mifal.runtime import librarian
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.manager import store
from mifal.settings import load_repo_settings, save_repo_settings

URL = "/api/repos/test/manager/problems"


@pytest.fixture
def dctx(ctx, monkeypatch):
    ctx.runtime.manager_clock = Clock()
    monkeypatch.setattr(librarian, "repo_name", lambda env: REPO)
    monkeypatch.setattr(librarian, "schedule", lambda env, repo=None, mode="ingest": None)
    ctx.recorder = Recorder(FakeAgentRunner())  # never the real agent
    ctx.runtime.ports.agents = ctx.recorder
    switch_on(ctx.project)
    return ctx


def chat(client, key: str, text: str):
    return client.post(f"{URL}/{key}/chat", json={"messages": [{"role": "user", "content": text}]})


def test_the_chat_opens_with_the_analysis_options_and_events_loaded(client, dctx):
    key = waiting(dctx, key="p1", ticket=7, options=options())
    store.add_event(dctx.engine, "detected", "The run of #7 failed on a timeout", at=dctx.runtime.manager_clock(),
                    problem_key=key, ticket=7)
    rec = dctx.recorder
    got = chat(client, key, "why is it stuck?")
    assert got.status_code == 200, got.text
    req = rec.requests[0]
    assert req.role == "orchestrator"
    assert "The run stopped on a timeout in the tests" in req.prompt  # the analysis
    assert "`resume` Resume the run (recommended)" in req.prompt and "`answer` Answer" in req.prompt  # the options
    assert "The run of #7 failed on a timeout" in req.prompt  # the events
    assert "why is it stuck?" in req.prompt and "`resume`" in req.system_prompt  # the catalog
    assert chat(client, "nope", "hi").status_code == 404


def test_proposed_actions_follow_the_catalog_and_the_levels(client, dctx):
    key = waiting(dctx, key="p2", ticket=7, options=options())
    got = chat(client, key, "[fake:act] resume it").json()
    assert [(a["type"], a["action"]) for a in got["actions"]] == [("manager_action", "resume")]  # unknown and invalid dropped
    switch_on(dctx.project, levels={"resume": "off"})
    assert chat(client, key, "[fake:act] resume it").json()["actions"] == []


def test_an_action_applied_from_the_chat_is_an_owner_choice(client, dctx, monkeypatch):
    async def resume(c, row, params, label):
        return "Resumed #7."

    patch_action(monkeypatch, "resume", resume)
    key = waiting(dctx, key="p3", ticket=7, options=options())
    got = client.post(f"{URL}/{key}/act", json={"action": "resume", "params": {}, "label": "Resume the run"})
    assert got.status_code == 200 and got.json()["message"] == "Resumed #7."
    choice = events(dctx.engine, "owner_choice", key)[-1]
    data = store.data_of(choice)
    assert data["source"] == "chat" and data["action"] == "resume" and data["kind"] == "run_failed"
    assert store.get_problem(dctx.engine, key).state == "handling"
    assert any("from the chat" in e for e in raw_entries())  # the brain learns from it too
    assert client.post(f"{URL}/{key}/act", json={"action": "resume"}).status_code == 200  # still being handled: allowed


def test_the_act_endpoint_refuses_an_off_action_and_a_settled_problem(client, dctx, monkeypatch):
    async def resume(c, row, params, label):
        return "Resumed."

    patch_action(monkeypatch, "resume", resume)
    key = waiting(dctx, key="p4", ticket=7, options=options())
    switch_on(dctx.project, levels={"resume": "off"})
    assert client.post(f"{URL}/{key}/act", json={"action": "resume"}).status_code == 409
    assert not events(dctx.engine, "owner_choice", key)
    switch_on(dctx.project)
    assert client.post(f"{URL}/nope/act", json={"action": "resume"}).status_code == 404
    assert client.post(f"{URL}/{key}/act", json={"action": "nonsense"}).status_code == 422
    store.set_state(dctx.engine, key, "resolved")
    assert client.post(f"{URL}/{key}/act", json={"action": "resume"}).status_code == 409
