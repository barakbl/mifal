"""Issue #593: the deployment-agent: read-only analysis tasks and a chat about one pending deployment, run with the fake
agent. The diff is built by git, not by the model."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from api_helpers import R, add_issue, app_client, ctx_of
from cli_helpers import make_git_repo, sh

from mifal.config import load_project
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.ports import AgentResult


class Recorder:
    """The fake agent runner, keeping every request."""

    def __init__(self, inner, result: AgentResult | None = None):
        self.inner, self.requests, self.result = inner, [], result

    async def run(self, req, on_trace):
        self.requests.append(req)
        return self.result if self.result is not None else await self.inner.run(req, on_trace)


@pytest.fixture
def repo(tmp_path: Path, web_dist: Path):
    root = make_git_repo(tmp_path / "repo")
    with app_client(load_project(root), web_dist) as c:
        assert c.get(f"{R}/deploy").status_code == 200  # baseline
        ctx = ctx_of(c)
        rec = Recorder(FakeAgentRunner())
        ctx.runtime.ports.agents = rec  # type: ignore[union-attr]
        c.rec = rec  # type: ignore[attr-defined]
        yield c


def commit(root: Path, subject: str, files: dict[str, str]) -> str:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    sh("git", "add", "-A", cwd=root)
    sh("git", "commit", "-m", subject, cwd=root)
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout.strip()


def two_commits(repo):
    root = ctx_of(repo).project.root
    add_issue(ctx_of(repo).engine, 6, title="Add invoices")
    a = commit(root, "mifal(#6): add invoices (#60)", {"app.py": "print(1)\n", "migrations/001.sql": "create table t(x int);\n"})
    b = commit(root, "tidy (#61)", {"app.py": "print(2)\n"})
    return a, b


def ask(repo, sha, task, **extra):
    return repo.post(f"{R}/deploy/agent", json={"sha": sha, "task": task, **extra})


def test_the_diff_is_built_by_git_and_does_not_run_the_agent(repo):
    a, b = two_commits(repo)
    r = ask(repo, b, "diff")
    assert r.status_code == 200, r.text
    body = r.json()
    assert {f["path"] for f in body["files"]} == {"app.py", "migrations/001.sql"}
    assert "+print(2)" in body["patch"] and "create table t" in body["patch"] and body["truncated"] is False
    assert repo.rec.requests == []  # no agent run for the diff
    # picking the older commit: only its changes
    assert "+print(2)" not in ask(repo, a, "diff").json()["patch"]


def test_the_diff_is_capped(repo, monkeypatch):
    from mifal import deployment_agent as da

    monkeypatch.setattr(da, "PATCH_CAP", 20)
    _, b = two_commits(repo)
    body = ask(repo, b, "diff").json()
    assert body["truncated"] is True and len(body["patch"]) <= 20


def test_summary_risk_rollback_and_monitor_tasks(repo):
    a, b = two_commits(repo)
    summary = ask(repo, b, "summary").json()
    assert summary["summary"] == {"features": ["Fake feature"], "fixes": ["Fake fix"]}

    risk = ask(repo, b, "risk").json()
    # the fixed rule for the migration stays, and the agent's risk on the newest commit (the fake picks the first one) is added
    sources = {(r["sha"], r["source"]) for r in risk["risks"]}
    assert (a, "rule") in sources and (b, "agent") in sources
    assert risk["overall_risk"] == "high" and all(r["mitigation"] for r in risk["risks"])

    assert ask(repo, b, "rollback").json()["rollback_gaps"] == ["Fake: no database backup is mentioned"]
    assert ask(repo, b, "monitor").json()["monitor"][0].startswith("Fake: error rate")


def test_the_brief_holds_the_commits_and_the_agent_is_read_only(repo):
    a, b = two_commits(repo)
    assert ask(repo, b, "risk", exclude=[a]).status_code == 200
    req = repo.rec.requests[0]
    assert f"commit {a}" in req.prompt and f"commit {b}" in req.prompt and "migrations/001.sql" in req.prompt
    assert "[switched off by the person]" in req.prompt.split(f"commit {a}")[1].splitlines()[0]
    assert "[ticket #6]" in req.prompt and req.node_name == "Deployment agent" and req.role == "orchestrator"
    names = {getattr(t, "name", t) for t in req.tools}
    assert not names & {"Write", "Edit", "Bash", "NotebookEdit"}, names


def test_a_sha_the_agent_makes_up_is_dropped(repo):
    a, b = two_commits(repo)
    repo.rec.result = AgentResult(status="ok", structured={
        "reply": "r", "overall_risk": "low",
        "risky": [{"sha": "f" * 40, "why": "invented", "level": "high"}, {"sha": a[:10], "why": "real", "level": "weird"}],
    })
    risks = [r for r in ask(repo, b, "risk").json()["risks"] if r["source"] == "agent"]
    assert [(r["sha"], r["why"], r["level"]) for r in risks] == [(a, "real", "medium")]


def test_chat_answers_about_the_deployment(repo):
    a, b = two_commits(repo)
    r = repo.post(f"{R}/deploy/chat", json={"sha": b, "messages": [{"role": "user", "content": "is this safe?"}]})
    assert r.status_code == 200, r.text
    assert r.json()["reply"] == "Fake deployment agent: chat."
    assert "Person: is this safe?" in repo.rec.requests[0].prompt
    assert repo.post(f"{R}/deploy/chat", json={"sha": b, "messages": []}).status_code == 422


def test_a_failed_agent_run_is_a_502_and_an_unknown_commit_a_422(repo):
    a, b = two_commits(repo)
    repo.rec.result = AgentResult(status="error", error="out of budget")
    r = ask(repo, b, "summary")
    assert r.status_code == 502 and "out of budget" in r.text
    assert ask(repo, "a" * 40, "summary").status_code == 422
    assert repo.post(f"{R}/deploy/chat", json={"sha": "a" * 40, "messages": [{"role": "user", "content": "hi"}]}).status_code == 422
