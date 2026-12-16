"""The run page's chat: the orchestrator explains a run and proposes actions (docs/run-chat.md)."""

from __future__ import annotations

import pytest
from api_helpers import R, app_client, ctx_of, step, write_run
from cli_helpers import make_git_repo

from mifal.config import load_project
from mifal.run_chat import MAX_ROUNDS, build_state
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.ports import AgentResult, FakeGitHubState, GhIssueDetail
from mifal.schemas import RunChatMessage, RunChatRequest, RunError


@pytest.fixture
def live(tmp_path, web_dist, monkeypatch):
    """A frozen app (no hub or runtime loop): these tests hand-write runs, so nothing may move them (docs/flaky-tests.md)."""
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.setenv("MIFAL_RUNTIME", "1")
    root = make_git_repo(tmp_path / "repo", origin=True)
    with app_client(load_project(root), web_dist) as c:
        ctx = ctx_of(c)
        state = FakeGitHubState(issues=[
            GhIssueDetail(number=3, title="Add a thing", body="please", url="https://github.com/acme/widgets/issues/3", labels=["mifal:wf:default"]),
            GhIssueDetail(number=4, title="Another", body="", url="https://github.com/acme/widgets/issues/4", labels=["mifal:wf:default"]),
        ])
        path = RuntimePaths(ctx.project).fake_github_state
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(state.model_dump_json())
        assert c.put(f"{R}/workflows/default/active", json={"version": 1}).status_code == 200
        yield c


def _failed_run(live, ticket="3", seq=1, status="failed"):
    ctx = ctx_of(live)
    steps = [
        step(1, "plan", "Planner", role="planner"),
        step(2, "code", "Coder", status="failed", error=RunError(reason="step_error", message="pytest exploded", step="02-coder")),
    ]
    paths = RuntimePaths(ctx.project)
    sdir = paths.step_dir(ticket, seq, steps[1].id)
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / "output.md").write_text("E   AssertionError: totally broken", encoding="utf-8")
    return write_run(
        ctx.project, ctx.engine, ticket, seq, status=status, steps=steps,
        error=RunError(reason="step_error", message="pytest exploded", step="02-coder"),
    )


def _chat(live, text, ticket="3", seq=1):
    return live.post(f"{R}/runs/{ticket}/{seq}/chat", json={"messages": [{"role": "user", "content": text}]})


class Recorder:
    """Wraps the fake agent runner and keeps every request."""

    def __init__(self, inner):
        self.inner, self.requests = inner, []

    async def run(self, req, on_trace):
        self.requests.append(req)
        return await self.inner.run(req, on_trace)


def _record(live) -> Recorder:
    rt = ctx_of(live).runtime
    rec = Recorder(rt.ports.agents)
    rt.ports.agents = rec
    return rec


def test_answers_from_the_run_state(live):
    _failed_run(live)
    rec = _record(live)
    res = _chat(live, "what failed?")
    assert res.status_code == 200, res.text
    assert "failed" in res.json()["reply"] and res.json()["actions"] == []
    req = rec.requests[0]
    assert req.role == "orchestrator" and "pytest exploded" in req.prompt and "totally broken" in req.prompt
    assert req.output_schema and "Bash" not in req.tools and "Write" not in req.tools


def test_proposes_a_retry_for_a_failed_latest_run(live):
    _failed_run(live)
    res = _chat(live, "[fake:retry] please retry")
    assert res.json()["actions"] == [{"type": "retry", "mode": "resume", "from_seq": None}]


@pytest.mark.parametrize("status", ["running", "succeeded"])
def test_retry_is_dropped_when_the_run_cannot_be_retried(live, status):
    _failed_run(live, status=status)
    res = _chat(live, "[fake:retry]")
    assert res.status_code == 200 and res.json()["actions"] == []


def test_retry_is_dropped_for_an_older_run(live):
    _failed_run(live, seq=1)
    _failed_run(live, seq=2)
    assert _chat(live, "[fake:retry]", seq=1).json()["actions"] == []
    assert len(_chat(live, "[fake:retry]", seq=2).json()["actions"]) == 1


def test_proposes_a_research_ticket(live):
    _failed_run(live)
    actions = _chat(live, "[fake:ticket] open one").json()["actions"]
    assert actions == [{"type": "open_ticket", "title": "Research: Why does this keep failing", "body": "Please investigate."}]


def test_calls_another_agent_and_uses_its_answer(live):
    _failed_run(live)
    rec = _record(live)
    res = _chat(live, "[fake:delegate] dig in")
    assert res.status_code == 200, res.text
    assert "researcher says" in res.json()["reply"] and "Fake research answer" in res.json()["reply"]
    assert [r.role for r in rec.requests] == ["orchestrator", "researcher", "orchestrator"]
    sub = rec.requests[1]
    assert sub.tools and not {"Edit", "Write", "Bash"} & set(sub.tools)  # read-only, cannot change anything


def test_delegation_is_capped(live):
    _failed_run(live)
    rec = _record(live)
    res = _chat(live, "[fake:calls]")
    assert res.status_code == 200, res.text
    assert [r.role for r in rec.requests].count("orchestrator") == MAX_ROUNDS + 1
    assert [r.role for r in rec.requests].count("researcher") == MAX_ROUNDS


def test_an_agent_outside_the_whitelist_is_refused(live):
    _failed_run(live)
    res = _chat(live, "[fake:badagent]")
    assert res.status_code == 502 and "could not be read" in res.json()["detail"]


def test_unknown_run_is_404_and_explore_is_422(live):
    assert _chat(live, "hi", ticket="99").status_code == 404
    ctx = ctx_of(live)
    write_run(ctx.project, ctx.engine, "explore", 1, status="failed", kind="explore")
    assert _chat(live, "hi", ticket="explore").status_code == 422


def test_needs_a_message(live):
    _failed_run(live)
    assert live.post(f"{R}/runs/3/1/chat", json={"messages": []}).status_code == 422


def test_failure_is_a_clean_502(live):
    _failed_run(live)

    class Boom:
        async def run(self, req, on_trace):
            return AgentResult(status="error", error="model exploded")

    ctx_of(live).runtime.ports.agents = Boom()
    res = _chat(live, "hi")
    assert res.status_code == 502 and "model exploded" in res.json()["detail"]


def test_state_lists_steps_and_failure_output(live):
    record = _failed_run(live)
    state = build_state(record, RuntimePaths(ctx_of(live).project), [])
    assert "02-coder" in state and "pytest exploded" in state and "totally broken" in state
    req = RunChatRequest(messages=[RunChatMessage(role="user", content="x")])
    assert req.messages[0].content == "x"
