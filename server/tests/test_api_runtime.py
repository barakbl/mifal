"""Phase 2 HTTP API against a stub engine (real run files, real SQLite)."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from typing import Any

import pytest
import yaml
from api_helpers import (
    R,
    StubRuntime,
    add_issue,
    app_client,
    ctx_of,
    save_workflow,
    step,
    stub_factory,
    write_run,
)
from conftest import minimal_graph, wf_body
from engine_stubs import wait_for_sync

from sqlmodel import Session
from timing import limit

from mifal.config import Project
from mifal.db import IssueRow
from mifal.runtime.engine import MoveRefused
from mifal.runtime.paths import RuntimePaths
from mifal.schemas import ActivationError, WorkflowGraph
from mifal.workflows import WorkflowStore


@pytest.fixture
def stub() -> list[StubRuntime]:
    return []


@pytest.fixture
def api(project: Project, web_dist, stub):
    with app_client(project, web_dist, runtime_factory=stub_factory(stub)) as c:
        yield c


@pytest.fixture
def rt(api, stub) -> StubRuntime:
    return stub[0]


@pytest.fixture
def engine(api):
    return ctx_of(api).engine


def write_step_files(project: Project, ticket: str, seq: int, step_id: str, **files: str) -> None:
    d = RuntimePaths(project).step_dir(ticket, seq, step_id)
    for name, content in files.items():
        p = d / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")


# -- lifecycle -----------------------------------------------------------------------------------


def test_lifespan_starts_and_stops_runtime(project, web_dist, stub):
    with app_client(project, web_dist, runtime_factory=stub_factory(stub)):
        assert stub[0].started and not stub[0].stopped
    assert stub[0].stopped


def test_a_board_read_and_an_api_write_wake_the_repo_but_other_reads_do_not(api, stub):
    rt = stub[0]
    api.get(f"{R}/runtime")
    assert rt.activity == []
    api.get(f"{R}/workflows/default/board")
    assert rt.activity == ["board"]
    api.post(f"{R}/runtime/pause")
    assert rt.activity == ["board", "api"]


def test_runtime_disabled_answers_503_but_phase1_works(project, web_dist):
    with app_client(project, web_dist, start_runtime=False) as c:
        assert c.get("/api/health").status_code == 200
        r = c.get(f"{R}/workflows/default/board")
        assert r.status_code == 503 and r.json() == {"detail": "the runtime is disabled"}
        assert c.get(f"{R}/settings").status_code == 200
        assert c.get(f"{R}/doctor").status_code == 200


def test_health_says_where_the_server_code_comes_from(project, web_dist):
    """#1485: the harness asks the app it started which code it runs."""
    import mifal
    from pathlib import Path

    with app_client(project, web_dist, start_runtime=False) as c:
        body = c.get("/api/health").json()
    assert body["code_dir"] == str(Path(mifal.__file__).resolve().parent)
    assert body["code_commit"] is None or len(body["code_commit"]) == 40


def test_env_disables_runtime(project, web_dist, monkeypatch):
    monkeypatch.setenv("MIFAL_RUNTIME", "0")
    with app_client(project, web_dist) as c:
        assert ctx_of(c).runtime is None


# -- board / sync / runtime ---------------------------------------------------------------------


def test_board_endpoint(api, rt, project, engine):
    save_workflow(project, engine, activate=True)
    add_issue(engine, 1, workflow_id="default")
    body = api.get(f"{R}/workflows/default/board").json()
    assert body["workflow"] == "default" and body["workflow_version"] == 1
    assert body["cards"][0]["number"] == 1 and body["cards"][0]["column"] == "backlog"
    assert body["runtime"]["state"] == "running" and body["runtime"]["active_workflows"] == ["default"]
    assert api.get(f"{R}/board").status_code == 404  # the repo-level board is gone


def test_sync_and_pause_resume(api, rt):
    assert api.post(f"{R}/sync").json()["state"] == "running"
    assert ("sync", None) in rt.calls
    assert api.post(f"{R}/runtime/pause").json()["state"] == "paused"
    assert api.get(f"{R}/runtime").json()["state"] == "paused"
    assert api.post(f"{R}/runtime/resume").json()["state"] == "running"


# -- issues ---------------------------------------------------------------------------------------


def test_issue_detail_live_from_github(api, rt, engine):
    from mifal.runtime.ports import GhComment, GhIssueDetail

    rt.ports.github._state.issues.append(
        GhIssueDetail(number=7, title="Live", body="b", url="u", labels=["x"], comments=[GhComment(id=1, author="a", body="hi")])
    )
    body = api.get(f"{R}/issues/7").json()
    assert body["title"] == "Live" and body["comments"][0]["body"] == "hi" and body["runs"] == []


def test_issue_detail_falls_back_to_cache_and_lists_runs(api, rt, project, engine):
    add_issue(engine, 8, title="Cached", labels=["bug"])
    write_run(project, engine, "8", 1, status="succeeded")
    body = api.get(f"{R}/issues/8").json()
    assert body["title"] == "Cached" and body["labels"] == ["bug"] and body["comments"] == []
    assert [r["seq"] for r in body["runs"]] == [1]


def test_issue_detail_lists_open_blockers_from_the_cache(api, rt, project, engine):
    add_issue(engine, 9, title="Blocked")
    with Session(engine) as s:
        row = s.get(IssueRow, 9)
        row.blocked_by_json = json.dumps([
            {"repo": "acme/widgets", "number": 2, "state": "open", "url": "u2", "title": "B2"},
            {"repo": "o/r", "number": 3, "state": "closed", "url": "u3", "title": "B3"},
        ])
        s.add(row)
        s.commit()
    body = api.get(f"{R}/issues/9").json()
    assert [(b["repo"], b["number"]) for b in body["blocked_by"]] == [("acme/widgets", 2)]


def test_issue_detail_404_and_validation(api):
    assert api.get(f"{R}/issues/999").status_code == 404
    assert api.get(f"{R}/issues/0").status_code == 422
    assert api.get(f"{R}/issues/abc").status_code == 422


def test_move_returns_board_and_maps_errors(api, rt, engine):
    add_issue(engine, 3)
    r = api.post(f"{R}/issues/3/move", json={"to": "ready", "workflow": "default", "before": 2})
    assert r.status_code == 200 and "columns" in r.json()
    n, req = rt.calls[-1][1]
    assert n == 3 and req.to == "ready" and req.before == 2 and req.workflow == "default"
    rt.errors["move"] = LookupError("issue #3 not found")
    assert api.post(f"{R}/issues/3/move", json={"to": "backlog"}).status_code == 404
    rt.errors["move"] = ValueError("already running")
    r = api.post(f"{R}/issues/3/move", json={"to": "ready", "workflow": "default"})
    assert r.status_code == 409 and r.json() == {"detail": "already running"}
    assert api.post(f"{R}/issues/3/move", json={"to": "nowhere"}).status_code == 422


def test_github_errors_become_502(api, rt):
    from mifal.runtime.ports import GitHubError

    rt.errors["move"] = GitHubError("gh is not logged in")
    r = api.post(f"{R}/issues/3/move", json={"to": "ready", "workflow": "default"})
    assert r.status_code == 502 and r.json() == {"detail": "gh is not logged in"}


def test_retry_of_a_retries_exhausted_run_is_a_409_with_its_code_and_one_more_round_is_read(api, rt):
    text = "error: resuming replays the used-up review rounds and fails the same way. next: send it back for one more round (mifal issue send-back 5), or retry from scratch"
    rt.errors["retry"] = MoveRefused("retries_exhausted", text)
    r = api.post(f"{R}/issues/5/retry", json={"mode": "resume"})
    assert r.status_code == 409 and r.json()["detail"] == text and r.json()["code"] == "retries_exhausted"
    assert api.get(f"{R}/issues/5/one-more-round").json() == {"available": True, "pr": 11, "note": "- [blocking] left"}
    rt.errors["one_more_round"] = LookupError("Issue #5 has no runs")
    r = api.get(f"{R}/issues/5/one-more-round")
    assert r.status_code == 404 and r.json() == {"detail": "Issue #5 has no runs"}


def test_cancel_and_retry_run_as_the_person_who_clicked(api, rt, monkeypatch):
    """#1206: the engine stamps `started_by` / `cancelled_by` from the context the route sets: the tailnet login, else `owner`."""
    from mifal.runtime import origin

    seen: list[Any] = []
    inner = rt.cancel_issue

    async def spy(number):
        seen.append(origin.ORIGIN.get())
        return await inner(number)

    monkeypatch.setattr(rt, "cancel_issue", spy)
    assert api.post(f"{R}/issues/5/cancel").status_code == 200
    assert seen == [origin.Origin("owner", "owner")]
    from types import SimpleNamespace

    from mifal.api.runtime_routes import _owner_acting

    with _owner_acting(SimpleNamespace(headers={"Tailscale-User-Login": " Alice@Example.com "})):  # type: ignore[arg-type]
        assert origin.ORIGIN.get() == origin.Origin("owner", "alice@example.com")


def test_cancel_and_retry(api, rt):
    assert api.post(f"{R}/issues/5/cancel").json()["ticket"] == "5"
    assert api.post(f"{R}/issues/5/retry", json={"mode": "scratch"}).json()["status"] == "queued"
    assert rt.calls[-1] == ("retry", (5, "scratch"))
    assert api.post(f"{R}/issues/5/retry", json={"mode": "bogus"}).status_code == 422
    rt.errors["cancel"] = LookupError("no active run")
    assert api.post(f"{R}/issues/5/cancel").status_code == 404
    rt.errors["retry"] = ValueError("not failed")
    assert api.post(f"{R}/issues/5/retry", json={"mode": "resume"}).status_code == 409



def test_stack_action_routes(api, rt):
    for action, call in (("retry-blocker", "stack_retry_blocker"), ("unstack", "stack_unstack"),
                         ("cancel-stack", "stack_cancel")):
        r = api.post(f"{R}/issues/5/stack/{action}")
        assert r.status_code == 200, r.text
        assert rt.calls[-1] == (call, 5)
        rt.errors[call] = ValueError("The run of #5 is not paused on a failed blocker")
        assert api.post(f"{R}/issues/5/stack/{action}").status_code == 409
        rt.errors[call] = LookupError("Issue #5 has no runs")
        assert api.post(f"{R}/issues/5/stack/{action}").status_code == 404
        del rt.errors[call]


def test_hold_resume_route(api, rt):
    """#829: lift the umbrella inspector's pause; 409 for a run that is not paused by it (a stack hold), 404 without runs."""
    r = api.post(f"{R}/issues/5/hold/resume")
    assert r.status_code == 200, r.text
    assert rt.calls[-1] == ("release_hold", 5)
    rt.errors["release_hold"] = ValueError("The run of #5 is not paused by the umbrella inspector")
    assert api.post(f"{R}/issues/5/hold/resume").status_code == 409
    rt.errors["release_hold"] = LookupError("Issue #5 has no runs")
    assert api.post(f"{R}/issues/5/hold/resume").status_code == 404


def test_rerun_reviews_route(api, rt):
    assert api.post(f"{R}/issues/5/rerun-reviews").json()["status"] == "queued"
    assert rt.calls[-1] == ("rerun_reviews", 5)
    rt.errors["rerun_reviews"] = ValueError("The latest run of #5 has no pull request to review")
    r = api.post(f"{R}/issues/5/rerun-reviews")
    assert r.status_code == 409 and "no pull request" in r.text
    rt.errors["rerun_reviews"] = LookupError("Issue #5 has no runs")
    assert api.post(f"{R}/issues/5/rerun-reviews").status_code == 404


def test_send_back_route(api, rt):
    assert api.post(f"{R}/issues/5/send-back", json={"note": " change X "}).json()["status"] == "queued"
    assert rt.calls[-1] == ("send_back", (5, "change X"))
    for bad in ("", "   ", "x" * 5001):
        assert api.post(f"{R}/issues/5/send-back", json={"note": bad}).status_code == 422
    assert api.post(f"{R}/issues/5/send-back", json={"note": "x", "model": "opus", "effort": "high"}).status_code == 200
    assert rt.calls[-1] == ("send_back", (5, "x", "opus", "high"))  # #1066
    assert api.post(f"{R}/issues/5/send-back", json={"note": "x", "model": "gpt"}).status_code == 422
    assert api.post(f"{R}/issues/5/send-back", json={"note": "x", "effort": "huge"}).status_code == 422
    rt.errors["send_back"] = MoveRefused("run_active", "#5 has a run in progress")
    r = api.post(f"{R}/issues/5/send-back", json={"note": "x"})
    assert r.status_code == 409 and r.json()["code"] == "run_active" and "in progress" in r.text
    rt.errors["send_back"] = LookupError("Issue #5 has no runs")
    assert api.post(f"{R}/issues/5/send-back", json={"note": "x"}).status_code == 404


def test_explore(api, rt):
    assert api.post(f"{R}/explore").json()["ticket"] == "explore"
    rt.errors["explore"] = ValueError("an exploration is already running")
    r = api.post(f"{R}/explore")
    assert r.status_code == 409 and "already running" in r.json()["detail"]


def test_cancel_explore(api, rt):
    assert api.post(f"{R}/explore/cancel").json()["ticket"] == "explore"
    assert ("cancel_explore", None) in rt.calls
    rt.errors["cancel_explore"] = LookupError("No explore run is queued or running")
    r = api.post(f"{R}/explore/cancel")
    assert r.status_code == 404 and "No explore run" in r.json()["detail"]


# -- activation --------------------------------------------------------------------------------------


def test_activate_valid_version(api, rt, project, engine):
    save_workflow(project, engine, "second")
    r = api.put(f"{R}/workflows/second/active", json={"version": 1})
    assert r.status_code == 200 and r.json()["meta"]["active_version"] == 1
    assert ("set_active_version", ("second", 1)) in rt.calls
    assert "second" in api.get(f"{R}/runtime").json()["active_workflows"]


def test_activate_unknown_workflow_or_version_404(api):
    r = api.put(f"{R}/workflows/ghost/active", json={"version": 1})
    assert r.status_code == 404 and "ghost" in r.json()["detail"]
    assert api.put(f"{R}/workflows/default/active", json={"version": 9}).status_code == 404
    assert api.put(f"{R}/workflows/bad name!/active", json={"version": 1}).status_code == 422


def test_activate_invalid_version_returns_activation_error(api, rt, project):
    # minimal graph: agent without agent file, check without check_id
    before = rt.active
    assert api.post(f"{R}/workflows", json=wf_body("broken", "content", graph=minimal_graph())).status_code == 201
    r = api.put(f"{R}/workflows/broken/active", json={"version": 1})
    assert r.status_code == 422
    body = ActivationError.model_validate(r.json())
    codes = {i.code for i in body.issues if i.severity == "error"}
    assert {"agent-missing", "check-missing"} <= codes
    assert body.detail.startswith("Workflow 'Broken' has 4 errors: ") or "has 4 errors: " in body.detail
    assert rt.active == before and "broken" not in rt.active  # a refused activation changes nothing


def test_activate_checks_agents_exist_on_disk(api, rt, project, engine):
    graph = save_workflow(project, engine, "ghosty")
    nodes = [n.model_copy(update={"agent": "agent-gone.md"}) if n.type == "agent" and n.id == "n_plan" else n for n in graph.nodes]
    bad = graph.model_copy(update={"nodes": nodes})
    r = api.put(f"{R}/workflows/ghosty/active", json={"version": 1}).status_code
    assert r == 200  # v1 is the valid template
    r = api.post(f"{R}/workflows/ghosty/versions", json={"graph": bad.model_dump(mode="json"), "activate": True})
    assert r.status_code == 422
    assert [i["code"] for i in r.json()["issues"] if i["severity"] == "error"] == ["agent-unknown"]
    assert "has 1 error: " in r.json()["detail"]
    assert rt.active == {"default": 1, "ghosty": 1}  # still on v1: nothing written


def test_activation_uses_the_version_not_the_draft(api, rt, project, engine):
    save_workflow(project, engine, "second")
    WorkflowStore(project).put_draft("second", WorkflowGraph())  # an empty draft is ignored
    assert api.put(f"{R}/workflows/second/active", json={"version": 1}).status_code == 200


def test_deactivate(api, rt, project):
    assert api.put(f"{R}/workflows/default/active", json={"version": None}).json()["meta"]["active_version"] is None
    assert ("set_active_version", ("default", None)) in rt.calls


# -- settings + doctor --------------------------------------------------------------------------------


def test_settings_roundtrip_and_event(api, rt):
    view = api.get(f"{R}/settings").json()
    assert view["effective"]["poll_interval_s"] == 30 and view["overrides"]["max_concurrent"] is None
    q = api.app.state.hub.bus.subscribe()
    r = api.put(f"{R}/settings", json={"max_concurrent": 2, "limits": {"agent_max_turns": 7}})
    assert r.status_code == 200
    assert r.json()["effective"]["max_concurrent"] == 2 and r.json()["effective"]["limits"]["agent_max_turns"] == 7
    assert api.get(f"{R}/settings").json()["overrides"]["max_concurrent"] == 2
    assert q.get_nowait() == {"type": "runtime", "repo": "test"}
    assert q.get_nowait() == {"type": "board", "workflow": None, "repo": "test"}


def test_web_access_is_written_to_config_yaml_and_kept_by_other_saves(api, project):
    body = {"web_access": {"domains": ["Example.org", "*.mako.co.il"], "roles": ["coder"]}}
    r = api.put(f"{R}/settings", json=body)
    assert r.status_code == 200
    assert r.json()["overrides"]["web_access"] == {
        "domains": ["example.org", "*.mako.co.il"], "roles": ["coder"],
        "ask": True, "hold_minutes": 10, "builtin": True, "added": [],
    }
    config = yaml.safe_load(project.config_path.read_text())
    assert config["web_access"] == {"domains": ["example.org", "*.mako.co.il"], "roles": ["coder"]}
    assert "web_access" not in (config.get("runtime") or {})
    assert api.put(f"{R}/settings", json={"max_concurrent": 2}).status_code == 200  # a client that does not send it
    assert yaml.safe_load(project.config_path.read_text())["web_access"]["domains"] == ["example.org", "*.mako.co.il"]
    assert api.put(f"{R}/settings", json={"web_access": {"domains": []}}).status_code == 200
    assert "web_access" not in yaml.safe_load(project.config_path.read_text())


@pytest.mark.parametrize("domains", [["https://example.org"], ["a b.org"], ["example.org/x"], ["-x.org"]])
def test_web_access_rejects_bad_domains(api, domains):
    r = api.put(f"{R}/settings", json={"web_access": {"domains": domains}})
    assert r.status_code == 422 and "web_access" in r.json()["detail"]


def test_settings_validation(api):
    r = api.put(f"{R}/settings", json={"max_concurrent": 0})
    assert r.status_code == 422 and "max_concurrent" in r.json()["detail"]


def test_doctor_endpoint(api, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    body = api.get(f"{R}/doctor").json()
    assert {c["id"] for c in body["checks"]} == {"git", "repo", "gh", "gh_auth", "github_transport", "sdk", "claude_auth", "workflow", "disk", "agent_shell", "fact_check_isolation", "wall"}
    machine = api.get("/api/doctor").json()
    assert {c["id"] for c in machine["checks"]} == {"git", "gh", "gh_auth", "github_transport", "sdk", "claude_auth", "agent_shell"}


# -- runs -----------------------------------------------------------------------------------------------


@pytest.fixture
def run(api, project, engine):
    graph = save_workflow(project, engine)
    steps = [
        step(1, "n_start", "Start", "start"),
        step(2, "n_plan", "Planner", status="succeeded", agent="agent-planner.md"),
        step(3, "n_code", "Coder", status="running", agent="agent-coder.md"),
    ]
    write_run(project, engine, "42", 1, status="running", workflow=graph, workflow_id="default", workflow_version=1, steps=steps, active=["n_code"])
    write_run(project, engine, "explore", 1, status="succeeded", kind="explore")
    return steps


def test_an_old_conflict_feedback_run_loads_and_shows_on_the_run_page(api, project, engine):
    """The merge manager no longer starts `conflict` runs, but restacks do and older records of the kind stay."""
    from mifal.runtime.runindex import save_record
    from mifal.schemas import FeedbackRef, PrRef

    record = write_run(project, engine, "44", 2, status="succeeded", kind="feedback", pr=PrRef(number=9, url="u"))
    record.feedback = FeedbackRef(kind="conflict", pr_number=9, review_id=0, reviewer="mifal merge manager",
                                  submitted_at="2026-06-01T10:00:00+00:00")
    save_record(RuntimePaths(project), record)
    body = api.get(f"{R}/runs/44/2").json()
    assert body["record"]["kind"] == "feedback" and body["record"]["feedback"]["kind"] == "conflict"


def test_run_detail_lists_the_merge_stages_of_its_pr_and_serves_the_conflict_trace(api, project, engine):
    from mifal import merge_manager
    from mifal.schemas import PrRef

    write_run(project, engine, "43", 1, status="succeeded", pr=PrRef(number=9, url="u"))
    write_run(project, engine, "43", 2, status="succeeded")  # no PR: no stages
    paths = RuntimePaths(project)
    stage = {"status": "failed", "pr": 9, "head": "abc", "detail": "x", "run_seq": 1, "resolve_dirs": ["merge/resolve-1", "merge/fix-1"],
             "started_at": "2026-06-01T10:00:00+00:00", "finished_at": "2026-06-01T10:05:00+00:00", "cost_usd": 0.08,
             "steps": [{"name": "Rebase", "status": "failed", "detail": "no", "started_at": "2026-06-01T10:00:00+00:00",
                        "finished_at": "2026-06-01T10:05:00+00:00"}]}
    merge_manager.write_stage_file(paths, "43", 1, stage)
    merge_manager.write_stage_file(paths, "43", 2, {**stage, "status": "succeeded", "resolve_dirs": []})
    merge_manager.write_stage_file(paths, "43", 3, {**stage, "run_seq": 5})  # another run's PR
    body = api.get(f"{R}/runs/43/1").json()
    assert [(s["n"], s["status"], s["cost_usd"]) for s in body["merge_stages"]] == [(1, "failed", 0.08), (2, "succeeded", 0.08)]
    assert body["merge_stages"][0]["steps"][0]["finished_at"] == "2026-06-01T10:05:00+00:00"
    assert api.get(f"{R}/runs/43/2").json()["merge_stages"] == []
    # the run story ends with the merge state of the latest stage and links to the merge section
    ending = body["story"][-1]
    assert ending["text"] == "Opened PR #9, and it is merged." and ending["anchor"] == "merge"
    assert api.get(f"{R}/runs/43/2").json()["story"] == [{"text": "Finished without a pull request.", "step_id": None, "anchor": None}]

    trace = paths.ticket_dir("43") / "merge" / "resolve-1"
    trace.mkdir(parents=True)
    (trace / "trace.jsonl").write_text("")
    ok = api.get(f"{R}/runs/43/1/merge/1/resolve/1/trace")
    assert ok.status_code == 200 and ok.json()["entries"] == [] and ok.json()["done"] is True
    assert api.get(f"{R}/runs/43/1/merge/2/resolve/1/trace").status_code == 404  # that stage had no round 1
    assert api.get(f"{R}/runs/43/1/merge/3/resolve/1/trace").status_code == 404  # not this run's stage

    fix = paths.ticket_dir("43") / "merge" / "fix-1"  # the Coder's round after the tests failed on the rebase
    fix.mkdir(parents=True)
    (fix / "trace.jsonl").write_text("")
    assert api.get(f"{R}/runs/43/1/merge/1/fix/1/trace").status_code == 200
    assert api.get(f"{R}/runs/43/1/merge/1/fix/2/trace").status_code == 404
    assert api.get(f"{R}/runs/43/1/merge/2/fix/1/trace").status_code == 404
    # rounds of a re-rebase are saved as `fix-<rebase>-<round>`: the route takes the full label
    again = paths.ticket_dir("43") / "merge" / "fix-2-1"
    again.mkdir(parents=True)
    (again / "trace.jsonl").write_text("")
    stage_two = {**stage, "resolve_dirs": ["merge/fix-1", "merge/fix-2-1"]}
    merge_manager.write_stage_file(paths, "43", 1, stage_two)
    assert api.get(f"{R}/runs/43/1/merge/1/fix/2-1/trace").status_code == 200
    assert api.get(f"{R}/runs/43/1/merge/1/fix/3-1/trace").status_code == 404
    assert api.get(f"{R}/runs/43/1/merge/1/fix/2-1-1/trace").status_code == 422
    assert api.get(f"{R}/runs/43/1/merge/1/fix/..%2Fx/trace").status_code in (404, 422)


def test_list_runs(api, run):
    assert {(r["ticket"], r["seq"]) for r in api.get(f"{R}/runs").json()} == {("42", 1), ("explore", 1)}
    assert [r["ticket"] for r in api.get(f"{R}/runs?ticket=42").json()] == ["42"]
    assert api.get(f"{R}/runs?ticket=../x").status_code == 422


def test_run_detail(api, run):
    body = api.get(f"{R}/runs/42/1").json()
    assert body["record"]["ticket"] == "42"
    assert body["record"]["workflow_id"] == "default" and body["record"]["workflow_version"] == 1
    assert len(body["workflow"]["nodes"]) == 22
    assert [c["title"] for c in body["columns"]][-1] == "All reviews · 7"
    assert body["run_dir"] == ".mifal/runtime/42/runs/1"
    explore = api.get(f"{R}/runs/explore/1").json()
    assert explore["workflow"] is None and explore["columns"] == []


def test_run_not_found_and_bad_params(api, run):
    assert api.get(f"{R}/runs/42/9").status_code == 404
    assert api.get(f"{R}/runs/99/1").json() == {"detail": "run 99/1 not found"}
    assert api.get(f"{R}/runs/42/0").status_code == 422
    assert api.get(f"{R}/runs/abc/1").status_code == 422
    assert api.get(f"{R}/runs/42/1/steps/BAD").status_code == 422


def test_run_events(api, run, project):
    assert api.get(f"{R}/runs/42/1/events").json() == []
    ev = RuntimePaths(project).events("42", 1)
    ev.write_text(
        json.dumps({"ts": "t", "type": "run.created", "message": "created", "data": {}}) + "\nnot json\n"
        + json.dumps({"ts": "t2", "type": "info", "message": "hi", "data": {}}) + "\n"
    )
    assert [e["type"] for e in api.get(f"{R}/runs/42/1/events").json()] == ["run.created", "info"]
    assert api.get(f"{R}/runs/42/7/events").status_code == 404


PATCH = """diff --git a/src/a.py b/src/a.py
index 111..222 100644
--- a/src/a.py
+++ b/src/a.py
@@ -1,2 +1,3 @@
 keep
-old
+new
+newer
diff --git a/README.md b/README.md
new file mode 100644
--- /dev/null
+++ b/README.md
@@ -0,0 +1 @@
+hello
"""


def test_step_detail(api, run, project):
    write_step_files(
        project, "42", 1, "02-planner",
        **{"output.md": "# Plan", "diff.patch": PATCH, "trace.jsonl": "{}\n{}\n{}\n"},
    )
    body = api.get(f"{R}/runs/42/1/steps/02-planner").json()
    assert body["step"]["node_name"] == "Planner" and body["output"] == "# Plan"
    assert body["diff_files"] == [
        {"path": "src/a.py", "additions": 2, "deletions": 1},
        {"path": "README.md", "additions": 1, "deletions": 0},
    ]
    assert body["trace_lines"] == 3 and body["verdict"] is None and body["result"] is None


def test_step_detail_verdict_and_result(api, run, project):
    write_step_files(
        project, "42", 1, "02-planner",
        **{"verdict.json": json.dumps({"verdict": "approve", "summary": "ok", "findings": []}),
           "result.json": json.dumps({"status": "pass", "summary": "fine", "details": {}, "duration_ms": 5})},
    )
    body = api.get(f"{R}/runs/42/1/steps/02-planner").json()
    assert body["verdict"]["verdict"] == "approve" and body["result"]["status"] == "pass"
    assert body["diff_files"] is None and body["output"] is None and body["trace_lines"] == 0


def test_step_detail_survives_corrupt_files(api, run, project):
    write_step_files(project, "42", 1, "02-planner", **{"verdict.json": "{nope", "result.json": "[]"})
    body = api.get(f"{R}/runs/42/1/steps/02-planner").json()
    assert body["verdict"] is None and body["result"] is None


def test_step_not_found(api, run):
    assert api.get(f"{R}/runs/42/1/steps/09-nope").status_code == 404


def trace_line(i: int) -> str:
    return json.dumps({"seq": i, "ts": "t", "kind": "text", "text": f"line {i}"}) + "\n"


def test_trace_paging_and_done(api, run, project):
    write_step_files(project, "42", 1, "02-planner", **{"trace.jsonl": "".join(trace_line(i) for i in range(5))})
    first = api.get(f"{R}/runs/42/1/steps/02-planner/trace?offset=0&limit=2").json()
    assert [e["text"] for e in first["entries"]] == ["line 0", "line 1"]
    assert first["next_offset"] == 2 and first["done"] is False  # step finished but lines remain
    rest = api.get(f"{R}/runs/42/1/steps/02-planner/trace?offset=2&limit=100").json()
    assert rest["next_offset"] == 5 and rest["done"] is True


def test_trace_of_running_step_is_not_done(api, run, project):
    write_step_files(project, "42", 1, "03-coder", **{"trace.jsonl": trace_line(0)})
    page = api.get(f"{R}/runs/42/1/steps/03-coder/trace").json()
    assert page["next_offset"] == 1 and page["done"] is False
    assert api.get(f"{R}/runs/42/1/steps/03-coder/trace?limit=1001").status_code == 422
    assert api.get(f"{R}/runs/42/1/steps/03-coder/trace?offset=-1").status_code == 422
    empty = api.get(f"{R}/runs/42/1/steps/02-planner/trace").json()
    assert empty == {"entries": [], "next_offset": 0, "done": True}


# -- files ----------------------------------------------------------------------------------------------


def test_serves_whitelisted_files_as_text(api, run, project):
    write_step_files(project, "42", 1, "02-planner", **{"diff.patch": PATCH, "blobs/3.txt": "big output", "stdout.log": "ünï"})
    r = api.get(f"{R}/runs/42/1/steps/02-planner/files/diff.patch")
    assert r.status_code == 200 and r.headers["content-type"] == "text/plain; charset=utf-8" and r.text == PATCH
    assert api.get(f"{R}/runs/42/1/steps/02-planner/files/blobs/3.txt").text == "big output"
    assert api.get(f"{R}/runs/42/1/steps/02-planner/files/stdout.log").text == "ünï"


def test_serves_smoke_report_and_binary_artifacts(api, run, project):
    write_step_files(project, "42", 1, "02-planner", **{"smoke.json": '{"passes": []}'})
    d = RuntimePaths(project).step_dir("42", 1, "02-planner")
    art = d / "artifacts" / "feature" / "flow-x"
    art.mkdir(parents=True)
    (art / "screenshot.png").write_bytes(b"\x89PNG\r\n")
    (art / "trace.zip").write_bytes(b"PK\x03\x04")
    (art / "secret.txt").write_text("no")
    base = f"{R}/runs/42/1/steps/02-planner/files"
    assert api.get(f"{base}/smoke.json").json() == {"passes": []}
    png = api.get(f"{base}/artifacts/feature/flow-x/screenshot.png")
    assert png.status_code == 200 and png.headers["content-type"] == "image/png" and png.content == b"\x89PNG\r\n"
    zipped = api.get(f"{base}/artifacts/feature/flow-x/trace.zip")
    assert zipped.headers["content-type"] == "application/zip" and "attachment" in zipped.headers["content-disposition"]
    for bad in ("artifacts/feature/flow-x/secret.txt", "artifacts/other/flow-x/trace.zip", "artifacts/feature/../x/trace.zip"):
        assert api.get(f"{base}/{bad}").status_code in (404, 422)


@pytest.mark.parametrize(
    "name",
    ["trace.jsonl", "step.json", "verdict.json", "nope.md", "blobs/x.txt", "blobs/3.txt.bak", "blobs/", "../../run.json",
     "../01-start/diff.patch", "..%2F..%2Frun.json", "blobs/../trace.jsonl", "%2e%2e/%2e%2e/run.json", "/etc/passwd"],
)
def test_file_whitelist_blocks_everything_else(api, run, project, name):
    write_step_files(project, "42", 1, "02-planner", **{"trace.jsonl": "{}", "step.json": "{}", "verdict.json": "{}"})
    assert api.get(f"{R}/runs/42/1/steps/02-planner/files/{name}").status_code in (404, 422)


def test_file_symlink_escape_blocked(api, run, project, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("top secret")
    write_step_files(project, "42", 1, "02-planner", **{"output.md": "x"})
    link = RuntimePaths(project).step_dir("42", 1, "02-planner") / "stderr.log"
    link.symlink_to(secret)
    assert api.get(f"{R}/runs/42/1/steps/02-planner/files/stderr.log").status_code == 404


def test_file_truncated_over_2mb(api, run, project):
    size = 2 * 1024 * 1024 + 500
    write_step_files(project, "42", 1, "02-planner", **{"stdout.log": "a" * size})
    r = api.get(f"{R}/runs/42/1/steps/02-planner/files/stdout.log")
    assert r.status_code == 200
    assert r.text.startswith("a" * 100) and "[truncated: showing the first 2 MB of " in r.text
    body, note = r.text.split("\n\n[truncated", 1)
    assert body == "a" * (2 * 1024 * 1024) and f"of {size} bytes" in note


# -- SSE ------------------------------------------------------------------------------------------------


def test_events_stream_delivers_published_events_and_ends_on_shutdown(api):
    bus = api.app.state.hub.bus
    headers: dict[str, str] = {}
    body: list[str] = []

    def reader() -> None:
        with api.stream("GET", "/api/events") as resp:
            headers.update(resp.headers)
            body.append("".join(resp.iter_text()))

    t = threading.Thread(target=reader)
    t.start()
    wait_for_sync(lambda: bus._subs)
    bus.publish({"type": "board"})
    bus.step("42", 1, "02-planner")

    async def delivered() -> None:  # on the app's loop, so after the two puts: the stream has taken both events
        async with asyncio.timeout(limit(30)):
            while any(not q.empty() for q in bus._subs):
                await asyncio.sleep(0.005)

    api.portal.call(delivered)
    api.portal.call(api.app.state.stopping.set)  # the lifespan does this on shutdown
    t.join(limit(30))
    assert not t.is_alive()
    assert headers["content-type"].startswith("text/event-stream")
    assert headers["cache-control"] == "no-cache" and headers["x-accel-buffering"] == "no"
    frames = [f for f in body[0].split("\n\n") if f.startswith("data: ")]
    assert [json.loads(f[6:])["type"] for f in frames] == ["board", "step"]
    assert not bus._subs  # unsubscribed


def test_event_stream_heartbeat_and_disconnect():
    import asyncio

    from mifal.api import sse
    from mifal.runtime.bus import EventBus

    async def main() -> list[str]:
        bus = EventBus()
        bus.bind_loop(asyncio.get_running_loop())
        polls = 0

        async def is_disconnected() -> bool:
            nonlocal polls
            polls += 1
            return polls > 2

        frames = [f async for f in sse.event_stream(bus, is_disconnected, asyncio.Event(), heartbeat_s=0.0)]
        assert not bus._subs  # unsubscribed once the client left
        return frames

    frames = asyncio.run(main())
    assert frames[0] == ": connected\n\n" and ": ping\n\n" in frames


def test_entry_lookup_by_ref(api, run, project):
    from mifal import logs
    from mifal.runtime.redact import Redactor
    from mifal.runtime.runindex import append_event
    from mifal.runtime.trace import TraceWriter, last_trace_ref
    from mifal.schemas import TraceEntry

    paths = RuntimePaths(project)
    d = paths.step_dir("42", 1, "01-coder")
    w = TraceWriter(d, Redactor({}))
    w.sink(TraceEntry(seq=0, ts="", kind="text", text="hello"))
    w.close()
    tr = last_trace_ref(d / "trace.jsonl")
    ev_id = append_event(paths, "42", 1, "info", "did a thing", refs=[tr])
    log_id = "abcdef012345"
    home = api.app.state.hub.home.root
    logs.logs_dir(home).mkdir(parents=True, exist_ok=True)
    (logs.logs_dir(home) / "test.log").write_text(
        json.dumps({"id": log_id, "ts": "2026-01-01T00:00:00Z", "level": "INFO", "logger": "x", "message": "m", "repo": "test"}) + "\n"
    )

    got = api.get(f"{R}/entries/{tr}")
    assert got.status_code == 200 and got.json()["entry"]["text"] == "hello" and got.json()["where"]["step"] == "01-coder"
    got = api.get(f"{R}/entries/ev:{ev_id}")
    assert got.status_code == 200 and got.json()["where"]["ticket"] == "42"
    got = api.get(f"{R}/entries/log:{log_id}")
    assert got.status_code == 200 and got.json()["where"] == {"file": "test.log"}
    assert api.get(f"{R}/entries/junk").status_code == 400
    assert api.get(f"{R}/entries/tr:000000000000").status_code == 404


# -- #750: the run's before/after phone shots --------------------------------------------------------


def _phone_shots(project: Project) -> None:
    from mifal.schemas import PhoneState

    root = RuntimePaths(project).run_dir("42", 1) / "phone-audit"
    for side, ext in (("before", "png"), ("after", "jpg")):
        (root / side / "board").mkdir(parents=True)
        (root / side / "board" / f"r-repo-360-light.{ext}").write_bytes(b"img")
    (root / "state.json").write_text(PhoneState(
        before_sha="abc", after_sha="def", areas={"/r/:repo": "board"}, violations=["/r/:repo | 360 | light | touch-target: 30x30"],
        skipped=[{"pattern": "/r/:repo/settings", "reason": "over the route limit"}],
    ).model_dump_json())


def test_phone_audit_lists_the_pairs_and_serves_the_images(api, run, project):
    _phone_shots(project)
    body = api.get(f"{R}/runs/42/1/phone-audit").json()
    assert body["before_sha"] == "abc" and body["skipped"] == [{"pattern": "/r/:repo/settings", "reason": "over the route limit"}]
    assert body["routes"] == [{"pattern": "/r/:repo", "area": "board", "shots": [
        {"size": "360", "theme": "light", "before": "before/board/r-repo-360-light.png", "after": "after/board/r-repo-360-light.jpg"}]}]
    assert body["violations"] == ["/r/:repo | 360 | light | touch-target: 30x30"]
    png = api.get(f"{R}/runs/42/1/phone-audit/before/board/r-repo-360-light.png")
    assert png.status_code == 200 and png.headers["content-type"] == "image/png" and png.content == b"img"
    assert api.get(f"{R}/runs/42/1/phone-audit/after/board/r-repo-360-light.jpg").headers["content-type"] == "image/jpeg"


def test_phone_audit_is_empty_without_shots_and_refuses_other_paths(api, run, project):
    assert api.get(f"{R}/runs/42/1/phone-audit").json() == {"before_sha": None, "after_sha": None, "routes": [], "skipped": [], "violations": []}
    _phone_shots(project)
    for bad in ("before/board/missing.png", "before/..%2Fafter/board/r-repo-360-light.jpg", "before/..%2Fstate.json", "middle/board/r-repo-360-light.png"):
        assert api.get(f"{R}/runs/42/1/phone-audit/{bad}").status_code == 404, bad
    assert api.get(f"{R}/runs/42/1/phone-audit/before/state.json").status_code == 404
    assert api.get(f"{R}/runs/99/1/phone-audit").status_code == 404


# -- #768: design acceptance on the web: the state with its screenshot files, and the files themselves -----------------


def _acceptance_state(project: Project, rt: StubRuntime, engine, number: int = 7) -> None:
    from mifal import design_acceptance as da
    from mifal.db import SettingRow

    rt.engine = engine  # type: ignore[attr-defined]
    out = da._out_dir(rt, number, 1)  # type: ignore[arg-type]
    (out / "360-light").mkdir(parents=True)
    (out / "360-light" / "x.png").write_bytes(b"img")
    (out / "notes.txt").write_text("secret")
    (project.root / "outside.png").write_bytes(b"outside")
    with Session(engine) as s:
        s.merge(SettingRow(key=f"design_acceptance:{number}", value_json=json.dumps({"round": 1, "status": "failed", "flows": [], "findings": []})))
        s.commit()


def test_design_acceptance_lists_and_serves_its_screenshots(api, rt, engine, project):
    rt.engine = engine  # type: ignore[attr-defined]
    assert api.get(f"{R}/issues/7/design-acceptance").json() == {}
    _acceptance_state(project, rt, engine)
    assert api.get(f"{R}/issues/7/design-acceptance").json()["files"] == ["360-light/x.png"]
    got = api.get(f"{R}/issues/7/design-acceptance/screenshots/360-light/x.png")
    assert got.status_code == 200 and got.headers["content-type"] == "image/png" and got.content == b"img"


def test_design_acceptance_screenshots_refuse_other_files(api, rt, engine, project):
    rt.engine = engine  # type: ignore[attr-defined]
    assert api.get(f"{R}/issues/7/design-acceptance/screenshots/360-light/x.png").status_code == 404  # no state yet
    _acceptance_state(project, rt, engine)
    for bad in ("notes.txt", "missing.png", "..%2F..%2F..%2F..%2F..%2Foutside.png", "360-light", "%2Fetc%2Fpasswd"):
        assert api.get(f"{R}/issues/7/design-acceptance/screenshots/{bad}").status_code == 404, bad


def test_recheck_design_route_answers_202_with_the_round_and_409_for_a_refusal(api, rt):
    from mifal.runtime.ports import GitHubError

    ok = api.post(f"{R}/issues/12/design-acceptance/recheck")
    assert ok.status_code == 202 and ok.json() == {"ok": True, "ticket": 12, "round": 2}
    rt.errors["recheck_design"] = ValueError("the design check of #12 is already running")
    busy = api.post(f"{R}/issues/12/design-acceptance/recheck")
    assert busy.status_code == 409 and "already running" in busy.json()["detail"]
    rt.errors["recheck_design"] = GitHubError("issue #99 not found")
    assert api.post(f"{R}/issues/99/design-acceptance/recheck").status_code == 404
    assert [c for c in rt.calls if c[0] == "recheck_design"] == [("recheck_design", 12)] * 2 + [("recheck_design", 99)]
