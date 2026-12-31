from __future__ import annotations

import asyncio

from engine_stubs import Harness, make_repo

from mifal.config import load_project
from mifal.initialize import seed_repo
from mifal.runtime import labels, status_comment
from mifal.runtime.build import build_ports
from mifal.runtime.executor import RunGraph, initial_frontier
from mifal.schemas import (
    RunError,
    RunRecord,
    RuntimeSettings,
    StepRecord,
    WorkflowGraph,
)
from mifal.workflows import WorkflowStore


def run(coro):
    return asyncio.run(coro)


def test_explore_pipeline(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        summary = await h.rt.start_explore()
        assert summary.ticket == "explore" and summary.kind == "explore" and summary.status == "queued"
        again = await h.rt.start_explore()  # only one at a time
        assert again.seq == summary.seq
        await h.rt.run_until_idle(30)
        rec = h.rt.index.load("explore", 1)
        assert rec.status == "succeeded", rec.error
        assert [s.id for s in rec.steps] == ["01-explore", "02-verify", "03-materialize"]
        assert rec.steps[0].role == "explorer" and rec.steps[0].status == "succeeded"
        assert rec.explore and rec.explore.workflow_id and rec.explore.files
        assert rec.worktree is None and rec.branch is None
        assert (h.project.mifal_dir / "context" / "repo.md").is_file()
        store = WorkflowStore(h.project)
        assert store.exists(rec.explore.workflow_id) and store.meta(rec.explore.workflow_id).active_version is None
        assert not [c for c in h.gh.state.calls if c.startswith(("add_labels", "remove_labels", "create_comment"))]
        assert h.rt.status().running == 0
        await h.rt.stop()

    run(main())


def test_explore_agent_failure_fails_run(tmp_path):
    async def main():
        h = Harness(tmp_path, responses=[{"match": {"role": "explorer"}, "error": "no network"}])
        await h.rt.start()
        await h.rt.start_explore()
        await h.rt.run_until_idle(30)
        rec = h.rt.index.load("explore", 1)
        assert rec.status == "failed" and rec.error.reason == "step_error" and len(rec.steps) == 1
        await h.rt.stop()

    run(main())


def test_cancel_explore_queued_and_running(tmp_path):
    """Explore runs have no issue number; removing a repo needs a way to cancel them (docs/multirepo.md §5.4)."""
    from engine_stubs import slow, wait_for

    async def main():
        h = Harness(tmp_path, responses=[slow("explore", 30, role="explorer") | {"match": {"role": "explorer"}}])
        await h.rt.start()
        await h.rt.pause()
        await h.rt.start_explore()
        out = await h.rt.cancel_explore()  # queued: ended without an executor
        assert out.status == "cancelled" and h.rt.index.active() == []
        try:
            await h.rt.cancel_explore()
            raise AssertionError("expected LookupError")
        except LookupError:
            pass
        await h.rt.resume()
        await h.rt.start_explore()
        await wait_for(lambda: h.rt.index.load("explore", 2).status == "running", timeout=30)
        out = await h.rt.cancel_explore()
        assert out.status == "cancelled" and h.rt.index.active() == []
        assert h.rt.slots.running() == 0 or not h.rt._run_tasks
        await h.rt.stop()

    run(main())


def test_no_active_workflow_refuses_to_queue(tmp_path):
    async def main():
        h = Harness(tmp_path, workflow=None)
        await h.rt.start()
        n = h.issue()
        st = await h.rt.sync_now()
        assert "no_active_workflow" in st.needs_setup and st.active_workflows == []
        assert h.paths.list_seqs(str(n)) == []
        store = WorkflowStore(h.project)
        store.set_active("default", 1)
        (store.dir("default") / "versions" / "v1.yaml").write_text("not: [valid")  # an unusable active version
        st = await h.rt.sync_now()
        assert "unusable" in (st.sync_error or "") and h.paths.list_seqs(str(n)) == []
        await h.rt.stop()

    run(main())


def test_no_github_needs_repo(tmp_path):
    async def main():
        h = Harness(tmp_path)
        h.ports.github = None
        await h.rt.start()
        st = await h.rt.sync_now()
        assert "no_repo" in st.needs_setup and st.state == "running"
        await h.rt.stop()
        assert h.rt.status().state == "stopped"

    run(main())


def test_sync_error_is_reported_and_cleared(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        original = h.gh.list_open_issues

        def boom(limit: int = 200):
            raise RuntimeError("rate limited")

        h.gh.list_open_issues = boom  # type: ignore[method-assign]
        st = await h.rt.sync_now()
        assert st.sync_error == "rate limited"
        h.gh.list_open_issues = original  # type: ignore[method-assign]
        st = await h.rt.sync_now()
        assert st.sync_error is None and st.last_sync_at
        await h.rt.stop()

    run(main())


def test_integration_real_check_runner_and_default_script_paths(tmp_path, monkeypatch):
    """Real ScriptCheckRunner running the seeded check scripts (commands overridden to be instant)."""
    monkeypatch.setenv("MIFAL_TEST_CMD", "true")
    monkeypatch.setenv("MIFAL_LINT_CMD", "true")
    from mifal.runtime.checks_runner import ScriptCheckRunner

    async def main():
        h = Harness(tmp_path)
        h.ports.checks = ScriptCheckRunner()
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle(60)
        rec = h.record(n)
        assert rec.status == "succeeded", rec.error
        tests = next(s for s in rec.steps if s.node_name == "Run tests")
        assert tests.check_path == "run-tests.sh" and tests.check_run_id and tests.files.result
        assert (h.paths.step_dir(str(n), 1, tests.id) / "stdout.log").is_file()
        await h.rt.stop()

    run(main())


def test_build_ports(tmp_path, monkeypatch):
    for k in ("MIFAL_FAKE", "MIFAL_FAKE_GITHUB", "MIFAL_FAKE_AGENT"):
        monkeypatch.delenv(k, raising=False)
    seed_repo(load_project(tmp_path / "plain"))
    project = load_project(tmp_path / "plain")
    ports = build_ports(project, RuntimeSettings())
    assert ports.github is None and ports.git is None and not ports.fake
    ports = build_ports(project, RuntimeSettings(repo="acme/widgets"))
    assert type(ports.github).__name__ == "GhCliGitHub" and type(ports.agents.inner).__name__ == "SdkAgentRunner"  # inside the wall of the repo (#1472)
    make_repo(project.root)
    assert type(build_ports(project, RuntimeSettings()).git).__name__ == "GitCli"
    monkeypatch.setenv("MIFAL_FAKE", "1")
    ports = build_ports(project, RuntimeSettings())
    assert ports.fake and type(ports.github).__name__ == "FakeGitHub" and type(ports.agents).__name__ == "FakeAgentRunner"
    assert (project.mifal_dir / "runtime" / "fake-github.json").exists()
    custom = tmp_path / "gh.json"
    monkeypatch.setenv("MIFAL_FAKE_GITHUB", str(custom))
    build_ports(project, RuntimeSettings())
    assert custom.exists()


def test_label_policy():
    held = [labels.IN_PROGRESS, "mifal:coding"]
    ch = labels.on_edge(held, "mifal:fixing")
    assert ch.add == ("mifal:fixing",) and ch.remove == ("mifal:coding",)
    assert labels.apply(held, ch) == [labels.IN_PROGRESS, "mifal:fixing"]
    assert not labels.on_edge([labels.IN_PROGRESS, "mifal:fixing"], "mifal:fixing")
    done = labels.on_success(labels.apply(held, ch), "mifal:done")
    assert done.add == ("mifal:done",) and set(done.remove) == {labels.IN_PROGRESS, "mifal:fixing", labels.NEEDS_INPUT}
    fail = labels.on_failure(held, "mifal:ready")
    assert fail.add == (labels.FAILED,) and set(fail.remove) == {*held, "mifal:ready", labels.NEEDS_INPUT}
    assert labels.on_start("mifal:ready").add == (labels.IN_PROGRESS,)


def test_status_comment_render():
    rec = RunRecord(ticket="7", seq=2, kind="issue", created_at="t", status="running", cost_usd=0.5)
    rec.steps = [
        StepRecord(id="01-start", index=1, node_id="a", node_type="start", node_name="Start", status="succeeded", duration_ms=0),
        StepRecord(id="02-planner", index=2, node_id="b", node_type="agent", node_name="Planner", status="succeeded", duration_ms=64000),
        StepRecord(id="03-coder", index=3, node_id="c", node_type="agent", node_name="Coder", status="running", attempt=2),
        StepRecord(id="04-t", index=4, node_id="d", node_type="check", node_name="Tests", status="failed", duration_ms=1000,
                   error=RunError(reason="x", message="boom")),
    ]
    text = status_comment.render(rec)
    assert text.startswith("<!-- mifal:run 7/2 -->\n")
    assert "mifal run 2 · running" in text
    assert "- [x] Planner · 1m04s" in text
    assert "- [ ] **Coder (try 2)** · running…" in text and "- [ ] ✕ Tests · 1s · boom" in text
    assert "$0.50" in text
    assert status_comment.fmt_duration(3_725_000) == "1h02m" and status_comment.fmt_duration(900) == "1s"


def test_graph_helpers(tmp_path):
    seed_repo(load_project(tmp_path / "g"))
    project = load_project(tmp_path / "g")
    factory: WorkflowGraph = WorkflowStore(project).latest("default").graph
    g = RunGraph(factory)
    assert g.start().id == "n_start" and g.feedback_target() == "n_code"
    assert [a.node_id for a in initial_frontier(factory, "feedback")] == ["n_code"]
    assert [a.node_id for a in initial_frontier(factory, "issue")] == ["n_start"]
    assert [a.node_id for a in initial_frontier(None, "explore")] == ["explore"]
    start = next(n for n in factory.nodes if n.type == "start")
    start.feedback_target = "n_plan"
    assert RunGraph(factory).feedback_target() == "n_plan"


def test_status_comment_debounce_and_final_flush():
    from mifal.runtime.status_comment import StatusComment

    class Gh:
        def __init__(self):
            self.updates = 0

        def create_comment(self, number, body):
            return 5

        def update_comment(self, cid, body):
            self.updates += 1

    async def main():
        gh, events = Gh(), []
        rec = RunRecord(ticket="1", seq=1, kind="issue", created_at="t")
        c = StatusComment(gh, 1, lambda: rec, lambda *a, **k: events.append(a), debounce_s=0.3)  # type: ignore[arg-type]
        assert await c.create() == 5
        for _ in range(5):
            await c.update()
        assert gh.updates == 0
        await asyncio.sleep(0.45)
        assert gh.updates == 1  # five updates coalesced into one
        rec.status = "succeeded"
        await c.update()
        await c.flush()  # the final write is never delayed
        assert gh.updates == 2
        c.close()

    run(main())

    class Broken(Gh):
        def update_comment(self, cid, body):
            raise RuntimeError("down")

    async def broken():
        events = []
        rec = RunRecord(ticket="1", seq=1, kind="issue", created_at="t")
        c = StatusComment(Broken(), 1, lambda: rec, lambda *a, **k: events.append(a), debounce_s=0)  # type: ignore[arg-type]
        await c.create()
        await c.flush()
        assert any(e[0] == "error" for e in events)

    run(broken())
