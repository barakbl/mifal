"""Import a workflow from another registered repo (docs/workflows.md §6): a version of it plus every agent and check
file it references. A file the target already has with different content is kept, not overwritten."""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path

from sqlmodel import Session

from . import agents, checks
from .config import Project
from .hub import Hub, RepoContext
from .schemas import (
    AgentNode,
    CheckNode,
    CreateWorkflowImport,
    WorkflowGraph,
    WorkflowMeta,
)
from .util import iso
from .workflows import WorkflowNotFound


def _copy_unless_different(src: Path, dst: Path) -> bool:
    """Copy `src` to `dst`; False (nothing written) when `dst` exists with different content."""
    if not src.is_file():
        return True  # nothing to copy (a dangling reference); not a conflict
    if dst.exists():
        return dst.read_bytes() == src.read_bytes()
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return True


def _check_path(project: Project, rel: str) -> Path | None:
    base = project.checks_dir.resolve()
    path = (base / rel).resolve()
    return path if path.is_relative_to(base) else None


def import_graph(
    source: RepoContext, target: RepoContext, workflow_id: str, version: int | None = None
) -> tuple[WorkflowGraph, list[str]]:
    """Version `version` (default latest) of the source workflow, ready for `target` (check ids remapped), and the
    skipped file list (`agents/<file>`, `checks/<path>`). WorkflowNotFound / VersionNotFound when missing."""
    if not source.workflows.exists(workflow_id):
        raise WorkflowNotFound(workflow_id)
    if version is not None:
        graph = source.workflows.version(workflow_id, version).graph
    else:
        latest = source.workflows.latest(workflow_id)
        if latest is None:  # never published: nothing to import
            raise WorkflowNotFound(workflow_id)
        graph = latest.graph
    graph = graph.model_copy(deep=True)
    skipped: list[str] = []

    for node in graph.nodes:
        if isinstance(node, AgentNode) and node.agent:
            try:
                src = agents.safe_agent_path(source.project, node.agent)
                dst = agents.safe_agent_path(target.project, node.agent)
            except agents.InvalidAgentFile:
                continue
            if not _copy_unless_different(src, dst):
                skipped.append(f"agents/{node.agent}")

    with Session(source.engine) as session:
        source_paths = {c.id: c.path for c in checks.scan_checks(source.project, session) if c.id is not None}
    for node in graph.nodes:
        if isinstance(node, CheckNode) and node.check_id is not None and node.check_id in source_paths:
            rel = source_paths[node.check_id]
            src = _check_path(source.project, rel)
            dst = _check_path(target.project, rel)
            if src is None or dst is None:
                continue
            if not _copy_unless_different(src, dst) and f"checks/{rel}" not in skipped:
                skipped.append(f"checks/{rel}")

    with Session(target.engine) as session:
        target_ids = {c.path: c.id for c in checks.scan_checks(target.project, session) if c.id is not None}
    for node in graph.nodes:
        if isinstance(node, CheckNode):
            rel = source_paths.get(node.check_id) if node.check_id is not None else None
            node.check_id = target_ids.get(rel) if rel else None
    return graph, skipped


def import_workflow(hub: Hub, ctx: RepoContext, req: CreateWorkflowImport) -> tuple[WorkflowMeta, list[str]]:
    """Create `req.id` in `ctx` from another repo's workflow (v1, inactive). RepoNotFound / RepoUnavailable /
    WorkflowNotFound / VersionNotFound / WorkflowExists propagate. Returns the new meta and the skipped files."""
    source = hub.get(req.from_repo)
    graph, skipped = import_graph(source, ctx, req.from_workflow, req.from_version)
    meta = WorkflowMeta(
        id=req.id, name=req.name, description=req.description, type=req.type,
        created_at=iso(datetime.now(timezone.utc)),
    )
    note = f"Imported from {source.id}/{req.from_workflow}"
    if req.from_version is not None:
        note += f" v{req.from_version}"
    created = ctx.workflows.create(meta, graph, note=note)
    return created, skipped
