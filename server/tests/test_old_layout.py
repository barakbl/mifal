"""A repo whose state folder still has the old layout is refused, never changed (docs/history.md, #265).

Also keeps the tests of what the removed migrations left behind: `seed_repo` and the read-time compatibility of old
run files.
"""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path

import pytest
import yaml
from cli_helpers import make_git_repo

from mifal.config import load_project
from mifal.home import open_home
from mifal.hub import Hub, RepoInvalid
from mifal.initialize import GITIGNORE, seed_repo
from mifal.old_layout import LAST_MIGRATING_COMMIT, old_layout_problem
from mifal.schemas import AddRepoRequest, RunRecord, RunSummary
from mifal.workflows import WorkflowStore


def snapshot(folder: Path) -> dict[str, tuple[int, int]]:
    out = {}
    for p in sorted(folder.rglob("*")):
        st = p.stat()
        out[str(p.relative_to(folder))] = (st.st_mtime_ns, st.st_size if p.is_file() else -1)
    return out


def old_factories(root: Path) -> None:
    f = root / ".mifal" / "factories" / "x"
    f.mkdir(parents=True)
    (f / "factory.yaml").write_text("schema_version: 1\nname: X\n")


def old_inbox(root: Path) -> None:
    items = root / ".mifal" / "knowledge" / "items"
    items.mkdir(parents=True)
    (items / "k1.json").write_text('{"id": "k1", "title": "t"}')


def test_a_factories_folder_gives_one_sentence_with_the_version(tmp_path):
    old_factories(tmp_path)
    problem = old_layout_problem(tmp_path)
    assert problem and LAST_MIGRATING_COMMIT in problem and "\n" not in problem
    assert "factories" in problem


def test_old_inbox_items_give_the_sentence(tmp_path):
    old_inbox(tmp_path)
    problem = old_layout_problem(tmp_path)
    assert problem and LAST_MIGRATING_COMMIT in problem and "inbox" in problem


def test_empty_old_folders_and_current_repos_are_fine(tmp_path):
    assert old_layout_problem(tmp_path) is None  # no state folder at all
    (tmp_path / ".mifal" / "factories").mkdir(parents=True)
    (tmp_path / ".mifal" / "knowledge" / "items").mkdir(parents=True)
    assert old_layout_problem(tmp_path) is None
    seed_repo(load_project(tmp_path))
    assert old_layout_problem(tmp_path) is None


def test_hub_add_refuses_an_old_layout_and_registers_nothing(tmp_path):
    root = make_git_repo(tmp_path / "old")
    old_factories(root)
    before = snapshot(root / ".mifal")
    hub = Hub(open_home(), start_runtime=False)
    with pytest.raises(RepoInvalid, match=LAST_MIGRATING_COMMIT):
        asyncio.run(hub.add(AddRepoRequest(path=str(root), explore=False)))
    assert hub.summaries().repos == []
    assert snapshot(root / ".mifal") == before  # not seeded, not migrated
    assert not (root / ".mifal" / "mifal.db").exists()
    asyncio.run(hub.stop())  # its worker threads end with it


def test_a_registered_repo_with_an_old_layout_reports_it_as_its_state(tmp_path):
    root = make_git_repo(tmp_path / "later")
    hub = Hub(open_home(), start_runtime=False)
    asyncio.run(hub.add(AddRepoRequest(path=str(root), id="later", explore=False)))
    asyncio.run(hub.stop())
    for p in (root / ".mifal").glob("mifal.db*"):
        p.unlink()
    old_factories(root)
    before = snapshot(root / ".mifal")

    hub = Hub(open_home(), start_runtime=False)

    async def go() -> None:
        await hub.start()
        try:
            s = hub.summary("later")
            assert s.state == "missing"
            assert s.state_detail and LAST_MIGRATING_COMMIT in s.state_detail
            assert "could not be opened" not in s.state_detail
        finally:
            await hub.stop()

    asyncio.run(go())
    assert snapshot(root / ".mifal") == before
    assert not list((root / ".mifal").glob("mifal.db*"))


# ---- what the removed migrations left behind ------------------------------------------------------


def test_seed_repo_layout(tmp_path):
    p = load_project(tmp_path / "r")
    notes = seed_repo(p)
    assert notes
    m = tmp_path / "r" / ".mifal"
    assert (m / "workflows" / "default" / "workflow.yaml").is_file()
    assert any(p.agents_dir.iterdir()) and any(p.checks_dir.iterdir())
    gi = (m / ".gitignore").read_text()
    assert gi == GITIGNORE and "runtime/" in gi
    assert yaml.safe_load(p.config_path.read_text()) in (None, {})
    assert "db_path" not in p.config_path.read_text()
    assert seed_repo(load_project(tmp_path / "r")) == []


def test_seed_does_not_reseed_a_removed_default(tmp_path):
    project = load_project(tmp_path / "r")
    seed_repo(project)
    store = WorkflowStore(project)
    shutil.copytree(store.dir("default"), store.dir("other"))
    meta = store.dir("other") / "workflow.yaml"
    meta.write_text(meta.read_text().replace("id: default", "id: other"))
    shutil.rmtree(store.dir("default"))
    seed_repo(project)
    assert store.ids() == ["other"]  # other workflows exist: "default" is not seeded again


def run_json(ticket: str, seq: int, name: str | None, number: int | None, created: str, **extra) -> dict:
    return {
        "schema_version": 1, "ticket": ticket, "seq": seq, "kind": "issue" if number else "explore", "status": "succeeded",
        "factory_name": name, "issue": {"number": number, "title": "t", "url": "u"} if number else None,
        "created_at": created, **extra,
    }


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
