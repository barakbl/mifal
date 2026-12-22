"""Regression tests for the phase-2 QA pass (resume, interrupted runs, settings, security, traces, redaction)."""

from __future__ import annotations

import asyncio
import json
from unittest.mock import patch

import pytest
from api_helpers import R, StubRuntime, app_client, stub_factory
from engine_stubs import Harness, ScriptedChecks, slow, wait_for
from sqlmodel import Session

from mifal.checks import scan_checks
from mifal.config import Project
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.labels import on_start
from mifal.runtime.ports import Ports
from mifal.schemas import RuntimeSettings, TraceResultData, WorkflowGraph, WorkflowMeta
from mifal.workflows import WorkflowNotFound, WorkflowStore


def run(coro):
    return asyncio.run(coro)


def step_running(h: Harness, n: int, name: str):
    def pred():
        try:
            rec = h.record(n)
        except (FileNotFoundError, IndexError):
            return None
        return next((s for s in rec.steps if s.node_name == name and s.status == "running"), None)

    return pred


# ---- resume: every in-flight branch comes back ---------------------------------------------------


def _fan_workflow(h: Harness) -> None:
    """Start → Planner → (Coder → Polish) ∥ (Run tests) → Join "Both" → Done."""
    with Session(h.engine) as session:
        check_id = next(c.id for c in scan_checks(h.project, session) if c.path == "run-tests.sh")
    pos = {"x": 0, "y": 0}
    graph = WorkflowGraph.model_validate({
        "nodes": [
            {"id": "s", "type": "start", "name": "Start", "position": pos},
            {"id": "p", "type": "agent", "name": "Planner", "position": pos, "agent": "agent-planner.md"},
            {"id": "c", "type": "agent", "name": "Coder", "position": pos, "agent": "agent-coder.md"},
            {"id": "x", "type": "agent", "name": "Polish", "position": pos, "agent": "agent-coder.md"},
            {"id": "t", "type": "check", "name": "Run tests", "position": pos, "check_id": check_id},
            {"id": "j", "type": "join", "name": "Both", "position": pos},
            {"id": "e", "type": "end", "name": "Done", "position": pos},
        ],
        "edges": [
            {"id": "e1", "source": "s", "target": "p", "outcome": "done"},
            {"id": "e2", "source": "p", "target": "c", "outcome": "done"},
            {"id": "e3", "source": "p", "target": "t", "outcome": "done"},
            {"id": "e4", "source": "c", "target": "x", "outcome": "done"},
            {"id": "e5", "source": "x", "target": "j", "outcome": "done"},
            {"id": "e6", "source": "t", "target": "j", "outcome": "pass"},
            {"id": "e7", "source": "t", "target": "j", "outcome": "fail"},
            {"id": "e8", "source": "j", "target": "e", "outcome": "pass"},
            {"id": "e9", "source": "j", "target": "e", "outcome": "fail"},
        ],
    })
    store = WorkflowStore(h.project)
    store.create(WorkflowMeta(
        id="fan", name="Fan", description="Parallel branches", type="dev", created_at="2026-01-01T00:00:00+00:00",
    ), graph)
    for other in store.ids():  # the bare trigger label must route to `fan` only
        store.set_active(other, 1 if other == "fan" else None)


def test_resume_requeues_every_branch_that_was_in_flight(tmp_path):
    async def main():
        # The check is held until the failed Polish step cancels it: no wall-clock race with Polish.
        h = Harness(
            tmp_path, workflow=None, checks=ScriptedChecks(delay_s=3600.0),
            responses=[{"match": {"node": "Polish"}, "error": "boom"}],
        )
        _fan_workflow(h)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        old = h.record(n)
        assert old.status == "failed" and old.error.step.endswith("polish")
        tests = next(s for s in old.steps if s.node_name == "Run tests")
        assert tests.status == "cancelled"  # the other branch was still running when Polish failed

        h.ports.agents = FakeAgentRunner(None)
        h.checks.delay_s = 0
        await h.rt.retry_issue(n, "resume")
        await h.rt.run_until_idle(30)
        new = h.record(n)
        assert new.status == "succeeded", new.error
        names = [s.node_name for s in new.steps]
        assert names[:3] == ["Start", "Planner", "Coder"]  # copied
        assert sorted(names[3:5]) == ["Polish", "Run tests"]  # both branches re-run, not only the failed one
        assert names[5:] == ["Both", "Done"]
        await h.rt.stop()

    run(main())


# ---- interrupted runs ---------------------------------------------------------------------------


def test_crash_left_running_is_recovered(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 5)])
        await h.rt.start()
        n = h.issue()
        await h.rt.sync_now()
        await wait_for(step_running(h, n, "Coder"))
        # the crash must hit while the agent runs: wait until its prompt is announced (the brief is built first)
        await wait_for(lambda: (s := step_running(h, n, "Coder")()) is not None and s.files.prompt == "prompt.md")
        with patch("mifal.runtime.engine.mark_stopped", lambda *a: None):  # a crash: nothing gets marked
            await h.rt.stop()
        assert h.record(n).status == "running"
        h.ports.agents = FakeAgentRunner(None)
        rt2 = h.make_runtime()
        await rt2.start()
        await rt2.run_until_idle(30)
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        interrupted = next(s for s in rec.steps if s.status == "interrupted")
        assert interrupted.duration_ms is not None and interrupted.files.prompt == "prompt.md"
        await rt2.stop()

    run(main())


def test_running_agent_step_announces_prompt_and_live_trace(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[slow("Coder", 3)])
        await h.rt.start()
        n = h.issue()
        await h.rt.sync_now()
        step = await wait_for(step_running(h, n, "Coder"))
        await wait_for(lambda: step_running(h, n, "Coder")().files.trace)
        step = step_running(h, n, "Coder")()
        assert step.files.prompt == "prompt.md" and step.files.trace == "trace.jsonl"
        await h.rt.stop()

    run(main())


# ---- briefs, verdict counts, trace result keys, PR feedback --------------------------------------


def test_fix_brief_carries_failing_check_details(tmp_path):
    async def main():
        h = Harness(tmp_path, checks=ScriptedChecks({"run-tests.sh": ["fail", "pass"]}))
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        fixer = [s for s in rec.steps if s.node_name == "Coder"][1]
        prompt = (h.paths.step_dir(str(n), rec.seq, fixer.id) / "prompt.md").read_text()
        assert "Run tests failed" in prompt and "Status: **fail**" in prompt

        reviewer = next(s for s in rec.steps if s.verdict is not None)
        assert reviewer.findings is not None and reviewer.findings.nice_to_have == 1
        planner = next(s for s in rec.steps if s.node_name == "Planner")
        assert planner.summary.startswith("Deliver:")  # body text, not the "## Goal" heading
        trace = (h.paths.step_dir(str(n), rec.seq, planner.id) / "trace.jsonl").read_text().splitlines()
        result = json.loads(trace[-1])
        assert result["kind"] == "result" and set(result["data"]) == set(TraceResultData.model_fields)
        body = h.gh.state.prs[0].body
        assert "## Plan\n\n### Goal" in body and "Total: –" not in body
        await h.rt.stop()

    run(main())


def test_feedback_reply_is_stored_on_the_pr(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        pr = h.gh.state.prs[0]
        h.gh.add_review(pr.number, "CHANGES_REQUESTED", author="alice", body="Rename it")
        await h.run_to_idle()
        assert h.record(n).kind == "feedback"
        replies = h.gh.pr_comment_bodies(pr.number)
        assert len(replies) == 1 and "addressed the review from @alice" in replies[0]
        # the claim lasts until the issue closes or is returned (spec §4), so its label stays after a re-run
        assert set(h.gh.labels_of(n)) == {"mifal:done", "mifal:wf:default", "mifal:risk:low"}
        await h.rt.stop()

    run(main())


def test_start_drops_previous_final_label():
    change = on_start("mifal:ready", "mifal:done")
    assert set(change.remove) == {"mifal:ready", "mifal:failed", "mifal:done"} and change.add == ("mifal:in-progress",)


# ---- redaction of run files ----------------------------------------------------------------------


def test_run_files_and_issue_snapshot_are_redacted(tmp_path):
    token = "ghp_" + "a1B2c3D4e5" * 4

    async def main():
        h = Harness(tmp_path, responses=[{"match": {"node": "Planner"}, "error": f"auth failed for {token}"}])
        await h.rt.start()
        n = h.gh.add_issue("Leaky", body=f"my token is {token}", labels=["mifal:ready"]).number
        await h.run_to_idle()
        rec = h.record(n)
        assert rec.status == "failed"
        run_dir = h.paths.run_dir(str(n), rec.seq)
        for path in [h.paths.issue_json(str(n)), run_dir / "run.json", run_dir / "events.jsonl",
                     *run_dir.glob("steps/*/*")]:
            if path.is_file():
                assert token not in path.read_text(), path
        assert "«redacted»" in (run_dir / "run.json").read_text()
        await h.rt.stop()

    run(main())


# ---- settings + API ------------------------------------------------------------------------------


@pytest.fixture
def api(project: Project, web_dist):
    holder: list[StubRuntime] = []
    with app_client(project, web_dist, runtime_factory=stub_factory(holder)) as c:
        c.holder = holder  # type: ignore[attr-defined]
        yield c


def test_settings_api_ignores_the_poll_env_override(api, monkeypatch):
    monkeypatch.setenv("MIFAL_POLL_INTERVAL_S", "1")
    got = api.get(f"{R}/settings").json()
    assert got["effective"]["poll_interval_s"] == 30
    assert api.put(f"{R}/settings", json=got["overrides"]).status_code == 200  # what GET returns can be saved back
    r = api.put(f"{R}/settings", json={"base_branch": "--upload-pack=x"})
    assert r.status_code == 422 and "base_branch" in r.json()["detail"]
    r = api.put(f"{R}/settings", json={"default_model": "-x"})
    assert r.status_code == 422
    assert RuntimeSettings(base_branch="release/1.2").base_branch == "release/1.2"


def test_runtime_status_reports_the_poll_override(tmp_path, monkeypatch):
    monkeypatch.setenv("MIFAL_POLL_INTERVAL_S", "2")
    h = Harness(tmp_path)
    assert h.rt.status().poll_interval_override_s == 2
    monkeypatch.delenv("MIFAL_POLL_INTERVAL_S")
    assert h.rt.status().poll_interval_override_s is None


def test_move_without_github_is_a_clean_409(tmp_path, project: Project, web_dist):
    from mifal.runtime.engine import Runtime

    def make(ctx, slots, mode):
        ports = Ports(github=None, git=None, agents=FakeAgentRunner(None), checks=None, fake=True)  # type: ignore[arg-type]
        return Runtime(ctx.project, ctx.engine, ctx.bus, ports=ports, slots=slots, repo_id=ctx.id, loops=())

    with app_client(project, web_dist, runtime_factory=make) as c:
        r = c.post(f"{R}/issues/3/move", json={"to": "ready", "workflow": "default"})
        assert r.status_code == 409 and "No GitHub repository is configured" in r.json()["detail"]
        assert "Settings" in r.json()["detail"]


def test_host_and_origin_guard(project: Project, web_dist, monkeypatch):
    monkeypatch.setenv("MIFAL_BIND_HOST", "127.0.0.1")
    with app_client(project, web_dist, runtime_factory=stub_factory()) as c:
        assert c.get("/api/health").status_code == 400  # Host "testserver": a DNS-rebinding page
        local = {"host": "127.0.0.1:8765"}
        assert c.get("/api/health", headers=local).status_code == 200
        assert c.get("/api/health", headers={"host": "[::1]:8765"}).status_code == 200
        evil = {**local, "origin": "https://evil.example"}
        assert c.post(f"{R}/runtime/pause", headers=evil).status_code == 403
        assert c.get(f"{R}/runtime", headers=evil).status_code == 200  # reads are harmless (and CORS-blocked)
        same = {**local, "origin": "http://127.0.0.1:8765"}
        assert c.post(f"{R}/runtime/pause", headers=same).status_code == 200
        dev = {**local, "origin": "http://localhost:5173"}
        assert c.post(f"{R}/runtime/resume", headers=dev).status_code == 200
    monkeypatch.setenv("MIFAL_BIND_HOST", "0.0.0.0")  # bound to every interface on purpose: no Host check
    with app_client(project, web_dist, runtime_factory=stub_factory()) as c:
        assert c.get("/api/health").status_code == 200
        assert c.post(f"{R}/runtime/pause", headers={"origin": "https://evil.example"}).status_code == 403


def test_set_setting_is_safe_under_concurrent_first_writes(project: Project):
    import threading

    from mifal.db import create_tables, make_engine
    from mifal.settings import get_setting, set_setting

    engine = make_engine(project.db_path)
    create_tables(engine)
    errors: list[Exception] = []

    def write(i: int) -> None:
        try:
            set_setting(engine, "race", i)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=write, args=(i,)) for i in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == [] and get_setting(engine, "race") in range(16)


def test_workflow_list_skips_a_workflow_deleted_mid_listing(project: Project, monkeypatch):
    store = WorkflowStore(project)
    real = store._read_meta

    def flaky(workflow_id: str) -> WorkflowMeta:
        if workflow_id == "default":
            raise WorkflowNotFound(workflow_id)  # removed between the directory scan and the read
        return real(workflow_id)

    store.create(WorkflowMeta(
        id="other", name="Other", description="d", type="dev", created_at="2026-01-01T00:00:00+00:00",
    ), WorkflowGraph())
    monkeypatch.setattr(store, "_read_meta", flaky)
    assert [m.id for m in store.list()] == ["other"]
