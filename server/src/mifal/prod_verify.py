"""Prod verify (docs/prod.md): the board's autonomy setting, the merge train and the start of a `verify` run.

After the merge stage merges a PR, `Runtime.queue_verify` starts a `verify` run on the task when the workflow has a
Prod verify node ("After merge"), the board's mode is not Off and the repo has `.mifal/prod/`. The run itself is
`runtime/verify.py`. The train: per repo, the merge manager starts no merge while a verify run is queued, running or
waiting for approval."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Engine

from .config import Project
from .home import load_global_settings
from .prod import ProdService
from .schemas import ProdVerifyMode, ProdVerifyNode, RunRecord, WorkflowGraph
from .settings import get_setting, set_setting

MODE_PREFIX = "prod_verify_mode:"
#: run statuses that hold the train: the PR is merged and not verified yet
_OPEN = ("queued", "running", "interrupted", "waiting")


def mode_key(workflow_id: str) -> str:
    return f"{MODE_PREFIX}{workflow_id}"


def get_mode(engine: Engine, workflow_id: str) -> ProdVerifyMode:
    raw = get_setting(engine, mode_key(workflow_id))
    return raw if raw in ("off", "ask", "auto") else "off"


def set_mode(engine: Engine, workflow_id: str, mode: ProdVerifyMode) -> ProdVerifyMode:
    set_setting(engine, mode_key(workflow_id), mode)
    return get_mode(engine, workflow_id)


def verify_node(graph: WorkflowGraph | None) -> ProdVerifyNode | None:
    if graph is None:
        return None
    return next((n for n in graph.nodes if isinstance(n, ProdVerifyNode)), None)


def deploys_paused(project: Project) -> bool:
    """The global kill switch (Settings → Pause all deploys)."""
    return load_global_settings(project.home).pause_deploys


def prod_ready(project: Project) -> bool:
    return ProdService(project).configured()


def verify_enabled(project: Project, engine: Engine, graph: WorkflowGraph | None, workflow_id: str) -> bool:
    """A merged PR of this board gets verified: a Prod verify node, a mode other than Off, and a repo with prod."""
    return verify_node(graph) is not None and get_mode(engine, workflow_id) != "off" and prod_ready(project)


def open_verify_runs(index: Any) -> list[RunRecord]:
    """The repo's verify runs that are not over (the train waits for them), oldest first."""
    runs = [r for r in [*index.active(), *index.waiting()] if r.kind == "verify" and r.status in _OPEN]
    return sorted(runs, key=lambda r: (r.created_at, r.seq))


def train_detail(blocker: RunRecord) -> str:
    return f"waiting for the train (#{blocker.ticket} verifying)"
