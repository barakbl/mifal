"""Regression tests for the phase-4 QA pass (store races, counts vs board, drain labels, feedback claims, API shapes)."""

from __future__ import annotations

from timing import limit

import asyncio
import json
import threading

import pytest
from api_helpers import R, app_client, stub_factory
from engine_stubs import Harness
from sqlmodel import Session

from mifal.board import build_board
from mifal.db import IssueRow, RunRow
from mifal.home import open_home
from mifal.hub import Hub
from mifal.schemas import AddRepoRequest, WorkflowMeta
from mifal.workflows import WorkflowNotFound, WorkflowStore, empty_graph


def run(coro):
    return asyncio.run(coro)


def meta(wid: str) -> WorkflowMeta:
    return WorkflowMeta(id=wid, name=wid.title(), description="d", type="dev", created_at="2026-01-01T00:00:00+00:00")


# ---- store ----------------------------------------------------------------------------------------


def test_publish_after_delete_leaves_no_orphan_folder(project):
    store = WorkflowStore(project)
    store.create(meta("w"), empty_graph())
    store.delete("w")
    with pytest.raises(WorkflowNotFound):
        store.publish("w", empty_graph(), None)
    with pytest.raises(WorkflowNotFound):
        store.put_draft("w", empty_graph())
    assert not store.dir("w").exists()


def test_create_over_a_crashed_create_folder(project):
    store = WorkflowStore(project)
    (store.dir("w") / "versions").mkdir(parents=True)
    (store.dir("w") / "versions" / "v1.yaml").write_text("half written")  # no workflow.yaml: not a workflow
    assert "w" not in store.ids()
    store.create(meta("w"), empty_graph())
    assert [v.version for v in store.versions("w")] == [1] and store.version("w", 1).graph.nodes


def test_concurrent_publishes_and_meta_writes_never_collide(project):
    store = WorkflowStore(project)
    store.create(meta("w"), empty_graph())
    errors: list[Exception] = []

    def publish():
        try:
            store.publish("w", empty_graph(), None)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    def touch(i: int):
        try:
            store.update_meta("w", name=f"Name {i}")
            store.set_active("w", 1)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=publish) for _ in range(8)] + [
        threading.Thread(target=touch, args=(i,)) for i in range(8)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert [v.version for v in store.versions("w")] == list(range(1, 10))
    assert store.meta("w").active_version == 1  # no lost update between set_active and update_meta


# ---- hub counts agree with the board ----------------------------------------------------------------


def test_counts_ignore_runs_of_another_workflow_like_the_board(tmp_path, monkeypatch):
    monkeypatch.setenv("MIFAL_HOME", str(tmp_path / "home"))
    from engine_stubs import make_repo

    root = tmp_path / "r"
    make_repo(root)
    hub = Hub(open_home(), start_runtime=False)
    run(hub.add(AddRepoRequest(path=str(root), explore=False)))
    ctx = hub.get("r")
    ctx.workflows.create(meta("second"), ctx.workflows.version("default", 1).graph)
    ctx.workflows.set_active("second", 1)
    with Session(ctx.engine) as s:
        # failed on `default`, then moved to `second` (its Backlog there): not a failure of `second`
        s.add(IssueRow(number=1, labels_json="[]", workflow_id="second"))
        s.add(RunRow(ticket="1", seq=1, kind="issue", status="failed", issue_number=1, workflow_id="default"))
        s.commit()
    by = {w.workflow: w for w in hub.summary("r").workflows}
    assert (by["second"].backlog, by["second"].failed) == (1, 0)

    class _Rt:
        index = None

        def status(self):
            from mifal.schemas import RuntimeStatus

            return RuntimeStatus(state="running", repo=None)

    board = build_board(ctx.project, ctx.engine, _Rt(), "second")
    assert [c.column for c in board.cards if c.number == 1] == ["backlog"]
    run(hub.stop())


# ---- drain ----------------------------------------------------------------------------------------


def test_drain_removes_the_trigger_of_a_ready_issue_without_a_run(tmp_path):
    async def main():
        h = Harness(tmp_path)
        h.add_workflow("other")  # also listens for mifal:ready
        await h.rt.start()
        n = h.issue(labels=())
        await h.rt.claim_issue(n, "default")
        h.gh.add_labels(n, ["mifal:ready"])  # put in Ready on GitHub, the run not queued yet
        with Session(h.engine) as s:
            r = s.get(IssueRow, n)
            r.labels_json = json.dumps(h.gh.labels_of(n))
            s.add(r)
            s.commit()
        await h.rt.set_active_version("default", None)
        assert "mifal:ready" not in h.gh.labels_of(n) and "mifal:wf:default" not in h.gh.labels_of(n)
        await h.rt.sync_now()  # not routed to `other` by its (removed) trigger label
        assert h.paths.list_seqs(str(n)) == []
        await h.rt.stop()

    run(main())


# ---- feedback re-claims ---------------------------------------------------------------------------


def test_feedback_after_a_drain_reclaims_the_issue_for_its_workflow(tmp_path):
    async def main():
        h = Harness(tmp_path)
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        await h.rt.set_active_version("default", None)
        await h.rt.sync_now()
        with Session(h.engine) as s:
            assert s.get(IssueRow, n).workflow_id is None  # drained
        await h.rt.set_active_version("default", 1)
        h.gh.add_review(h.gh.state.prs[0].number, "CHANGES_REQUESTED", author="alice", body="redo")
        await h.run_to_idle()
        assert h.record(n).kind == "feedback"
        with Session(h.engine) as s:
            assert s.get(IssueRow, n).workflow_id == "default"  # on its board, not in every backlog
        await h.rt.sync_now()
        assert "mifal:wf:default" in h.gh.labels_of(n)
        await h.rt.stop()

    run(main())


# ---- API shapes -----------------------------------------------------------------------------------


def test_create_existing_workflow_says_workflow_exists(client):
    body = {"id": "default", "name": "X", "description": "d", "type": "dev", "source": "empty"}
    r = client.post(f"{R}/workflows", json=body)
    assert r.status_code == 409 and r.json()["reason"] == "workflow_exists"


def test_return_to_backlog_from_an_inactive_workflow_is_409_not_500(project, web_dist):
    holder: list = []
    with app_client(project, web_dist, runtime_factory=stub_factory(holder)) as c:
        WorkflowStore(project).create(meta("idle"), empty_graph())
        r = c.post(f"{R}/issues/1/move", json={"to": "backlog", "workflow": "idle"})
        assert r.status_code == 409 and r.json()["reason"] == "workflow_inactive"


def test_runtime_status_and_board_have_no_phase3_fields(client):
    rt = client.get(f"{R}/runtime").json()
    assert "active_factory" not in rt and rt["active_workflows"] == ["default"]
    board = client.get(f"{R}/workflows/default/board").json()
    assert "active_factory" not in board and board["workflow"] == "default"
    for path in ("/board", "/factories", "/runtime/active-factory"):
        assert client.get(f"{R}{path}").status_code == 404


# ---- reads racing a delete (e2e: GET /workflows/{id} answered 500 FileNotFoundError) ----------------------


def test_get_workflow_deleted_mid_read_is_404(client, project, monkeypatch):
    store = WorkflowStore(project)
    store.create(meta("gone"), empty_graph())
    real = WorkflowStore.versions

    def delete_then_read(self, wid):  # the DELETE lands after the meta read, before the version listing
        if wid == "gone" and self.dir(wid).exists():
            import shutil

            shutil.rmtree(self.dir(wid))
        return real(self, wid)

    monkeypatch.setattr(WorkflowStore, "versions", delete_then_read)
    r = client.get(f"{R}/workflows/gone")
    assert r.status_code == 404, r.text
    store.create(meta("gone"), empty_graph())
    r = client.get(f"{R}/workflows")  # the list skips it instead of failing
    assert r.status_code == 200 and "gone" not in {w["meta"]["id"] for w in r.json()}


def test_store_reads_never_leak_file_errors_during_concurrent_deletes(project):
    store = WorkflowStore(project)
    stop = threading.Event()
    leaked: list[BaseException] = []

    def churn():
        while not stop.is_set():
            try:
                store.create(meta("w"), empty_graph())
                store.publish("w", empty_graph(), None)
                store.delete("w")
            except (WorkflowNotFound, FileExistsError):
                pass

    def read():
        from mifal.workflows import VersionNotFound

        while not stop.is_set():
            for fn in (store.meta, store.versions, store.latest, store.draft, store.active, lambda w: store.version(w, 1)):
                try:
                    fn("w")
                except (WorkflowNotFound, VersionNotFound):
                    pass
                except BaseException as exc:  # noqa: BLE001
                    leaked.append(exc)
            store.list()
            store.ids()

    threads = [threading.Thread(target=churn), threading.Thread(target=read), threading.Thread(target=read)]
    for t in threads:
        t.start()
    threading.Event().wait(1.5)
    stop.set()
    for t in threads:
        t.join()
    assert leaked == []


# ---- mutations never wait for a sync pass (e2e: add/rename/deactivate stalled 30-90 s while runs were active) ----


class SlowList:
    """A GitHub port whose issue listing is held until the test releases `gate` (a real repo: a pass is a minute of
    REST calls). The test says when the pass ends, so no mutation is judged by seconds, only by "answered before the
    pass finished"."""

    def __init__(self, inner, gate: threading.Event) -> None:
        self.inner, self.gate = inner, gate
        self.held = threading.Event()  # a pass is waiting on the gate

    def list_open_issues(self, limit: int = 200):
        snapshot = self.inner.list_open_issues(limit)  # taken now, returned late: stale by then
        if not self.gate.is_set():
            self.held.set()
        assert self.gate.wait(120), "the test never released the sync pass"
        return snapshot

    def __getattr__(self, name):
        return getattr(self.inner, name)


def test_issue_mutations_and_drain_do_not_wait_for_a_sync_pass_nor_get_clobbered_by_it(tmp_path):
    async def main():
        from mifal.runtime.ports import Ports

        h = Harness(tmp_path)
        h.add_workflow("other", "mifal:other")
        h.add_workflow("spare", "mifal:spare")
        await h.rt.start()
        a = h.issue("Move me", labels=())
        b = h.issue("Claim me", labels=())
        await h.rt.sync_now()
        gate = threading.Event()
        h.rt.ports = Ports(github=SlowList(h.gh, gate), git=h.git, agents=h.agents, checks=h.checks, fake=True)
        sync = asyncio.create_task(h.rt.sync_now())
        await asyncio.sleep(0.3)  # the pass holds the sync lock, its snapshot predates what follows
        from mifal.schemas import MoveIssueRequest

        async def mutations():
            await h.rt.move_issue(a, MoveIssueRequest(to="ready", workflow="other"))
            await h.rt.claim_issue(b, "spare")
            await h.rt.set_active_version("default", None)

        try:
            # the order of events, not seconds: the pass is held on the gate, so a mutation that waited for it never ends
            await asyncio.wait_for(mutations(), limit(30))
            assert not sync.done(), "mutations waited for the sync pass"
        finally:
            gate.set()
        await sync
        with Session(h.engine) as s:
            ra, rb = s.get(IssueRow, a), s.get(IssueRow, b)
            # the stale snapshot (no claim labels, no trigger) did not undo the moves
            assert ra.workflow_id == "other" and rb.workflow_id == "spare"
        assert h.paths.list_seqs(str(a)) == [1] and h.record(a).workflow_id == "other"  # queued once, on `other`
        assert h.paths.list_seqs(str(b)) == []
        await h.rt.sync_now()  # the next pass, with a fresh snapshot, agrees
        with Session(h.engine) as s:
            assert s.get(IssueRow, a).workflow_id == "other" and s.get(IssueRow, b).workflow_id == "spare"
        assert "mifal:wf:other" in h.gh.labels_of(a) and "mifal:wf:spare" in h.gh.labels_of(b)
        await h.rt.stop()

    run(main())


def test_hub_and_workflow_mutations_answer_fast_while_a_run_is_active_and_a_sync_is_slow(tmp_path, monkeypatch):
    import time

    from engine_stubs import make_repo, slow
    from fastapi.testclient import TestClient

    from mifal.app import create_app
    from mifal.runtime.engine import Runtime
    from mifal.runtime.ports import Ports

    monkeypatch.setenv("MIFAL_POLL_INTERVAL_S", "1")
    h = Harness(tmp_path / "h", responses=[slow("Coder", 8)])
    h.add_workflow("spare", "mifal:spare")
    gate = threading.Event()
    gate.set()  # open: the first passes find the issue and start the run
    held = SlowList(h.gh, gate)
    slow_ports = Ports(github=held, git=h.git, agents=h.agents, checks=h.checks, fake=True)

    def factory(ctx, slots, mode):
        if ctx.project.root.resolve() != h.root.resolve():
            return Runtime(ctx.project, ctx.engine, ctx.bus, mode=mode, ports=Ports(github=None, git=None, agents=None, checks=None, fake=True), slots=slots, repo_id=ctx.id, loops=())  # type: ignore[arg-type]
        rt = Runtime(ctx.project, ctx.engine, ctx.bus, mode=mode, ports=slow_ports, slots=slots, repo_id=ctx.id, loops=("sync", "scheduler"))
        rt.comment_debounce_s, rt.watch_interval_s, rt.tick_s = 0.0, 0.05, 0.05
        return rt

    other = tmp_path / "other"
    make_repo(other)
    with TestClient(create_app(runtime_factory=factory, web_dist=tmp_path)) as c:
        try:
            assert c.post("/api/repos", json={"path": str(h.root), "id": "main", "explore": False}).status_code == 201
            n = h.issue()
            deadline = time.monotonic() + limit(20)
            while c.get("/api/repos/main/runtime").json()["running"] == 0:
                assert time.monotonic() < deadline, "the run never started"
                time.sleep(0.1)

            gate.clear()  # from here the next pass is held
            deadline = time.monotonic() + limit(20)
            while not held.held.is_set():
                assert time.monotonic() < deadline, "no sync pass started"
                time.sleep(0.05)
            # the sync pass is held on the gate: each mutation must answer while it is still held (order, not seconds)
            r = c.post("/api/repos", json={"path": str(other), "id": "other", "explore": False})
            assert r.status_code == 201 and not gate.is_set()
            r = c.patch("/api/repos/other", json={"id": "other2"})
            assert r.status_code == 200 and not gate.is_set()
            r = c.put("/api/repos/main/workflows/spare/active", json={"version": None})
            assert r.status_code == 200 and not gate.is_set()
            r = c.post(f"/api/repos/main/issues/{n + 100}/claim", json={"workflow": "default"})
            assert not gate.is_set()  # an unknown issue: answered (404/502) without waiting for the slow sync pass
        finally:
            gate.set()


def test_registry_operations_do_not_queue_behind_busy_runtime_threads(tmp_path, monkeypatch):
    """Runs park threads in `asyncio.to_thread` (git, gh, a fake GitHub's file lock). Even with every default thread
    taken, adding / renaming a repo answers at once: the hub has its own threads (and a larger default pool)."""
    from engine_stubs import make_repo

    from mifal.hub import IO_WORKERS
    from mifal.schemas import UpdateRepoRequest

    monkeypatch.setenv("MIFAL_HOME", str(tmp_path / "home"))
    root = tmp_path / "r"
    make_repo(root)

    async def main():
        hub = Hub(open_home(), start_runtime=False)
        await hub.start()
        release = threading.Event()
        parked = [asyncio.create_task(asyncio.to_thread(release.wait, 30)) for _ in range(IO_WORKERS + 4)]
        await asyncio.sleep(0.2)
        try:
            # a fixed deadline well under the 30 s the parked threads wait: an operation queued behind them never answers
            await asyncio.wait_for(hub.add(AddRepoRequest(path=str(root), explore=False)), 20)
            await asyncio.wait_for(hub.update("r", UpdateRepoRequest(id="r2")), 20)
        finally:
            release.set()
            await asyncio.gather(*parked)
            await hub.stop()

    run(main())
