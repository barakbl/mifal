from __future__ import annotations

import threading

import pytest
import yaml

from mifal.config import load_project
from mifal.initialize import seed_repo
from mifal.schemas import WorkflowGraph, WorkflowMeta
from mifal.templates import load_template
from mifal.workflows import (
    VersionNotFound,
    WorkflowExists,
    WorkflowInvalid,
    WorkflowNotFound,
    WorkflowStore,
    claim_label,
    claimed_workflow,
    empty_graph,
)


@pytest.fixture
def store(tmp_path) -> WorkflowStore:
    project = load_project(tmp_path / "proj")
    seed_repo(project)
    return WorkflowStore(load_project(tmp_path / "proj"))


def meta(wid: str = "w", **kw) -> WorkflowMeta:
    base = dict(id=wid, name=wid.title(), description="A workflow", type="dev", created_at="2026-01-01T00:00:00+00:00",
                active_version=7)
    return WorkflowMeta(**{**base, **kw})


def graph(n_agents: int = 1) -> WorkflowGraph:
    g = empty_graph()
    for i in range(n_agents):
        g.nodes.insert(1, load_template("input", {}).nodes[1].model_copy(update={"id": f"a{i}", "name": f"A{i}"}))
    return g


def test_seed_creates_default_workflow_not_active(store):
    m = store.meta("default")
    assert (m.name, m.type, m.active_version) == ("Development", "dev", None)
    assert m.description == "Plan, code, check and review GitHub issues"
    assert [v.version for v in store.versions("default")] == [1]
    assert store.draft("default") is None
    assert store.latest("default").graph.nodes[0].type == "start"


def test_create_with_graph_writes_v1_and_forces_inactive(store):
    created = store.create(meta(), graph(), note="first")
    assert created.active_version is None and store.meta("w").active_version is None
    [v] = store.versions("w")
    assert (v.version, v.note, v.node_count) == (1, "first", 3)
    assert store.version("w", 1).graph == graph()
    assert store.draft("w") is None
    d = store.dir("w")
    assert yaml.safe_load((d / "versions" / "v1.yaml").read_text())["graph"]["nodes"]
    assert yaml.safe_load((d / "workflow.yaml").read_text())["id"] == "w"
    with pytest.raises(WorkflowExists):
        store.create(meta(), graph())


def test_create_empty_has_draft_start_end_and_no_version(store):
    store.create(meta("e"), None)
    assert store.versions("e") == [] and store.latest("e") is None and store.active("e") is None
    g, mtime = store.draft("e")
    assert [n.type for n in g.nodes] == ["start", "end"] and mtime


def test_publish_numbers_never_reuse_and_delete_draft(store):
    store.create(meta(), graph())
    store.put_draft("w", graph(2))
    v2 = store.publish("w", graph(2), "second")
    assert v2.version == 2 and store.draft("w") is None
    v1_text = (store.dir("w") / "versions" / "v1.yaml").read_text()
    store.publish("w", graph(3))
    assert (store.dir("w") / "versions" / "v1.yaml").read_text() == v1_text  # immutable
    assert [v.version for v in store.versions("w")] == [1, 2, 3]
    assert store.latest("w").version == 3 and store.version("w", 2).note == "second"
    # a gap is never filled: highest + 1
    (store.dir("w") / "versions" / "v2.yaml").unlink()
    assert store.publish("w", graph()).version == 4


def test_concurrent_publish_gets_distinct_numbers(store):
    store.create(meta(), graph())
    out: list[int] = []

    def go():
        out.append(store.publish("w", graph()).version)

    threads = [threading.Thread(target=go) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(out) == list(range(2, 10))


def test_active_version_and_meta_updates(store):
    store.create(meta(), graph())
    with pytest.raises(VersionNotFound):
        store.set_active("w", 5)
    store.set_active("w", 1)
    assert store.meta("w").active_version == 1 and store.active("w").version == 1
    updated = store.update_meta("w", name="New", description="D", type="input", filter_labels=["bug"])
    assert (updated.name, updated.type, updated.filter_labels, updated.active_version) == ("New", "input", ["bug"], 1)
    assert updated.created_at == "2026-01-01T00:00:00+00:00"
    store.set_active("w", None)
    assert store.active("w") is None


def test_drafts_restore_and_delete(store):
    store.create(meta(), graph())
    store.publish("w", graph(2))
    mtime = store.restore("w", 1)
    g, m2 = store.draft("w")
    assert g == graph() and m2 == mtime
    store.delete_draft("w")
    assert store.draft("w") is None
    with pytest.raises(VersionNotFound):
        store.restore("w", 9)
    (store.dir("w") / ".draft.yaml").write_text("nodes: [")
    assert store.draft("w") is None  # unparsable drafts are ignored


def test_list_skips_broken_and_delete_removes_folder(store):
    store.create(meta("a"), graph())
    store.create(meta("b"), graph())
    (store.root / "junk").mkdir()
    (store.root / "bad").mkdir()
    (store.root / "bad" / "workflow.yaml").write_text("id: [")
    assert store.ids() == ["a", "b", "default"]
    assert [m.id for m in store.list()] == ["a", "b", "default"]
    store.delete("a")
    assert not store.exists("a")
    with pytest.raises(WorkflowNotFound):
        store.meta("a")
    with pytest.raises(WorkflowNotFound):
        store.delete("a")
    with pytest.raises(WorkflowNotFound):
        store.put_draft("a", graph())


def test_corrupt_version_file_is_invalid(store):
    store.create(meta(), graph())
    (store.dir("w") / "versions" / "v1.yaml").write_text("version: x")
    with pytest.raises(WorkflowInvalid):
        store.version("w", 1)
    assert store.versions("w") == [] and store.latest("w") is None


def test_gitignore_has_drafts_and_backup(store):
    text = (store.project.mifal_dir / ".gitignore").read_text()
    assert "workflows/*/.draft.yaml" in text and ".backup/" in text


def test_claim_labels():
    assert claim_label("default") == "mifal:wf:default"
    assert claimed_workflow(["x", "mifal:wf:abc", "mifal:wf:z"]) == "abc"
    assert claimed_workflow(["mifal:wf:", "mifal:ready"]) is None
