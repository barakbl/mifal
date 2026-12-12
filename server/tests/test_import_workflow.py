from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

import pytest
from sqlmodel import Session

from mifal import home as home_mod
from mifal.checks import scan_checks
from mifal.hub import Hub, RepoNotFound, type_usage
from mifal.importer import import_workflow
from mifal.schemas import (
    AddRepoRequest,
    CheckNode,
    CreateWorkflowImport,
    CreateWorkflowTypeRequest,
)
from mifal.workflows import VersionNotFound, WorkflowExists, WorkflowNotFound


@pytest.fixture(autouse=True)
def _tmp_home(tmp_path, monkeypatch):
    """Never touch the real ~/.mifal, even when run without conftest."""
    monkeypatch.setenv("MIFAL_HOME", str(tmp_path / "mifal-home-guard"))
    yield
    home_mod.dispose_home_engines()


@pytest.fixture
def hub(tmp_path):
    h = Hub(home_mod.open_home(), start_runtime=False)
    for name in ("src", "dst"):
        root = tmp_path / name
        root.mkdir()
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        asyncio.run(h.add(AddRepoRequest(path=str(root), explore=False)))
    yield h
    asyncio.run(h.stop())


def req(**kw) -> CreateWorkflowImport:
    base = dict(source="import", id="imp", name="Imported", description="From src", type="dev",
                from_repo="src", from_workflow="default")
    return CreateWorkflowImport(**{**base, **kw})


def test_import_latest_creates_inactive_v1_and_remaps_checks(hub):
    src, dst = hub.get("src"), hub.get("dst")
    # src gets a custom agent, and a check at a different id than dst's
    (src.project.agents_dir / "agent-coder.md").write_text("---\nname: Custom coder\nrole: coder\n---\nbody\n")
    (src.project.checks_dir / "extra.sh").write_text("#!/bin/sh\necho '{}'\n")
    with Session(src.engine) as s:
        src_ids = {c.path: c.id for c in scan_checks(src.project, s)}
    graph = src.workflows.latest("default").graph
    checks = [n for n in graph.nodes if isinstance(n, CheckNode) and n.check_kind not in ("contract", "net", "net_first")]
    checks[0].check_id = src_ids["extra.sh"]
    src.workflows.publish("default", graph, "uses extra.sh")

    meta, skipped = import_workflow(hub, dst, req())
    assert (meta.id, meta.name, meta.type, meta.active_version) == ("imp", "Imported", "dev", None)
    assert "agents/agent-coder.md" in skipped  # dst already has a different agent-coder.md: kept
    assert (dst.project.checks_dir / "extra.sh").is_file()  # new check copied
    with Session(dst.engine) as s:
        dst_ids = {c.path: c.id for c in scan_checks(dst.project, s)}
    [v] = dst.workflows.versions("imp")
    assert v.version == 1 and v.note == "Imported from src/default"
    # the Contract tests and net nodes run no script, so it has no check_id to remap
    imported = [n for n in dst.workflows.version("imp", 1).graph.nodes if isinstance(n, CheckNode) and n.check_kind not in ("contract", "net", "net_first")]
    assert imported[0].check_id == dst_ids["extra.sh"] and imported[1].check_id == dst_ids["lint.sh"]
    assert dst.workflows.meta("default").active_version == 1  # untouched
    assert len(src.workflows.versions("default")) == 2  # source untouched


def test_import_specific_version_and_errors(hub):
    src, dst = hub.get("src"), hub.get("dst")
    g = src.workflows.latest("default").graph
    g.nodes = g.nodes[:2]
    src.workflows.publish("default", g)
    meta, _ = import_workflow(hub, dst, req(from_version=1))
    assert len(dst.workflows.version(meta.id, 1).graph.nodes) > 2
    with pytest.raises(WorkflowExists):
        import_workflow(hub, dst, req(from_version=1))
    with pytest.raises(VersionNotFound):
        import_workflow(hub, dst, req(id="x", from_version=9))
    with pytest.raises(WorkflowNotFound):
        import_workflow(hub, dst, req(id="x", from_workflow="nope"))
    with pytest.raises(RepoNotFound):
        import_workflow(hub, dst, req(id="x", from_repo="nope"))
    assert not dst.workflows.exists("x")


def test_import_unpublished_workflow_is_not_found(hub):
    src, dst = hub.get("src"), hub.get("dst")
    from mifal.schemas import WorkflowMeta

    src.workflows.create(WorkflowMeta(id="blank", name="B", description="d", type="dev", created_at="x"), None)
    with pytest.raises(WorkflowNotFound):
        import_workflow(hub, dst, req(from_workflow="blank"))


def test_type_usage_spans_all_registered_repos(hub):
    home = hub.home
    home_mod.create_type(home, CreateWorkflowTypeRequest(name="Triage", icon="bug", color="red"))
    dst = hub.get("dst")
    dst.workflows.update_meta("default", type="triage")
    usage = type_usage(hub, "triage")
    assert [(u.repo, u.workflow) for u in usage] == [("dst", "default")]
    assert {(u.repo, u.workflow) for u in type_usage(hub, "dev")} == {("src", "default")}
    assert type_usage(hub, "input") == []
    Path(hub.get("src").project.root)  # still open
