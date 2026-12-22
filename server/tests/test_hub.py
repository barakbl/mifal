from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path

import pytest

from mifal.home import (
    dispose_home_engines,
    get_last_repo,
    open_home,
    save_global_settings,
)
from mifal.hub import (
    Hub,
    RepoConflictError,
    RepoInvalid,
    RepoNotFound,
    RepoUnavailable,
    _display,
    complete_path,
    inspect_path,
    suggest_repo_id,
)
from mifal.schemas import AddRepoRequest, GlobalSettings, UpdateRepoRequest


def mk_repo(root: Path, remote: str | None = "git@github.com:o/r.git") -> Path:
    root.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    if remote:
        subprocess.run(["git", "-C", str(root), "remote", "add", "origin", remote], check=True)
    return root.resolve()


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("MIFAL_HOME", str(tmp_path / "home"))
    hubs: list[Hub] = []
    init = Hub.__init__

    def track(self, *args, **kwargs):
        init(self, *args, **kwargs)
        hubs.append(self)

    monkeypatch.setattr(Hub, "__init__", track)
    yield open_home()
    for hub in hubs:  # a hub the test never stopped keeps its `mifal-hub` threads: no thread may outlive the test
        if hub._pool is not None:
            hub._pool.shutdown(wait=True)
    dispose_home_engines()


def make_hub(home, **kw) -> Hub:
    kw.setdefault("start_runtime", False)
    return Hub(home, **kw)


def add(hub, path, **kw):
    return asyncio.run(hub.add(AddRepoRequest(path=str(path), explore=False, **kw)))


def test_suggest_repo_id():
    assert suggest_repo_id("My Repo!", set()) == "my-repo"
    assert suggest_repo_id("bblog", {"bblog", "bblog-2"}) == "bblog-3"
    assert suggest_repo_id("###", set()) == "repo"
    assert len(suggest_repo_id("x" * 80, set())) <= 40


def test_inspect_and_complete(tmp_path, home, monkeypatch):
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.resolve().parent))  # a scratch dir inside a checkout is not that repo
    repo = mk_repo(tmp_path / "dev" / "Blog")
    (repo / "sub").mkdir()
    (tmp_path / "dev" / "plain").mkdir()
    (tmp_path / "dev" / ".hidden").mkdir()
    i = inspect_path(str(repo))
    assert i.is_git and i.github == "o/r" and i.git_root == str(repo) and i.error is None
    assert i.suggested_id == "blog" and i.suggested_name == "Blog" and not i.has_mifal
    sub = inspect_path(str(repo / "sub"))
    assert sub.git_root == str(repo) and _display(repo) in (sub.error or "")
    assert "not a git" in (inspect_path(str(tmp_path / "dev" / "plain")).error or "")
    assert inspect_path(str(tmp_path / "nope")).exists is False
    c = complete_path(str(tmp_path / "dev") + "/")
    assert [e.name for e in c.entries] == ["Blog", "plain"] and c.entries[0].is_git
    assert [e.name for e in complete_path(str(tmp_path / "dev" / "b")).entries] == ["Blog"]
    assert [e.name for e in complete_path(str(tmp_path / "dev" / ".h")).entries] == [".hidden"]
    assert complete_path(str(tmp_path / "nothing" / "x")).entries == []


def test_add_list_duplicates(tmp_path, home):
    a = mk_repo(tmp_path / "a")
    b = mk_repo(tmp_path / "b", "https://github.com/O/R.git")
    c = mk_repo(tmp_path / "c", None)
    hub = make_hub(home)
    res = add(hub, a)
    assert res.repo.id == "a" and res.repo.github == "o/r" and (a / ".mifal" / "workflows" / "default" / "workflow.yaml").is_file()
    with pytest.raises(RepoConflictError) as e:
        add(hub, a)
    assert e.value.reason == "path" and e.value.repo_id == "a"
    with pytest.raises(RepoConflictError) as e:
        add(hub, b)
    assert e.value.reason == "github"
    with pytest.raises(RepoInvalid):
        add(hub, tmp_path)
    (a / "sub").mkdir()
    with pytest.raises(RepoInvalid) as e2:
        add(hub, a / "sub")
    assert _display(a) in str(e2.value)
    r = add(hub, c, id="other", name="Other")
    assert r.repo.position == 1 and r.repo.name == "Other" and r.repo.github is None
    with pytest.raises(RepoConflictError):
        add(hub, mk_repo(tmp_path / "d", None), id="a")
    assert hub.ids() == ["a", "other"]
    assert [x.id for x in hub.summaries().repos] == ["a", "other"]


def test_never_started_hub_and_only(tmp_path, home):
    a = mk_repo(tmp_path / "a")
    add(make_hub(home), a)
    hub = make_hub(home, only=set())
    assert hub.ids() == []
    r = add(hub, mk_repo(tmp_path / "b", None))
    assert hub.ids() == ["b"] and hub.get("b").id == "b"
    fresh = make_hub(home)
    assert fresh.summary("a").state == "ok" and fresh.state("a") == ("ok", None)
    shutil.rmtree(a)
    assert fresh.state("a")[0] == "missing"
    assert fresh.summaries().repos[0].state == "missing"
    with pytest.raises(RepoUnavailable):
        fresh.get("a")
    with pytest.raises(RepoNotFound):
        fresh.get("zzz")
    asyncio.run(fresh.update("a", UpdateRepoRequest(name="Renamed")))
    asyncio.run(fresh.remove("a"))
    assert fresh.ids() == ["b"] and r.repo.id == "b"


def test_health_missing_and_revive(tmp_path, home):
    async def main():
        a = mk_repo(tmp_path / "a")
        hub = make_hub(home)
        await hub.add(AddRepoRequest(path=str(a), explore=False))
        await hub.start()
        assert hub.get("a")
        moved = tmp_path / "moved"
        a.rename(moved)
        await hub.check_health()
        assert hub.state("a")[0] == "missing" and hub.contexts() == []
        with pytest.raises(RepoUnavailable):
            hub.get("a")
        moved.rename(a)
        await hub.check_health()
        assert hub.state("a") == ("ok", None) and hub.get("a")
        shutil.rmtree(a / ".git")
        await hub.check_health()
        assert hub.state("a")[0] == "not_git"
        await hub.stop()

    asyncio.run(main())


def test_update_rename_relocate_reorder(tmp_path, home):
    async def main():
        a = mk_repo(tmp_path / "a")
        b = mk_repo(tmp_path / "b", "git@github.com:o/b.git")
        hub = make_hub(home)
        await hub.add(AddRepoRequest(path=str(a), explore=False))
        await hub.add(AddRepoRequest(path=str(b), explore=False))
        await hub.start()
        hub.set_last_repo("a")
        s = await hub.update("a", UpdateRepoRequest(id="alpha", name="Alpha"))
        assert s.id == "alpha" and s.name == "Alpha" and hub.get("alpha").name == "Alpha"
        assert get_last_repo(home) == "alpha" and hub.ids() == ["alpha", "b"]
        with pytest.raises(RepoConflictError) as e:
            await hub.update("alpha", UpdateRepoRequest(id="b"))
        assert e.value.reason == "id"
        with pytest.raises(ValueError):
            UpdateRepoRequest(id="Bad_Id")
        await hub.update("b", UpdateRepoRequest(position=0))
        assert hub.ids() == ["b", "alpha"]
        assert [r.position for r in hub.summaries().repos] == [0, 1]
        # relocate: same remote ok, different remote rejected, taken path conflicts
        new = tmp_path / "a2"
        shutil.copytree(a, new)
        out = await hub.update("alpha", UpdateRepoRequest(path=str(new)))
        assert out.path == str(new.resolve()) and hub.get("alpha").project.root == new.resolve()
        other = mk_repo(tmp_path / "x", "git@github.com:z/z.git")
        with pytest.raises(RepoInvalid):
            await hub.update("alpha", UpdateRepoRequest(path=str(other)))
        with pytest.raises(RepoConflictError):
            await hub.update("alpha", UpdateRepoRequest(path=str(b)))
        await hub.stop()

    asyncio.run(main())


def test_remove_and_last_repo(tmp_path, home):
    async def main():
        a = mk_repo(tmp_path / "a")
        hub = make_hub(home)
        await hub.add(AddRepoRequest(path=str(a), explore=False))
        await hub.start()
        with pytest.raises(RepoNotFound):
            hub.set_last_repo("nope")
        hub.set_last_repo("a")
        assert hub.summaries().last_repo == "a"
        await hub.remove("a")
        assert hub.ids() == [] and get_last_repo(home) is None and (a / ".mifal").is_dir()
        with pytest.raises(RepoNotFound):
            await hub.remove("a")
        await hub.stop()

    asyncio.run(main())


def test_summary_counts_and_runs_active(tmp_path, home):
    from sqlmodel import Session

    from mifal.db import IssueRow, RunRow

    async def main():
        a = mk_repo(tmp_path / "a")
        hub = make_hub(home)
        await hub.add(AddRepoRequest(path=str(a), explore=False))
        await hub.start()
        ctx = hub.get("a")
        with Session(ctx.engine) as s:
            for n, labels in [(1, "[]"), (2, '["mifal:ready"]'), (3, "[]"), (4, "[]"), (5, "[]"), (6, "[]")]:
                s.add(IssueRow(number=n, labels_json=labels, workflow_id=None if n == 1 else "default"))
            s.add(RunRow(ticket="3", seq=1, kind="issue", status="running", issue_number=3))
            s.add(RunRow(ticket="4", seq=1, kind="issue", status="failed", issue_number=4))
            s.add(RunRow(ticket="5", seq=1, kind="issue", status="succeeded", issue_number=5, pr_number=9))
            s.add(RunRow(ticket="6", seq=1, kind="issue", status="succeeded", issue_number=6))
            s.commit()
        summary = hub.summary("a")
        c = summary.counts
        assert (c.backlog, c.ready, c.running, c.failed, c.in_review, c.done) == (0, 1, 1, 1, 1, 0 + 1)
        assert c.to_triage == 1  # #1 has no board and no run
        [w] = summary.workflows
        assert (w.workflow, w.type, w.active_version) == ("default", "dev", 1)
        assert (w.backlog, w.ready, w.running, w.failed, w.in_review, w.done) == (0, 1, 1, 1, 1, 1)
        assert hub.summaries().max_concurrent_total == GlobalSettings().max_concurrent_total
        save_global_settings(home, GlobalSettings(max_concurrent_total=2))
        assert hub.summaries().max_concurrent_total == 2
        with Session(ctx.engine) as s:
            s.add(RunRow(ticket="7", seq=1, kind="issue", status="queued", issue_number=7))
            s.commit()
        with pytest.raises(RepoConflictError) as e:
            await hub.remove("a")
        assert e.value.reason == "runs_active"
        await hub.stop()

    asyncio.run(main())


# -- QA regressions -------------------------------------------------------------------------------


def test_only_hub_checks_conflicts_against_every_repo(tmp_path, home):
    """`only` narrows what a hub runs, never what counts as taken (a duplicate path was a raw IntegrityError)."""
    a = mk_repo(tmp_path / "a")
    add(make_hub(home), a)
    hub = make_hub(home, only=set())
    with pytest.raises(RepoConflictError) as e:
        add(hub, a)
    assert e.value.reason == "path" and e.value.repo_id == "a"
    with pytest.raises(RepoConflictError) as e:
        add(hub, mk_repo(tmp_path / "dup", "https://github.com/o/r"))
    assert e.value.reason == "github"
    with pytest.raises(RepoConflictError) as e:
        add(hub, mk_repo(tmp_path / "x", None), id="a")
    assert e.value.reason == "id"
    assert inspect_path(str(a), hub).conflict is not None
    b = add(hub, mk_repo(tmp_path / "b", None))
    assert b.repo.position == 1  # after every registered repo, not just the selected ones
    asyncio.run(hub.update("b", UpdateRepoRequest(position=0)))
    assert [(r.id, r.position) for r in make_hub(home).summaries().repos] == [("b", 0), ("a", 1)]
    asyncio.run(hub.update("b", UpdateRepoRequest(id="bee")))
    assert hub.ids() == ["bee"]  # the renamed repo stays selected


def test_registry_changes_from_another_process_are_picked_up(tmp_path, home):
    """`mifal repo remove/rename` while a server runs: the server's health check closes the stale context."""

    async def main():
        a = mk_repo(tmp_path / "a")
        b = mk_repo(tmp_path / "b", None)
        server = make_hub(home)
        await server.add(AddRepoRequest(path=str(a), explore=False))
        await server.add(AddRepoRequest(path=str(b), explore=False))
        await server.start()
        cli = make_hub(home)
        await cli.update("a", UpdateRepoRequest(id="alpha", name="Alpha"))
        await cli.remove("b")
        await server.check_health()
        assert [c.id for c in server.contexts()] == ["alpha"] and server.get("alpha").name == "Alpha"
        with pytest.raises(RepoNotFound):
            server.get("a")
        with pytest.raises(RepoNotFound):
            server.get("b")
        await server.stop()

    asyncio.run(main())


def test_relocating_a_missing_repo_reopens_it(tmp_path, home):
    async def main():
        a = mk_repo(tmp_path / "a")
        hub = make_hub(home)
        await hub.add(AddRepoRequest(path=str(a), explore=False))
        await hub.start()
        moved = tmp_path / "moved"
        a.rename(moved)
        await hub.check_health()
        with pytest.raises(RepoUnavailable):
            hub.get("a")
        await hub.update("a", UpdateRepoRequest(path=str(moved)))
        assert hub.get("a").project.root == moved.resolve()  # immediately, not after the next health tick
        await hub.stop()

    asyncio.run(main())


def test_broken_repo_never_blocks_the_hub(tmp_path, home):
    async def main():
        a = mk_repo(tmp_path / "a")
        b = mk_repo(tmp_path / "b", None)
        hub = make_hub(home)
        await hub.add(AddRepoRequest(path=str(a), explore=False))
        await hub.add(AddRepoRequest(path=str(b), explore=False))
        (a / ".mifal" / "config.yaml").write_text("runtime: [unclosed\n")
        fresh = make_hub(home)
        await fresh.start()  # must not raise
        assert [c.id for c in fresh.contexts()] == ["b"]
        state, detail = fresh.state("a")
        assert state == "missing" and "could not be opened" in (detail or "")
        assert fresh.summary("a").state == "missing"
        (a / ".mifal" / "config.yaml").write_text("{}\n")
        await fresh.check_health()
        assert fresh.get("a") and fresh.state("a") == ("ok", None)
        await fresh.stop()

    asyncio.run(main())


def test_add_with_invalid_config_yaml_is_a_clear_error(tmp_path, home):
    a = mk_repo(tmp_path / "a")
    (a / ".mifal").mkdir()
    (a / ".mifal" / "config.yaml").write_text("runtime: [unclosed\n")
    with pytest.raises(RepoInvalid) as e:
        add(make_hub(home), a)
    assert "not valid YAML" in str(e.value)


def test_remove_from_unopened_hub_respects_a_live_engine(tmp_path, home):
    """`mifal repo remove` (a hub that never opened the repo) must still refuse while its engine runs runs."""
    import json
    import os
    import socket

    from sqlmodel import Session

    from mifal.db import RunRow, create_tables, make_engine

    a = mk_repo(tmp_path / "a")
    add(make_hub(home), a)
    engine = make_engine(a / ".mifal" / "mifal.db")
    create_tables(engine)
    with Session(engine) as s:
        s.add(RunRow(ticket="7", seq=1, kind="issue", status="running", issue_number=7))
        s.commit()
    engine.dispose()
    lock = a / ".mifal" / "runtime" / ".lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    cli = make_hub(home)
    lock.write_text(json.dumps({"pid": os.getpid(), "host": socket.gethostname(), "mode": "ui", "started_at": "x"}))
    with pytest.raises(RepoConflictError) as e:
        asyncio.run(cli.remove("a"))
    assert e.value.reason == "runs_active"
    # a stale "running" row without a live engine does not block removal (recovery fixes it on the next start)
    lock.write_text(json.dumps({"pid": 2**22 + 12345, "host": socket.gethostname(), "mode": "ui", "started_at": "x"}))
    asyncio.run(cli.remove("a"))
    assert cli.ids() == []


def test_positions_stay_contiguous_after_remove(tmp_path, home):
    """The web reorders with `position` = target list index, so stored positions must equal list indexes."""
    hub = make_hub(home)
    for n in ("a", "b", "c"):
        add(hub, mk_repo(tmp_path / n, None))
    asyncio.run(hub.remove("b"))
    assert [(r.id, r.position) for r in hub.summaries().repos] == [("a", 0), ("c", 1)]
    asyncio.run(hub.update("a", UpdateRepoRequest(position=1)))
    assert hub.ids() == ["c", "a"]


def test_get_refuses_a_vanished_repo_and_reopens_it_on_demand(tmp_path, home):
    async def main():
        a = mk_repo(tmp_path / "a")
        hub = make_hub(home)
        await hub.add(AddRepoRequest(path=str(a), explore=False))
        await hub.start()
        moved = tmp_path / "moved"
        a.rename(moved)
        with pytest.raises(RepoUnavailable):  # before any health tick
            hub.get("a")
        for _ in range(50):  # the on-demand check closes it
            await asyncio.sleep(0.02)
            if not hub.contexts():
                break
        assert hub.contexts() == []
        moved.rename(a)
        with pytest.raises(RepoUnavailable) as e:
            hub.get("a")
        assert "reopened" in str(e.value)
        for _ in range(50):
            await asyncio.sleep(0.02)
            if hub.contexts():
                break
        assert hub.get("a").id == "a"
        await hub.stop()

    asyncio.run(main())


def test_rename_keeps_the_runtime_running(tmp_path, home):
    """Renaming must not stop the repo's engine (that would interrupt real agent runs); events and slots follow."""
    from api_helpers import StubRuntime

    made: list[StubRuntime] = []

    def factory(ctx, slots, mode):
        rt = StubRuntime(ctx.project, ctx.engine, ctx.bus)
        rt.repo_key = ctx.id  # type: ignore[attr-defined]
        made.append(rt)
        return rt

    async def main():
        a = mk_repo(tmp_path / "a")
        hub = Hub(home, runtime_factory=factory)
        await hub.add(AddRepoRequest(path=str(a), explore=False))
        await hub.start()
        rt = hub.get("a").runtime
        hub.slots.acquire("a", 1)
        q = hub.bus.subscribe()
        await hub.update("a", UpdateRepoRequest(id="alpha"))
        ctx = hub.get("alpha")
        assert ctx.runtime is rt and not rt.stopped and rt.repo_key == "alpha"
        assert hub.slots.held("alpha") == 1 and hub.slots.held("a") == 0
        ctx.bus.board()
        events = [q.get_nowait() for _ in range(q.qsize())]
        assert {"type": "board", "workflow": None, "repo": "alpha"} in events
        # renamed by another process: the server re-keys on its health check, still without a restart
        await make_hub(home).update("alpha", UpdateRepoRequest(id="beta"))
        await hub.check_health()
        assert hub.get("beta").runtime is rt and not rt.stopped and len(made) == 1
        await hub.stop()

    asyncio.run(main())


def test_list_survives_concurrent_renames(tmp_path, home):
    """`GET /api/repos` runs in a worker thread while PATCH renames land: a row read first and gone a moment later
    must not turn the whole list into a 404."""
    hub = make_hub(home)
    add(hub, mk_repo(tmp_path / "a"))
    row = hub._all_rows()[0]
    asyncio.run(hub.update("a", UpdateRepoRequest(id="b")))
    summary = hub._summary(row)  # the stale row (id "a") is summarized from what was read, no second lookup
    assert summary.id == "a" and summary.state == "ok"


def test_add_activates_the_default_workflow_once(tmp_path, home):
    """A new repo's board is usable right away; an existing choice is never replaced."""
    hub = make_hub(home)
    res = add(hub, mk_repo(tmp_path / "a"))
    assert "Activated the 'default' workflow" in res.notes
    ctx = hub.get("a")
    assert ctx.workflows.meta("default").active_version == 1
    b = mk_repo(tmp_path / "b", None)
    add(make_hub(home), b)
    asyncio.run(make_hub(home).remove("b"))
    from mifal.config import load_project
    from mifal.workflows import WorkflowStore

    store = WorkflowStore(load_project(b))
    store.set_active("default", None)
    store.create(store.meta("default").model_copy(update={"id": "mine", "name": "Mine"}), store.version("default", 1).graph)
    store.set_active("mine", 1)
    res = add(make_hub(home), b)  # re-added: keeps "mine"
    assert not any("Activated" in n for n in res.notes)
    assert store.meta("default").active_version is None and store.meta("mine").active_version == 1


def test_summary_workflows_are_per_active_workflow(tmp_path, home):
    from sqlmodel import Session

    from mifal.db import IssueRow, RunRow

    hub = make_hub(home)
    add(hub, mk_repo(tmp_path / "a"))
    ctx = hub.get("a")
    ctx.workflows.create(
        ctx.workflows.meta("default").model_copy(update={"id": "second", "name": "Second", "filter_labels": ["bug"], "backlog": "all"}),
        ctx.workflows.version("default", 1).graph,
    )
    ctx.workflows.set_active("second", 1)
    ctx.workflows.create(
        ctx.workflows.meta("default").model_copy(update={"id": "off", "name": "Off"}),
        ctx.workflows.version("default", 1).graph,
    )
    with Session(ctx.engine) as s:
        s.add(IssueRow(number=1, labels_json="[]"))
        s.add(IssueRow(number=2, labels_json='["bug"]'))
        s.add(IssueRow(number=3, labels_json="[]", workflow_id="second"))
        s.add(RunRow(ticket="3", seq=1, kind="issue", status="running", issue_number=3))
        s.add(IssueRow(number=4, labels_json="[]", workflow_id="off"))
        s.commit()
    summary = hub.summary("a")
    by = {w.workflow: w for w in summary.workflows}
    assert set(by) == {"default", "second"}  # inactive workflows have no counts
    assert (by["default"].backlog, by["default"].running) == (0, 0)  # an unclaimed ticket is on the Triage page
    assert (by["second"].backlog, by["second"].running) == (1, 1)  # `backlog: all`, filter_labels: only #2 has "bug"
    assert (summary.counts.backlog, summary.counts.to_triage, summary.counts.running) == (0, 2, 1)


def test_the_loops_of_an_engine_are_named_and_an_unknown_name_is_an_error():
    from mifal.runtime.engine import LOOPS, loop_names

    assert loop_names(True) == set(LOOPS) and loop_names(False) == loop_names(()) == frozenset()
    assert loop_names(("sync", "merge")) == {"sync", "merge"} and loop_names("scheduler") == {"scheduler"}
    with pytest.raises(ValueError, match="unknown loop.*mrege"):  # a typo must not start an engine that stands still
        loop_names(("mrege",))


@pytest.mark.parametrize("background", [True, False])
def test_background_off_starts_no_loops(tmp_path, home, monkeypatch, background):
    from mifal.runtime.engine import LOOPS

    monkeypatch.setenv("MIFAL_FAKE", "1")
    repo = mk_repo(tmp_path / "dev" / "blog")

    async def go():
        hub = make_hub(home, start_runtime=True, background=background)
        await hub.add(AddRepoRequest(path=str(repo), explore=False))
        await hub.start()
        try:
            hub_tasks = {t.get_name() for t in asyncio.all_tasks() if t.get_name().startswith("mifal-hub-")}
            runtime = hub.get(next(iter(hub.ids()))).runtime
            return hub_tasks, list(runtime._loops)
        finally:
            await hub.stop()

    hub_tasks, loops = asyncio.run(go())
    if background:
        assert {"mifal-hub-health", "mifal-hub-attention"} <= hub_tasks
        assert {t.get_coro().__name__ for t in loops} == {method for method, _ in LOOPS.values()}  # a server runs them all
    else:
        assert hub_tasks == set() and loops == []


def test_to_triage_counts_a_ticket_with_an_old_run_like_the_triage_page(tmp_path, home):
    from datetime import datetime, timedelta, timezone

    from sqlmodel import Session

    from mifal.db import IssueRow, RunRow, TriageRow

    async def main():
        a = mk_repo(tmp_path / "a")
        hub = make_hub(home)
        await hub.add(AddRepoRequest(path=str(a), explore=False))
        await hub.start()
        ctx = hub.get("a")
        arrived = datetime.now(timezone.utc)
        old = (arrived - timedelta(hours=1)).isoformat()
        new = (arrived + timedelta(hours=1)).isoformat()
        with Session(ctx.engine) as s:
            for n in (1, 2, 3, 4):
                s.add(IssueRow(number=n, labels_json="[]"))
                s.add(TriageRow(number=n, arrived_at=arrived))
            s.add(RunRow(ticket="1", seq=1, kind="issue", status="cancelled", issue_number=1, created_at=old))
            s.add(RunRow(ticket="2", seq=1, kind="issue", status="cancelled", issue_number=2, created_at=new))
            s.add(RunRow(ticket="3", seq=1, kind="issue", status="running", issue_number=3, created_at=old))
            s.commit()
        assert hub.summary("a").counts.to_triage == 2  # #1 (old run) and #4 (no run); #2 and #3 are settled
        await hub.stop()

    asyncio.run(main())
