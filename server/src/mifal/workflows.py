"""Workflow storage: `.mifal/workflows/<id>/` (docs/workflows.md §2). Files are the truth.

SHARED CONTRACT. Signatures and semantics here are fixed; bodies marked `NotImplementedError` are filled in by the
phase-4 build. Every other module reads and writes workflows only through `WorkflowStore`.
"""

from __future__ import annotations

from pathlib import Path

from .config import Project
from .schemas import WorkflowGraph, WorkflowMeta, WorkflowVersion, WorkflowVersionInfo

META_FILE = "workflow.yaml"
VERSIONS_DIR = "versions"
DRAFT_FILE = ".draft.yaml"


def version_file_name(n: int) -> str:
    """`version_file_name(3) == "v3.yaml"`."""
    return f"v{n}.yaml"


class WorkflowNotFound(LookupError):
    def __init__(self, workflow_id: str) -> None:
        super().__init__(f"workflow {workflow_id!r} not found")
        self.workflow_id = workflow_id


class WorkflowExists(FileExistsError):
    def __init__(self, workflow_id: str) -> None:
        super().__init__(f"workflow {workflow_id!r} already exists")
        self.workflow_id = workflow_id


class WorkflowInvalid(ValueError):
    """A workflow/version/draft file that does not parse or validate."""


class VersionNotFound(LookupError):
    def __init__(self, workflow_id: str, version: int) -> None:
        super().__init__(f"workflow {workflow_id!r} has no version {version}")
        self.workflow_id = workflow_id
        self.version = version


class WorkflowStore:
    """Sync, files-only operations. Thread-safe enough for the API (atomic writes; publish takes a per-workflow
    lock so two concurrent publishes never get the same number)."""

    def __init__(self, project: Project) -> None:
        self.project = project

    @property
    def root(self) -> Path:
        return self.project.mifal_dir / "workflows"

    def dir(self, workflow_id: str) -> Path:
        return self.root / workflow_id

    # ---- reads ---------------------------------------------------------------------------------

    def ids(self) -> list[str]:
        """Ids of folders that have a parseable workflow.yaml, sorted."""
        raise NotImplementedError

    def exists(self, workflow_id: str) -> bool:
        raise NotImplementedError

    def list(self) -> list[WorkflowMeta]:
        """Every parseable workflow's meta (unparseable folders are skipped and logged)."""
        raise NotImplementedError

    def meta(self, workflow_id: str) -> WorkflowMeta:
        raise NotImplementedError

    def versions(self, workflow_id: str) -> list[WorkflowVersionInfo]:
        """Ascending by version."""
        raise NotImplementedError

    def version(self, workflow_id: str, n: int) -> WorkflowVersion:
        raise NotImplementedError

    def latest(self, workflow_id: str) -> WorkflowVersion | None:
        raise NotImplementedError

    def active(self, workflow_id: str) -> WorkflowVersion | None:
        """The active version, or None when inactive."""
        raise NotImplementedError

    def draft(self, workflow_id: str) -> tuple[WorkflowGraph, str] | None:
        """(graph, mtime iso) of the draft, or None."""
        raise NotImplementedError

    # ---- writes --------------------------------------------------------------------------------

    def create(self, meta: WorkflowMeta, graph: WorkflowGraph | None, note: str | None = None) -> WorkflowMeta:
        """New folder + workflow.yaml (active_version forced to None); `graph` → v1, else a draft with Start → End."""
        raise NotImplementedError

    def update_meta(
        self, workflow_id: str, *, name: str | None = None, description: str | None = None, type: str | None = None,
        filter_labels: list[str] | None = None,
    ) -> WorkflowMeta:
        raise NotImplementedError

    def publish(self, workflow_id: str, graph: WorkflowGraph, note: str | None = None) -> WorkflowVersion:
        """Write versions/v<N+1>.yaml (never overwrites; N = highest existing) and delete the draft."""
        raise NotImplementedError

    def set_active(self, workflow_id: str, version: int | None) -> WorkflowMeta:
        """Set `active_version` (validation of the graph is the caller's job). VersionNotFound for a missing one."""
        raise NotImplementedError

    def put_draft(self, workflow_id: str, graph: WorkflowGraph) -> str:
        """Write the draft; returns its mtime iso."""
        raise NotImplementedError

    def delete_draft(self, workflow_id: str) -> None:
        raise NotImplementedError

    def restore(self, workflow_id: str, n: int) -> str:
        """Copy version n's graph into the draft; returns the draft mtime iso."""
        raise NotImplementedError

    def delete(self, workflow_id: str) -> None:
        """Remove the folder (callers check active/claimed first)."""
        raise NotImplementedError


def claim_label(workflow_id: str) -> str:
    """`claim_label("default") == "mifal:wf:default"`."""
    return f"mifal:wf:{workflow_id}"


def claimed_workflow(labels: list[str]) -> str | None:
    """The workflow id of the first `mifal:wf:<id>` label, or None."""
    for label in labels:
        if label.startswith("mifal:wf:") and len(label) > len("mifal:wf:"):
            return label[len("mifal:wf:"):]
    return None
