"""Import a factory from another registered repo (docs/multirepo.md §6): the factory plus every agent and check
file it references. A file the target already has with different content is kept, not overwritten."""

from __future__ import annotations

import shutil
from pathlib import Path

from sqlmodel import Session

from . import agents, checks
from .config import Project
from .hub import RepoContext
from .schemas import AgentNode, CheckNode, Factory
from .store import FactoryNotFound, load_factory_file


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


def import_factory(source: RepoContext, target: RepoContext, name: str) -> tuple[Factory, list[str]]:
    """The source factory ready to be created in `target` (check ids remapped), and the skipped file list
    (`agents/<file>`, `checks/<path>`)."""
    if not source.store.exists(name):
        raise FactoryNotFound(name)
    factory = load_factory_file(source.store.file(name))
    skipped: list[str] = []

    for node in factory.nodes:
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
    for node in factory.nodes:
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
    for node in factory.nodes:
        if isinstance(node, CheckNode):
            rel = source_paths.get(node.check_id) if node.check_id is not None else None
            node.check_id = target_ids.get(rel) if rel else None
    return factory, skipped
