"""Workflow storage: `.mifal/workflows/<id>/` (docs/workflows.md §2). Files are the truth.

SHARED CONTRACT. Signatures and semantics here are fixed; bodies marked `NotImplementedError` are filled in by the
phase-4 build. Every other module reads and writes workflows only through `WorkflowStore`.
"""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml
from mifal import yamlio
from pydantic import ValidationError

from .config import Project
from .schemas import (
    EndNode,
    Position,
    StartNode,
    WorkflowEdge,
    WorkflowGraph,
    WorkflowMeta,
    WorkflowVersion,
    WorkflowVersionInfo,
)
from .util import atomic_write, iso, mtime_iso

log = logging.getLogger("mifal.workflows")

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


def _dump(data: Any) -> str:
    return yamlio.dump(data, sort_keys=False, allow_unicode=True, width=100)


def dump_graph(graph: WorkflowGraph) -> str:
    return _dump(graph.model_dump(mode="json"))


def _load_yaml(path: Path) -> Any:
    try:
        return yamlio.load(path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise WorkflowInvalid(f"invalid file {path.name}: {exc}") from exc


def empty_graph() -> WorkflowGraph:
    """Start → End, what a new empty workflow's draft shows."""
    start = StartNode(id="n_start", type="start", name="Start", position=Position(x=0, y=0))
    end = EndNode(id="n_end", type="end", name="Done", position=Position(x=448, y=0))
    edge = WorkflowEdge(id="e_start_end", source="n_start", target="n_end", outcome="done")
    return WorkflowGraph(nodes=[start, end], edges=[edge])


_locks: dict[tuple[str, str], threading.RLock] = {}
_locks_guard = threading.Lock()


#: parsed and validated files by path -> (mtime_ns, size, model). A write changes mtime or size, so nothing goes
#: stale and nothing expires on a timer. Callers get deep copies, so they may mutate what they get.
_PARSED: dict[str, tuple[int, int, Any]] = {}
_PARSED_MAX = 512


def _cached(path: Path, build: Callable[[], Any]) -> Any:
    """`build()` parses `path`; reuse the last result while the file's mtime and size are unchanged."""
    try:
        st = path.stat()
    except OSError:
        return build()  # let the parser raise the right error
    key = str(path)
    hit = _PARSED.get(key)
    if hit is not None and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        return hit[2].model_copy(deep=True)
    value = build()
    if len(_PARSED) >= _PARSED_MAX:
        _PARSED.clear()
    _PARSED[key] = (st.st_mtime_ns, st.st_size, value.model_copy(deep=True))
    return value


def _publish_lock(project: Project, workflow_id: str) -> threading.RLock:
    """Per-workflow lock for every write that must not interleave (numbering, meta read-modify-write, delete)."""
    key = (str(project.root), workflow_id)
    with _locks_guard:
        return _locks.setdefault(key, threading.RLock())


def _write_new(path: Path, text: str) -> None:
    """Write `path` atomically and only if it does not exist (hard-link of a temp file; FileExistsError if taken)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.link(tmp, path)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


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

    def _meta_path(self, workflow_id: str) -> Path:
        return self.dir(workflow_id) / META_FILE

    def _versions_dir(self, workflow_id: str) -> Path:
        return self.dir(workflow_id) / VERSIONS_DIR

    def _draft_path(self, workflow_id: str) -> Path:
        return self.dir(workflow_id) / DRAFT_FILE

    # ---- reads ---------------------------------------------------------------------------------

    def ids(self) -> list[str]:
        if not self.root.is_dir():
            return []
        out = []
        for p in sorted(self.root.iterdir()):
            if p.is_dir() and (p / META_FILE).is_file():
                try:
                    self._read_meta(p.name)
                except (WorkflowInvalid, WorkflowNotFound):
                    continue
                out.append(p.name)
        return out

    def exists(self, workflow_id: str) -> bool:
        return self._meta_path(workflow_id).is_file()

    def _read_meta(self, workflow_id: str) -> WorkflowMeta:
        path = self._meta_path(workflow_id)
        return _cached(path, lambda: self._parse_meta(workflow_id, path))

    def _parse_meta(self, workflow_id: str, path: Path) -> WorkflowMeta:
        try:  # no is_file() pre-check: a concurrent delete can land between the check and the read
            raw = _load_yaml(path)
        except (FileNotFoundError, NotADirectoryError):
            raise WorkflowNotFound(workflow_id) from None
        try:
            meta = WorkflowMeta.model_validate(raw)
        except ValidationError as exc:
            raise WorkflowInvalid(f"invalid {META_FILE} of {workflow_id}: {exc}") from exc
        if meta.id != workflow_id:
            raise WorkflowInvalid(f"{META_FILE} of {workflow_id} says id {meta.id!r}")
        return meta

    def list(self) -> list[WorkflowMeta]:
        out: list[WorkflowMeta] = []
        if not self.root.is_dir():
            return out
        for p in sorted(self.root.iterdir()):
            if not (p.is_dir() and (p / META_FILE).is_file()):
                continue
            try:
                out.append(self._read_meta(p.name))
            except (WorkflowInvalid, WorkflowNotFound, OSError) as exc:
                log.warning("skipping unreadable workflow %s: %s", p.name, exc)
        return out

    def meta(self, workflow_id: str) -> WorkflowMeta:
        return self._read_meta(workflow_id)

    def _version_numbers(self, workflow_id: str) -> list[int]:
        vdir = self._versions_dir(workflow_id)
        try:
            names = [p.name for p in vdir.iterdir()]
        except (FileNotFoundError, NotADirectoryError):  # no versions yet, or deleted concurrently
            return []
        nums = []
        for name in names:
            if name.startswith("v") and name.endswith(".yaml") and name[1:-5].isdigit():
                nums.append(int(name[1:-5]))
        return sorted(nums)

    def _read_version(self, workflow_id: str, n: int) -> WorkflowVersion:
        path = self._versions_dir(workflow_id) / version_file_name(n)
        return _cached(path, lambda: self._parse_version(workflow_id, n, path))

    def _parse_version(self, workflow_id: str, n: int, path: Path) -> WorkflowVersion:
        try:
            raw = _load_yaml(path)
        except (FileNotFoundError, NotADirectoryError, IsADirectoryError):
            if not self.exists(workflow_id):  # the whole workflow went away meanwhile
                raise WorkflowNotFound(workflow_id) from None
            raise VersionNotFound(workflow_id, n) from None
        try:
            return WorkflowVersion.model_validate(raw)
        except ValidationError as exc:
            raise WorkflowInvalid(f"invalid version file {path.name} of {workflow_id}: {exc}") from exc

    def versions(self, workflow_id: str) -> list[WorkflowVersionInfo]:
        if not self.exists(workflow_id):
            raise WorkflowNotFound(workflow_id)
        out: list[WorkflowVersionInfo] = []
        for n in self._version_numbers(workflow_id):
            try:
                v = self._read_version(workflow_id, n)
            except (WorkflowInvalid, VersionNotFound) as exc:
                log.warning("skipping unreadable version v%s of %s: %s", n, workflow_id, exc)
                continue
            out.append(WorkflowVersionInfo(
                version=v.version, created_at=v.created_at, note=v.note, node_count=len(v.graph.nodes)))
        return out

    def version(self, workflow_id: str, n: int) -> WorkflowVersion:
        if not self.exists(workflow_id):
            raise WorkflowNotFound(workflow_id)
        return self._read_version(workflow_id, n)

    def latest(self, workflow_id: str) -> WorkflowVersion | None:
        if not self.exists(workflow_id):
            raise WorkflowNotFound(workflow_id)
        for n in reversed(self._version_numbers(workflow_id)):
            try:
                return self._read_version(workflow_id, n)
            except (WorkflowInvalid, VersionNotFound):
                continue
        return None

    def active(self, workflow_id: str) -> WorkflowVersion | None:
        """The active version, None when inactive or unusable. WorkflowNotFound when the workflow is gone."""
        n = self.meta(workflow_id).active_version
        if n is None:
            return None
        try:
            return self._read_version(workflow_id, n)
        except (VersionNotFound, WorkflowInvalid):
            return None

    def draft(self, workflow_id: str) -> tuple[WorkflowGraph, str] | None:
        if not self.exists(workflow_id):
            raise WorkflowNotFound(workflow_id)
        path = self._draft_path(workflow_id)
        try:
            graph = WorkflowGraph.model_validate(_load_yaml(path) or {})
            return graph, mtime_iso(path)
        except FileNotFoundError:
            return None
        except (WorkflowInvalid, ValidationError):
            return None  # an unparsable draft is ignored, like phase 3

    # ---- writes --------------------------------------------------------------------------------

    def _write_meta(self, meta: WorkflowMeta) -> None:
        atomic_write(self._meta_path(meta.id), _dump(meta.model_dump(mode="json")))

    def _write_version(self, workflow_id: str, n: int, graph: WorkflowGraph, note: str | None) -> WorkflowVersion:
        from datetime import datetime, timezone

        version = WorkflowVersion(
            version=n, created_at=iso(datetime.now(timezone.utc)), note=note, node_count=len(graph.nodes), graph=graph,
        )
        _write_new(self._versions_dir(workflow_id) / version_file_name(n), _dump(version.model_dump(mode="json")))
        return version

    def create(self, meta: WorkflowMeta, graph: WorkflowGraph | None, note: str | None = None) -> WorkflowMeta:
        meta = meta.model_copy(update={"active_version": None})
        folder = self.dir(meta.id)
        with _publish_lock(self.project, meta.id):
            if self.exists(meta.id):
                raise WorkflowExists(meta.id)
            if folder.exists():  # a folder without workflow.yaml (a create cut short by a crash) is not a workflow
                shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(parents=True, exist_ok=True)
            return self._create_files(meta, folder, graph, note)

    def _create_files(
        self, meta: WorkflowMeta, folder: Path, graph: WorkflowGraph | None, note: str | None
    ) -> WorkflowMeta:
        try:
            self._versions_dir(meta.id).mkdir(exist_ok=True)
            if graph is not None:
                self._write_version(meta.id, 1, graph, note)
            else:
                atomic_write(self._draft_path(meta.id), dump_graph(empty_graph()))
            self._write_meta(meta)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return meta

    def update_meta(
        self, workflow_id: str, *, name: str | None = None, description: str | None = None, type: str | None = None,
        filter_labels: list[str] | None = None, backlog: str | None = None,
    ) -> WorkflowMeta:
        with _publish_lock(self.project, workflow_id):
            return self._update_meta(workflow_id, name, description, type, filter_labels, backlog)

    def _update_meta(
        self, workflow_id: str, name: str | None, description: str | None, type: str | None,
        filter_labels: list[str] | None, backlog: str | None = None,
    ) -> WorkflowMeta:
        meta = self.meta(workflow_id)
        patch: dict[str, Any] = {}
        if name is not None:
            patch["name"] = name
        if description is not None:
            patch["description"] = description
        if type is not None:
            patch["type"] = type
        if filter_labels is not None:
            patch["filter_labels"] = list(filter_labels)
        if backlog is not None:
            patch["backlog"] = backlog
        new = WorkflowMeta.model_validate({**meta.model_dump(), **patch})
        self._write_meta(new)
        return new

    def publish(self, workflow_id: str, graph: WorkflowGraph, note: str | None = None) -> WorkflowVersion:
        with _publish_lock(self.project, workflow_id):
            if not self.exists(workflow_id):  # checked under the lock: a concurrent delete must not leave an orphan
                raise WorkflowNotFound(workflow_id)
            while True:
                nums = self._version_numbers(workflow_id)
                try:
                    version = self._write_version(workflow_id, (nums[-1] if nums else 0) + 1, graph, note)
                    break
                except FileExistsError:  # another process won the number
                    continue
            self._draft_path(workflow_id).unlink(missing_ok=True)
        return version

    def set_active(self, workflow_id: str, version: int | None) -> WorkflowMeta:
        with _publish_lock(self.project, workflow_id):
            meta = self.meta(workflow_id)
            if version is not None and version not in self._version_numbers(workflow_id):
                raise VersionNotFound(workflow_id, version)
            new = meta.model_copy(update={"active_version": version})
            self._write_meta(new)
            return new

    def put_draft(self, workflow_id: str, graph: WorkflowGraph) -> str:
        text = dump_graph(graph)
        with _publish_lock(self.project, workflow_id):  # an autosave racing a delete must not recreate the folder
            if not self.exists(workflow_id):
                raise WorkflowNotFound(workflow_id)
            path = self._draft_path(workflow_id)
            try:
                atomic_write(path, text)
                return mtime_iso(path)
            except FileNotFoundError:  # deleted by another process
                raise WorkflowNotFound(workflow_id) from None

    def delete_draft(self, workflow_id: str) -> None:
        if not self.exists(workflow_id):
            raise WorkflowNotFound(workflow_id)
        self._draft_path(workflow_id).unlink(missing_ok=True)

    def restore(self, workflow_id: str, n: int) -> str:
        return self.put_draft(workflow_id, self.version(workflow_id, n).graph)

    def delete(self, workflow_id: str) -> None:
        with _publish_lock(self.project, workflow_id):
            if not self.exists(workflow_id):
                raise WorkflowNotFound(workflow_id)
            self._delete_folder(workflow_id)

    def _delete_folder(self, workflow_id: str) -> None:
        for attempt in range(5):  # an in-flight draft autosave may drop a temp file in while we delete
            try:
                shutil.rmtree(self.dir(workflow_id))
                return
            except FileNotFoundError:
                return
            except OSError:
                if attempt == 4:
                    raise


def claim_label(workflow_id: str) -> str:
    """`claim_label("default") == "mifal:wf:default"`."""
    return f"mifal:wf:{workflow_id}"


NODE_PREFIX = "mifal:node:"


def node_label(node: str) -> str:
    """`node_label("barakbl-laptop") == "mifal:node:barakbl-laptop"`: the node that owns the issue."""
    return f"{NODE_PREFIX}{node}"


def claimed_node(labels: list[str]) -> str | None:
    """The node name of the first `mifal:node:<name>` label, or None."""
    for label in labels:
        if label.startswith(NODE_PREFIX) and len(label) > len(NODE_PREFIX):
            return label[len(NODE_PREFIX):]
    return None


def claimed_workflow(labels: list[str]) -> str | None:
    """The workflow id of the first `mifal:wf:<id>` label, or None."""
    for label in labels:
        if label.startswith("mifal:wf:") and len(label) > len("mifal:wf:"):
            return label[len("mifal:wf:"):]
    return None
