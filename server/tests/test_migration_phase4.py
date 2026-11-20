"""Phase-3 repo (factories, active factory, drafts, run.json, claims) -> workflows (docs/workflows.md §8)."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess

import pytest
import yaml
from sqlmodel import Session, select

from mifal import home as home_mod
from mifal.config import load_project
from mifal.db import IssueRow, create_tables, make_engine
from mifal.home import open_home
from mifal.hub import Hub
from mifal.initialize import migrate_factories, seed_repo
from mifal.schemas import AddRepoRequest, RunRecord, RunSummary
from mifal.settings import get_setting, set_setting
from mifal.templates import load_template
from mifal.workflows import WorkflowStore

FACTORY_YAML = """\
schema_version: 1
name: {name}
description: {desc}
nodes:
  - {{id: n_start, type: start, name: Start, position: {{x: 0, y: 0}}, trigger_label: "mifal:ready", feedback_target: n_a}}
  - {{id: n_a, type: agent, name: A, position: {{x: 200, y: 0}}, agent: agent-coder.md, model: null}}
  - {{id: n_end, type: end, name: Done, position: {{x: 400, y: 0}}, final_label: "mifal:done"}}
edges:
  - {{id: e1, source: n_start, target: n_a, outcome: done, label: null, max_retries: null}}
  - {{id: e2, source: n_a, target: n_end, outcome: done, label: null, max_retries: null}}
"""


@pytest.fixture(autouse=True)
def _tmp_home(tmp_path, monkeypatch):
    """Never touch the real ~/.mifal, even when run without conftest."""
    monkeypatch.setenv("MIFAL_HOME", str(tmp_path / "mifal-home-guard"))
    yield
    home_mod.dispose_home_engines()


def run_json(ticket: str, seq: int, factory: str | None, number: int | None, created: str, **extra) -> dict:
    return {
        "schema_version": 1, "ticket": ticket, "seq": seq, "kind": "issue" if number else "explore", "status": "succeeded",
        "factory_name": factory, "issue": {"number": number, "title": "t", "url": "u"} if number else None,
        "created_at": created, **extra,
    }


@pytest.fixture
def phase3(tmp_path):
    """A phase-3 repo: factories `default` (active), `My Flow` (+draft), `my-flow` collides after slug, runs, issues."""
    root = tmp_path / "old"
    root.mkdir()
    project = load_project(root)
    seed_repo(project)
    shutil.rmtree(project.mifal_dir / "workflows")  # back to the phase-3 layout
    fdir = project.mifal_dir / "factories"
    for name, desc in [("default", "Plan → code"), ("My Flow", ""), ("my-flow", "dup slug")]:
        (fdir / name).mkdir(parents=True)
        (fdir / name / "factory.yaml").write_text(FACTORY_YAML.format(name=name, desc=desc or "''"))
    os.utime(fdir / "My Flow" / "factory.yaml", (1_500_000_000, 1_500_000_000))
    draft = FACTORY_YAML.format(name="My Flow", desc="''").replace("name: A", "name: Edited")
    (fdir / "My Flow" / ".draft.yaml").write_text(draft)
    (project.mifal_dir / ".gitignore").write_text("runtime/\nfactories/*/.draft.yaml\n")
    engine = make_engine(project.db_path)
    create_tables(engine)
    set_setting(engine, "active_factory", "My Flow")
    rt = project.mifal_dir / "runtime"
    for ticket, seq, fac, num, created in [
        ("issue-1", 1, "default", 1, "2026-01-01T00:00:00+00:00"),
        ("issue-1", 2, "My Flow", 1, "2026-01-02T00:00:00+00:00"),  # latest wins
        ("issue-2", 1, "default", 2, "2026-01-01T00:00:00+00:00"),
        ("explore", 1, None, None, "2026-01-01T00:00:00+00:00"),
    ]:
        d = rt / ticket / "runs" / str(seq)
        d.mkdir(parents=True)
        extra = {"explore": {"factory_name": "my-flow", "files": []}} if ticket == "explore" else {}
        (d / "run.json").write_text(json.dumps(run_json(ticket, seq, fac, num, created, **extra)))
        (d / "factory.yaml").write_text("snapshot")
    with Session(engine) as s:
        for n in (1, 2, 3):
            s.add(IssueRow(number=n))
        s.commit()
    yield project, engine
    engine.dispose()


def test_migrates_factories_to_workflows(phase3):
    project, engine = phase3
    notes = migrate_factories(project, engine)
    store = WorkflowStore(project)
    assert store.ids() == ["default", "my-flow", "my-flow-2"]
    default, mine, dup = (store.meta(i) for i in ("default", "my-flow", "my-flow-2"))
    assert (default.name, default.type, default.description) == ("default", "dev", "Plan → code")
    assert mine.name == "My Flow" and mine.description == "Migrated from factory My Flow"
    assert mine.created_at.startswith("2017-07-14")  # factory.yaml mtime
    assert dup.name == "my-flow"
    v1 = store.version("my-flow", 1)
    assert v1.note == "Migrated from factory My Flow" and len(v1.graph.nodes) == 3
    # active factory -> active_version 1, the others inactive, DB setting removed
    assert (mine.active_version, default.active_version, dup.active_version) == (1, None, None)
    assert get_setting(engine, "active_factory") is None
    # draft kept as a draft, not published
    g, _ = store.draft("my-flow")
    assert g.nodes[1].name == "Edited" and len(store.versions("my-flow")) == 1
    assert store.draft("default") is None
    # backup, old folder gone, gitignore updated
    assert not (project.mifal_dir / "factories").exists()
    [backup] = list((project.mifal_dir / ".backup").glob("factories-*"))
    assert (backup / "My Flow" / "factory.yaml").is_file()
    gi = (project.mifal_dir / ".gitignore").read_text()
    assert "workflows/*/.draft.yaml" in gi and ".backup/" in gi
    assert any("my-flow-2" in n for n in notes) and any(".backup/" in n for n in notes)


def test_run_records_and_claims(phase3):
    project, engine = phase3
    migrate_factories(project, engine)
    rt = project.mifal_dir / "runtime"
    data = json.loads((rt / "issue-1" / "runs" / "2" / "run.json").read_text())
    assert "factory_name" not in data and (data["workflow_id"], data["workflow_version"]) == ("my-flow", 1)
    explore = json.loads((rt / "explore" / "runs" / "1" / "run.json").read_text())
    assert explore["explore"]["workflow_id"] == "my-flow-2"  # the explorer's factory name maps through the slug map
    assert RunRecord.model_validate(data).workflow_id == "my-flow"
    assert (rt / "issue-1" / "runs" / "1" / "factory.yaml").read_text() == "snapshot"  # old snapshot stays
    with Session(engine) as s:
        claims = {i.number: i.workflow_id for i in s.exec(select(IssueRow)).all()}
    assert claims == {1: "my-flow", 2: "default", 3: None}


def test_idempotent(phase3):
    project, engine = phase3
    migrate_factories(project, engine)
    store = WorkflowStore(project)
    before = {i: (store.dir(i) / "workflow.yaml").read_text() for i in store.ids()}
    assert migrate_factories(project, engine) == []
    assert {i: (store.dir(i) / "workflow.yaml").read_text() for i in store.ids()} == before
    assert len(list((project.mifal_dir / ".backup").glob("factories-*"))) == 1


def test_interrupted_migration_resumes_without_duplicates(phase3):
    project, engine = phase3
    store = WorkflowStore(project)
    from mifal.schemas import WorkflowMeta

    graph = load_template("input", {})
    store.create(WorkflowMeta(id="default", name="default", description="d", type="dev", created_at="x"), graph,
                 note="Migrated from factory default")
    migrate_factories(project, engine)
    assert store.ids() == ["default", "my-flow", "my-flow-2"]


def test_invalid_factory_is_reported_and_kept_in_backup(phase3):
    project, engine = phase3
    (project.mifal_dir / "factories" / "bad").mkdir()
    (project.mifal_dir / "factories" / "bad" / "factory.yaml").write_text("nodes: [")
    notes = migrate_factories(project, engine)
    assert any("'bad'" in n for n in notes)
    assert "bad" not in WorkflowStore(project).ids()
    [backup] = list((project.mifal_dir / ".backup").glob("factories-*"))
    assert (backup / "bad" / "factory.yaml").is_file()


def test_clean_repo_is_a_noop_and_seed_does_not_reseed_after_migration(phase3, tmp_path):
    project, engine = phase3
    migrate_factories(project, engine)
    (WorkflowStore(project).dir("default") / "workflow.yaml").unlink()  # user removed "default"; others remain
    shutil.rmtree(WorkflowStore(project).dir("default"))
    seed_repo(project)
    assert "default" not in WorkflowStore(project).ids()  # workflows exist: nothing is re-seeded
    fresh = load_project(tmp_path / "fresh")
    seed_repo(fresh)
    e = make_engine(fresh.db_path)
    try:
        assert migrate_factories(fresh, e) == []
    finally:
        e.dispose()


def test_old_run_files_read_through_the_models():
    old = run_json("t", 1, "My Flow", 5, "2026-01-01T00:00:00+00:00")
    rec = RunRecord.model_validate(old)
    assert (rec.workflow_id, rec.workflow_version) == ("my-flow", 1)
    assert RunRecord.model_validate(run_json("t", 1, None, None, "x")).workflow_id is None
    new = RunRecord.model_validate({**old, "workflow_id": "other", "workflow_version": 3})
    assert (new.workflow_id, new.workflow_version) == ("other", 3)
    summary = RunSummary.model_validate({
        "ticket": "t", "seq": 1, "kind": "issue", "status": "queued", "factory_name": "A B", "issue": None,
        "created_at": "x", "started_at": None, "finished_at": None, "duration_ms": None, "cost_usd": 0, "error": None,
        "pr": None,
    })
    assert (summary.workflow_id, summary.workflow_version) == ("a-b", 1)


def test_hub_add_migrates_a_phase3_repo_without_reseeding(phase3, tmp_path, monkeypatch):
    project, engine = phase3
    engine.dispose()
    subprocess.run(["git", "init", "-q", str(project.root)], check=True)
    hub = Hub(open_home(), start_runtime=False)
    res = asyncio.run(hub.add(AddRepoRequest(path=str(project.root), explore=False)))
    assert any("Migrated factory" in n for n in res.notes)
    ctx = hub.get("old")
    assert ctx.workflows.ids() == ["default", "my-flow", "my-flow-2"]
    assert not any("Activated the" in n for n in res.notes)  # my-flow was already active
    assert [w.workflow for w in res.repo.workflows] == ["my-flow"]
    assert yaml.safe_load((project.mifal_dir / "workflows" / "my-flow" / "workflow.yaml").read_text())["active_version"] == 1
    asyncio.run(hub.stop())
