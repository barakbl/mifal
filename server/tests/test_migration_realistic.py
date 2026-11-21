"""Phase-3 -> phase-4 migration on realistic data, end to end through the hub (docs/workflows.md §8).

The phase-3 repo is produced by really running issues (fake GitHub/agents), then turned back into the exact phase-3
layout: `factories/<name>/factory.yaml` (+ `.draft.yaml`), the phase-3 DB schema (no claim columns, `runs.factory_name`,
the `active_factory` setting), `run.json` with `factory_name` and `factory.yaml` run snapshots, no claim labels on
GitHub. Then the phase-4 hub adds/opens it, and the next syncs must label claims without starting any run.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import sqlite3

import pytest
import yaml
from engine_stubs import Harness
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from mifal.app import create_app
from mifal.db import IssueRow, RepoRow, make_engine, utcnow
from mifal.home import home_engine, open_home
from mifal.hub import Hub, RepoInvalid
from mifal.initialize import migrate_factories
from mifal.runtime.engine import Runtime
from mifal.schemas import AddRepoRequest
from mifal.workflows import WorkflowStore

PHASE3_DDL = """
CREATE TABLE checks (id INTEGER NOT NULL, path VARCHAR NOT NULL, created_at DATETIME NOT NULL,
  missing BOOLEAN NOT NULL, PRIMARY KEY (id));
CREATE UNIQUE INDEX ix_checks_path ON checks (path);
CREATE TABLE issues (number INTEGER NOT NULL, title VARCHAR NOT NULL, body VARCHAR NOT NULL, state VARCHAR NOT NULL,
  url VARCHAR NOT NULL, author VARCHAR, labels_json VARCHAR NOT NULL, assignees_json VARCHAR NOT NULL,
  comments_count INTEGER NOT NULL, created_at VARCHAR NOT NULL, updated_at VARCHAR NOT NULL,
  synced_at DATETIME NOT NULL, queue_pos FLOAT, ready_since DATETIME, PRIMARY KEY (number));
CREATE TABLE runs (id INTEGER NOT NULL, ticket VARCHAR NOT NULL, seq INTEGER NOT NULL, kind VARCHAR NOT NULL,
  status VARCHAR NOT NULL, issue_number INTEGER, factory_name VARCHAR, created_at VARCHAR NOT NULL,
  started_at VARCHAR, finished_at VARCHAR, duration_ms INTEGER, cost_usd FLOAT NOT NULL, error_reason VARCHAR,
  pr_number INTEGER, pr_url VARCHAR, branch VARCHAR, current_json VARCHAR NOT NULL, updated_at DATETIME NOT NULL,
  PRIMARY KEY (id), UNIQUE (ticket, seq));
CREATE TABLE settings ("key" VARCHAR NOT NULL, value_json VARCHAR NOT NULL, PRIMARY KEY ("key"));
CREATE TABLE pr_reviews (review_id INTEGER NOT NULL, pr_number INTEGER NOT NULL, issue_number INTEGER NOT NULL,
  run_ticket VARCHAR, run_seq INTEGER, handled_at DATETIME NOT NULL, PRIMARY KEY (review_id));
CREATE TABLE check_runs (id INTEGER NOT NULL, check_id INTEGER NOT NULL, status VARCHAR NOT NULL, result_json VARCHAR,
  started_at DATETIME, finished_at DATETIME, PRIMARY KEY (id), FOREIGN KEY(check_id) REFERENCES checks (id));
"""


def run(coro):
    return asyncio.run(coro)


def to_phase3(h: Harness, active: str = "default") -> dict[str, list[int]]:
    """Rewrite the (stopped) harness repo into the phase-3 layout; returns {ticket: seqs}."""
    mifal = h.project.mifal_dir
    store = WorkflowStore(h.project)
    graph = store.latest("default").graph.model_dump(mode="json")
    tickets = {t: h.paths.list_seqs(t) for t in h.paths.list_tickets()}
    for t, seqs in tickets.items():
        for seq in seqs:
            d = h.paths.run_dir(t, seq)
            data = json.loads((d / "run.json").read_text())
            data.pop("workflow_version", None)
            data["factory_name"] = "default" if data.pop("workflow_id", None) else None
            (d / "run.json").write_text(json.dumps(data, indent=1))
            if (d / "workflow.yaml").exists():
                (d / "workflow.yaml").rename(d / "factory.yaml")
    shutil.rmtree(mifal / "workflows")
    for name, desc in [("default", "Plan, code, check and review"), ("Review.Flow", "Review only\nsecond line")]:
        f = mifal / "factories" / name
        f.mkdir(parents=True)
        (f / "factory.yaml").write_text(yaml.safe_dump({"schema_version": 1, "name": name, "description": desc, **graph}))
    draft = {"schema_version": 1, "name": "Review.Flow", "description": "", **graph}
    draft["nodes"] = [*draft["nodes"][:-1]]  # an unpublished edit
    (mifal / "factories" / "Review.Flow" / ".draft.yaml").write_text(yaml.safe_dump(draft))
    (mifal / ".gitignore").write_text("runtime/\nmifal.db\nmifal.db-*\nfactories/*/.draft.yaml\n")
    # the phase-3 database: same rows, old schema, the active factory as a setting
    with Session(h.engine) as s:
        issues = list(s.exec(select(IssueRow)).all())
    h.engine.dispose()
    h.project.db_path.unlink()
    con = sqlite3.connect(h.project.db_path)
    con.executescript(PHASE3_DDL)
    for r in issues:
        labels = [x for x in json.loads(r.labels_json) if not x.startswith("mifal:wf:")]
        con.execute(
            "INSERT INTO issues VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (r.number, r.title, r.body, r.state, r.url, r.author, json.dumps(labels), r.assignees_json,
             r.comments_count, r.created_at, r.updated_at, str(r.synced_at), r.queue_pos,
             str(r.ready_since) if r.ready_since else None),
        )
    con.execute("INSERT INTO settings VALUES ('active_factory', ?)", (json.dumps(active),))
    con.execute("INSERT INTO settings VALUES ('runtime_paused', 'true')")
    con.commit()
    con.close()
    for issue in h.gh.state.issues:  # phase 3 never put claim labels on GitHub
        issue.labels = [x for x in issue.labels if not x.startswith("mifal:wf:")]
    return tickets


@pytest.fixture
def phase3_repo(tmp_path):
    h = Harness(tmp_path, responses=[{"match": {"node": "Coder", "issue": 2}, "error": "boom"}])

    async def produce():
        await h.rt.start()
        h.issue("Done one")
        h.issue("Fails")
        await h.run_to_idle()
        closed = h.issue("Closed later")
        await h.run_to_idle()
        h.gh.close_issue(closed)
        await h.rt.pause()
        h.issue("Queued while paused")
        await h.rt.sync_now()
        h.issue("Backlog", labels=())
        await h.rt.sync_now()
        await h.rt.stop()

    run(produce())
    tickets = to_phase3(h)
    return h, tickets, closed_number(h)


def closed_number(h: Harness) -> int:
    return next(i.number for i in h.gh.state.issues if i.state == "closed")


def runtime_factory(h: Harness):
    def make(ctx, slots, mode):
        rt = Runtime(ctx.project, ctx.engine, ctx.bus, mode=mode, ports=h.ports, slots=slots, repo_id=ctx.id)
        rt.comment_debounce_s, rt.watch_interval_s, rt.tick_s = 0.0, 0.05, 0.05
        return rt

    return make


def test_phase3_repo_added_through_the_hub_migrates_and_the_next_sync_only_labels_claims(phase3_repo, tmp_path):
    h, tickets, closed = phase3_repo
    by_title = {i.title: i.number for i in h.gh.state.issues}
    app = create_app(runtime_factory=runtime_factory(h), web_dist=tmp_path)
    with TestClient(app) as c:
        res = c.post("/api/repos", json={"path": str(h.root), "id": "p3", "explore": False})
        assert res.status_code == 201, res.text
        notes = res.json()["notes"]
        assert "Migrated factory 'Review.Flow' to workflow 'review-flow'" in notes
        assert "Activated workflow 'default' (the previously active factory)" in notes
        assert not any(n.startswith("Activated the") for n in notes)  # the hub's auto-activate did not run on top

        wfs = {w["meta"]["id"]: w for w in c.get("/api/repos/p3/workflows").json()}
        assert set(wfs) == {"default", "review-flow"}
        assert wfs["default"]["meta"]["active_version"] == 1 and wfs["default"]["issues"] == []
        rf = wfs["review-flow"]["meta"]
        assert (rf["name"], rf["description"], rf["active_version"]) == ("Review.Flow", "Review only", None)
        assert wfs["review-flow"]["has_draft"]
        detail = c.get("/api/repos/p3/workflows/review-flow").json()
        assert len(detail["draft"]["nodes"]) == len(detail["latest"]["nodes"]) - 1  # the draft, not the version
        mifal = h.project.mifal_dir
        assert not (mifal / "factories").exists() and len(list((mifal / ".backup").glob("factories-*"))) == 1
        assert "workflows/*/.draft.yaml" in (mifal / ".gitignore").read_text()

        # every old run reads as default v1 and its page renders from the factory.yaml snapshot
        for t, seqs in tickets.items():
            for seq in seqs:
                r = c.get(f"/api/repos/p3/runs/{t}/{seq}")
                assert r.status_code == 200, (t, seq, r.text)
                body = r.json()
                assert body["workflow"] is not None and body["columns"]
                assert (body["record"]["workflow_id"], body["record"]["workflow_version"]) == ("default", 1)
                raw = json.loads(h.paths.run_json(t, seq).read_text())
                assert "factory_name" not in raw and raw["workflow_id"] == "default"

        # the syncs: claim labels on the open issues that have runs, no new runs, the closed issue unclaimed
        c.post("/api/repos/p3/sync")
        c.post("/api/repos/p3/sync")
        assert {t: h.paths.list_seqs(t) for t in h.paths.list_tickets()} == tickets
        for title in ("Done one", "Fails", "Queued while paused"):
            assert "mifal:wf:default" in h.gh.labels_of(by_title[title]), title
        assert not any(x.startswith("mifal:wf:") for x in h.gh.labels_of(by_title["Backlog"]))
        assert not any(x.startswith("mifal:wf:") for x in h.gh.labels_of(closed))
        assert "mifal:ready" in h.gh.labels_of(by_title["Queued while paused"])  # still queued, nothing re-triggered

        board = c.get("/api/repos/p3/workflows/default/board").json()
        cols = {card["number"]: card["column"] for card in board["cards"]}
        assert cols == {
            by_title["Done one"]: "done", by_title["Fails"]: "failed", by_title["Queued while paused"]: "ready",
            by_title["Backlog"]: "backlog",
        }
        summary = c.get("/api/repos/p3").json()
        [counts] = summary["workflows"]
        assert (counts["workflow"], counts["ready"], counts["failed"], counts["backlog"]) == ("default", 1, 1, 1)
        assert counts["in_review"] + counts["done"] == 1
        assert c.get("/api/repos/p3/workflows/review-flow/board").status_code == 409

    # reopening is a no-op
    app = create_app(runtime_factory=runtime_factory(h), web_dist=tmp_path)
    with TestClient(app) as c:
        assert {w["meta"]["id"] for w in c.get("/api/repos/p3/workflows").json()} == {"default", "review-flow"}
        assert len(list((h.project.mifal_dir / ".backup").glob("factories-*"))) == 1


def test_registered_phase3_repo_is_migrated_when_the_hub_opens_it(phase3_repo, tmp_path):
    h, tickets, _ = phase3_repo
    with Session(home_engine(open_home())) as s:  # registered back in phase 3: opened, not added
        s.add(RepoRow(id="p3", name="P3", path=str(h.root.resolve()), github="acme/widgets", added_at=utcnow()))
        s.commit()
    app = create_app(runtime_factory=runtime_factory(h), web_dist=tmp_path)
    with TestClient(app) as c:
        wfs = {w["meta"]["id"]: w["meta"]["active_version"] for w in c.get("/api/repos/p3/workflows").json()}
        assert wfs == {"default": 1, "review-flow": None}
        assert c.get("/api/repos/p3/workflows/default/board").status_code == 200
        r = c.get(f"/api/repos/p3/runs/{next(iter(tickets))}/1")
        assert r.status_code == 200 and r.json()["workflow"] is not None


def test_an_interrupted_migration_resumes_with_the_draft_and_the_active_factory(phase3_repo, monkeypatch):
    h, _, _ = phase3_repo
    import mifal.initialize as init

    real_put = WorkflowStore.put_draft
    calls = {"n": 0}

    def crash_once(self, wid, graph):  # dies between creating review-flow v1 and copying its draft
        calls["n"] += 1
        if calls["n"] == 1:
            raise KeyboardInterrupt("power cut")
        return real_put(self, wid, graph)

    monkeypatch.setattr(WorkflowStore, "put_draft", crash_once)
    engine = make_engine(h.project.db_path)
    try:
        from mifal.db import create_tables

        create_tables(engine)
        with pytest.raises(KeyboardInterrupt):
            init.migrate_factories(h.project, engine)
        store = WorkflowStore(h.project)
        assert "review-flow" in store.ids() and store.draft("review-flow") is None
        assert (h.project.mifal_dir / "factories").is_dir()  # nothing backed up yet
        notes = init.migrate_factories(h.project, engine)  # the next open
        assert store.ids() == ["default", "review-flow"]  # no review-flow-2
        assert store.draft("review-flow") is not None  # the draft made it after all
        assert store.meta("default").active_version == 1
        assert any("previously active factory" in n for n in notes)
        assert init.migrate_factories(h.project, engine) == []
    finally:
        engine.dispose()


def test_active_factory_that_cannot_be_migrated_is_reported(phase3_repo):
    h, _, _ = phase3_repo
    (h.project.mifal_dir / "factories" / "default" / "factory.yaml").write_text("nodes: [")
    engine = make_engine(h.project.db_path)
    try:
        notes = migrate_factories(h.project, engine)
    finally:
        engine.dispose()
    assert "The previously active factory 'default' could not be migrated; no workflow was activated" in notes
    assert all(m.active_version is None for m in WorkflowStore(h.project).list())


def test_runs_of_a_factory_deleted_back_in_phase3_claim_nothing(phase3_repo):
    h, tickets, _ = phase3_repo
    t = next(t for t in tickets if t != "explore")
    path = h.paths.run_json(t, tickets[t][-1])
    data = json.loads(path.read_text())
    data["factory_name"] = "Gone Factory"
    path.write_text(json.dumps(data))
    engine = make_engine(h.project.db_path)
    try:
        migrate_factories(h.project, engine)
        with Session(engine) as s:
            assert s.get(IssueRow, int(t)).workflow_id is None
    finally:
        engine.dispose()


def test_a_failed_migration_on_add_registers_nothing(phase3_repo, monkeypatch):
    h, _, _ = phase3_repo
    import mifal.initialize as init

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(init, "_migrate_factories_locked", boom)
    hub = Hub(open_home(), start_runtime=False)
    with pytest.raises(RepoInvalid, match="disk full"):
        run(hub.add(AddRepoRequest(path=str(h.root), explore=False)))
    assert hub.ids() == []
    assert (h.project.mifal_dir / "factories").is_dir()  # untouched: adding again resumes
