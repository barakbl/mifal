"""The HTTP API on top of the real engine (fake GitHub + fake agents, real git repo with a bare origin)."""

from __future__ import annotations

import time

import pytest
from api_helpers import R, app_client, ctx_of
from cli_helpers import make_git_repo
from fastapi.testclient import TestClient

from mifal.config import load_project
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.ports import FakeGitHubState, GhIssueDetail


@pytest.fixture
def live(tmp_path, web_dist, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.setenv("MIFAL_RUNTIME", "1")
    monkeypatch.setenv("MIFAL_POLL_INTERVAL_S", "5")
    root = make_git_repo(tmp_path / "repo", origin=True)
    with app_client(load_project(root), web_dist, background=True) as c:
        ctx = ctx_of(c)
        state = FakeGitHubState(issues=[
            GhIssueDetail(number=3, title="Add a thing", body="please", url="https://github.com/acme/widgets/issues/3", labels=[]),
            GhIssueDetail(number=4, title="Another", body="", url="https://github.com/acme/widgets/issues/4", labels=[]),
        ])
        path = RuntimePaths(ctx.project).fake_github_state
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(state.model_dump_json())
        assert c.put(f"{R}/workflows/default/active", json={"version": 1}).status_code == 200
        yield c


def wait_for(fn, timeout: float = 30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = fn()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError("timed out")


def test_board_move_run_and_views(live: TestClient):
    status = live.post(f"{R}/sync").json()
    assert status["state"] == "running" and status["active_workflows"] == ["default"]
    board = live.get(f"{R}/workflows/default/board").json()
    assert [c["id"] for c in board["columns"]][:3] == ["backlog", "ready", "node:n_plan"]
    assert {c["number"]: c["column"] for c in board["cards"]} == {3: "backlog", 4: "backlog"}

    moved = live.post(f"{R}/issues/3/move", json={"to": "ready", "workflow": "default"})
    assert moved.status_code == 200
    live.post(f"{R}/sync")
    wait_for(lambda: any(r["status"] == "succeeded" for r in live.get(f"{R}/runs?ticket=3").json()))

    board = live.get(f"{R}/workflows/default/board").json()
    card = next(c for c in board["cards"] if c["number"] == 3)
    assert card["column"] == "done" and card["run"]["pr"]["number"]
    assert next(c for c in board["cards"] if c["number"] == 4)["column"] == "backlog"

    run = live.get(f"{R}/runs/3/1").json()
    assert run["record"]["status"] == "succeeded" and run["record"]["workflow_id"] == "default" and run["record"]["workflow_version"] == 1
    assert run["columns"][-1]["title"] == "All reviews · 6"
    steps = {s["node_name"]: s for s in run["record"]["steps"]}
    planner = live.get(f"{R}/runs/3/1/steps/{steps['Planner']['id']}").json()
    assert planner["output"] and planner["trace_lines"] > 0
    page = live.get(f"{R}/runs/3/1/steps/{steps['Planner']['id']}/trace").json()
    assert page["done"] is True and len(page["entries"]) == planner["trace_lines"]
    coder = live.get(f"{R}/runs/3/1/steps/{steps['Coder']['id']}").json()
    assert coder["diff_files"] and coder["diff_files"][0]["path"] == "MIFAL_FAKE.md"
    patch = live.get(f"{R}/runs/3/1/steps/{steps['Coder']['id']}/files/diff.patch")
    assert patch.status_code == 200 and "MIFAL_FAKE.md" in patch.text
    assert live.get(f"{R}/runs/3/1/steps/{steps['Run tests']['id']}").json()["result"]["status"] == "pass"
    review = live.get(f"{R}/runs/3/1/steps/{steps['Code review']['id']}").json()
    assert review["verdict"]["verdict"] == "approve"
    assert {e["type"] for e in live.get(f"{R}/runs/3/1/events").json()} >= {"run.created", "run.finished", "pr.opened"}

    issue = live.get(f"{R}/issues/3").json()
    assert issue["title"] == "Add a thing" and [r["status"] for r in issue["runs"]] == ["succeeded"]


def test_pause_resume_and_unknowns(live: TestClient):
    assert live.post(f"{R}/runtime/pause").json()["state"] == "paused"
    assert live.post(f"{R}/runtime/resume").json()["state"] == "running"
    assert live.post(f"{R}/issues/99/cancel").status_code == 404
    missing = live.post(f"{R}/issues/99/move", json={"to": "ready", "workflow": "default"})
    assert missing.status_code == 502 and "404" in missing.json()["detail"]  # GitHub's answer, passed through
    assert live.get(f"{R}/doctor").json()["checks"][0]["id"] == "git"
