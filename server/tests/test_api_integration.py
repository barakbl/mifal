"""The HTTP API on top of the real engine (fake GitHub + fake agents, real git repo with a bare origin)."""

from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from mifal.app import create_app
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.ports import FakeGitHubState, GhIssueDetail
from mifal.config import Project
from test_cli_run_once import repo_project  # noqa: F401  (fixture)


@pytest.fixture
def live(repo_project: Project, web_dist, monkeypatch):  # noqa: F811
    monkeypatch.setenv("MIFAL_RUNTIME", "1")
    monkeypatch.setenv("MIFAL_POLL_INTERVAL_S", "5")
    state = FakeGitHubState(issues=[
        GhIssueDetail(number=3, title="Add a thing", body="please", url="https://github.com/acme/widgets/issues/3", labels=[]),
        GhIssueDetail(number=4, title="Another", body="", url="https://github.com/acme/widgets/issues/4", labels=[]),
    ])
    path = RuntimePaths(repo_project).fake_github_state
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(state.model_dump_json())
    with TestClient(create_app(repo_project.root, web_dist=web_dist)) as c:
        yield c


def wait_for(fn, timeout: float = 30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = fn()
        if value:
            return value
        time.sleep(0.1)
    raise AssertionError("timed out")


def test_board_move_run_and_views(live: TestClient):
    status = live.post("/api/sync").json()
    assert status["state"] == "running" and status["active_factory"] == "default"
    board = live.get("/api/board").json()
    assert [c["id"] for c in board["columns"]][:3] == ["backlog", "ready", "node:n_plan"]
    assert {c["number"]: c["column"] for c in board["cards"]} == {3: "backlog", 4: "backlog"}

    moved = live.post("/api/issues/3/move", json={"to": "ready"})
    assert moved.status_code == 200
    live.post("/api/sync")
    wait_for(lambda: any(r["status"] == "succeeded" for r in live.get("/api/runs?ticket=3").json()))

    board = live.get("/api/board").json()
    card = next(c for c in board["cards"] if c["number"] == 3)
    assert card["column"] == "done" and card["run"]["pr"]["number"]
    assert next(c for c in board["cards"] if c["number"] == 4)["column"] == "backlog"

    run = live.get("/api/runs/3/1").json()
    assert run["record"]["status"] == "succeeded" and run["factory"]["name"] == "default"
    assert run["columns"][-1]["title"] == "All reviews · 4"
    steps = {s["node_name"]: s for s in run["record"]["steps"]}
    planner = live.get(f"/api/runs/3/1/steps/{steps['Planner']['id']}").json()
    assert planner["output"] and planner["trace_lines"] > 0
    page = live.get(f"/api/runs/3/1/steps/{steps['Planner']['id']}/trace").json()
    assert page["done"] is True and len(page["entries"]) == planner["trace_lines"]
    coder = live.get(f"/api/runs/3/1/steps/{steps['Coder']['id']}").json()
    assert coder["diff_files"] and coder["diff_files"][0]["path"] == "MIFAL_FAKE.md"
    patch = live.get(f"/api/runs/3/1/steps/{steps['Coder']['id']}/files/diff.patch")
    assert patch.status_code == 200 and "MIFAL_FAKE.md" in patch.text
    assert live.get(f"/api/runs/3/1/steps/{steps['Run tests']['id']}").json()["result"]["status"] == "pass"
    review = live.get(f"/api/runs/3/1/steps/{steps['Code review']['id']}").json()
    assert review["verdict"]["verdict"] == "approve"
    assert {e["type"] for e in live.get("/api/runs/3/1/events").json()} >= {"run.created", "run.finished", "pr.opened"}

    issue = live.get("/api/issues/3").json()
    assert issue["title"] == "Add a thing" and [r["status"] for r in issue["runs"]] == ["succeeded"]


def test_pause_resume_and_unknowns(live: TestClient):
    assert live.post("/api/runtime/pause").json()["state"] == "paused"
    assert live.post("/api/runtime/resume").json()["state"] == "running"
    assert live.post("/api/issues/99/cancel").status_code == 404
    missing = live.post("/api/issues/99/move", json={"to": "ready"})
    assert missing.status_code == 502 and "404" in missing.json()["detail"]  # GitHub's answer, passed through
    assert live.get("/api/doctor").json()["checks"][0]["id"] == "git"
