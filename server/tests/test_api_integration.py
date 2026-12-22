"""The HTTP API on top of the real engine (fake GitHub + fake agents, real git repo with a bare origin)."""

from __future__ import annotations

import pytest
from api_helpers import R, app_client, ctx_of, engine_loops
from cli_helpers import make_git_repo
from engine_stubs import wait_for_sync
from fastapi.testclient import TestClient

from mifal.config import load_project
from mifal.runtime.engine import LOOPS
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.ports import FakeGitHubState, GhIssueDetail


@pytest.fixture
def live(request, tmp_path, web_dist, monkeypatch):
    """The real app and engine, standing still: no background loop runs, so only the test moves anything. A test that
    needs one names it, `@pytest.mark.engine("scheduler")` (docs/flaky-tests.md, "A still engine")."""
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.setenv("MIFAL_RUNTIME", "1")
    project = load_project(make_git_repo(tmp_path / "repo", origin=True))
    state = FakeGitHubState(issues=[
        GhIssueDetail(number=3, title="Add a thing", body="please", url="https://github.com/acme/widgets/issues/3", labels=["mifal:wf:default"]),
        GhIssueDetail(number=4, title="Another", body="", url="https://github.com/acme/widgets/issues/4", labels=["mifal:wf:default"]),
    ])
    path = RuntimePaths(project).fake_github_state  # before the app starts: an engine with a loop reads it at once
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(state.model_dump_json())
    with app_client(project, web_dist, loops=engine_loops(request)) as c:
        assert c.put(f"{R}/workflows/default/active", json={"version": 1}).status_code == 200
        yield c


@pytest.mark.engine("scheduler")
def test_board_move_run_and_views(live: TestClient):
    status = live.post(f"{R}/sync").json()
    assert status["state"] == "running" and status["active_workflows"] == ["default"]
    # the sync loads the issues in the background: wait for them, a busy machine answers the board first
    # a sync asked before the engine finished starting is dropped, so ask again on every poll
    def loaded():
        b = live.get(f"{R}/workflows/default/board").json()
        if {c["number"] for c in b["cards"]} >= {3, 4}:
            return b
        live.post(f"{R}/sync")
        return None

    board = wait_for_sync(
        loaded,
        describe=lambda: f"board={live.get(f'{R}/workflows/default/board').json()}",
    )
    assert [c["id"] for c in board["columns"]][:3] == ["backlog", "ready", "node:n_plan"]
    assert {c["number"]: c["column"] for c in board["cards"]} == {3: "backlog", 4: "backlog"}

    moved = live.post(f"{R}/issues/3/move", json={"to": "ready", "workflow": "default"})
    assert moved.status_code == 200
    live.post(f"{R}/sync")

    # the run row, the board card, the PR and the events are written by the engine at different moments:
    # wait until all of them show the finished run, then read them
    def settled():
        live.post(f"{R}/sync")  # a sync asked while another ran or before the move landed is dropped: ask on every poll
        if not any(r["status"] == "succeeded" for r in live.get(f"{R}/runs?ticket=3").json()):
            return None
        board = live.get(f"{R}/workflows/default/board").json()
        card = next((c for c in board["cards"] if c["number"] == 3), None)
        if not card or card["column"] != "done" or not (card.get("run") or {}).get("pr"):
            return None
        types = {e["type"] for e in live.get(f"{R}/runs/3/1/events").json()}
        return board if {"run.finished", "pr.opened"} <= types else None

    def describe():
        card = next((c for c in live.get(f"{R}/workflows/default/board").json()["cards"] if c["number"] == 3), None)
        return f"runs={live.get(f'{R}/runs?ticket=3').json()} card={card}"

    board = wait_for_sync(settled, describe=describe)
    card = next(c for c in board["cards"] if c["number"] == 3)
    assert card["column"] == "done" and card["run"]["pr"]["number"]
    assert next(c for c in board["cards"] if c["number"] == 4)["column"] == "backlog"

    run = live.get(f"{R}/runs/3/1").json()
    assert run["record"]["status"] == "succeeded" and run["record"]["workflow_id"] == "default" and run["record"]["workflow_version"] == 1
    assert run["columns"][-1]["title"] == "All reviews · 7"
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


@pytest.mark.engine(*LOOPS)
def test_a_server_with_every_loop_running_takes_a_ticket_to_done_by_itself(live: TestClient):
    """The one test on the whole moving engine: nobody asks for a sync, a run or a tick. It asserts only the end, because
    when each loop acts is nobody's business (every other test runs on a still engine)."""
    rt = ctx_of(live).runtime
    fake = rt.ports.github
    number = fake.add_issue("By itself", body="please", labels=("mifal:wf:default", "mifal:ready")).number
    rt.poll_delay = lambda settings=None: 0.2  # the loops' own pace is 30-60 s
    rt.merge_delay = lambda settings=None: 0.2
    rt.note_activity("a new issue on GitHub")

    def runs():
        return live.get(f"{R}/runs?ticket={number}").json()

    wait_for_sync(lambda: any(r["status"] == "succeeded" for r in runs()), timeout=60, describe=lambda: f"runs={runs()}")
    assert [r["status"] for r in runs()] == ["succeeded"]
    assert [p.state for p in fake.list_prs(state="all") if p.head == f"mifal/issue-{number}"] == ["open"]


def test_pause_resume_and_unknowns(live: TestClient):
    assert live.post(f"{R}/runtime/pause").json()["state"] == "paused"
    assert live.post(f"{R}/runtime/resume").json()["state"] == "running"
    assert live.post(f"{R}/issues/99/cancel").status_code == 404
    missing = live.post(f"{R}/issues/99/move", json={"to": "ready", "workflow": "default"})
    assert missing.status_code == 502 and "404" in missing.json()["detail"]  # GitHub's answer, passed through
    assert live.get(f"{R}/doctor").json()["checks"][0]["id"] == "git"
