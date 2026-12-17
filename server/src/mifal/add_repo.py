"""Hub-side glue for the "Add repo" job (#1019): the account, the job runner and what a created repo needs after it
is registered (no explorer until the first merged PR, an optional design workflow)."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from sqlmodel import Session

from . import checks, templates
from .github.account import GitHubAccountPort, make_account
from .repo_job import AddJobs, Hooks
from .runtime import explore_after_merge
from .runtime.paths import RuntimePaths
from .schemas import AddRepoRequest, GlobalSettings
from .home import load_global_settings, save_global_settings
from .util import iso
from .workflows import WorkflowMeta, WorkflowStore

if TYPE_CHECKING:
    from .hub import Hub

log = logging.getLogger("mifal.add_repo")

DESIGN_TYPE = "design"
DESIGN_WORKFLOW_ID = "design"
REGISTER_TIMEOUT_S = 120


def design_available() -> bool:
    return templates.has_template(DESIGN_TYPE)


def account_of(hub: "Hub") -> GitHubAccountPort:
    if hub.github_account is None:
        hub.github_account = make_account()
    return hub.github_account


def jobs_of(hub: "Hub", loop: asyncio.AbstractEventLoop | None = None) -> AddJobs:
    """The hub's job runner (made on first use). `loop` is the hub's event loop: the job thread registers the repo
    through it."""
    if loop is not None:
        hub.add_jobs_loop = loop
    if hub.add_jobs is None:
        hub.add_jobs = AddJobs(hub.home.root, Hooks(
            account=lambda: account_of(hub),
            register=lambda folder, explore: _register(hub, folder, explore),
            after_create=lambda repo_id, folder, seed: _after_create(hub, repo_id, seed),
            publish=hub.bus.publish,
        ))
    return hub.add_jobs


def _register(hub: "Hub", folder: Path, explore: bool) -> str:
    """Add `folder` as a repo, or return the id it already has. Runs on the job thread."""
    for row in hub._all_rows():
        try:
            if Path(row.path).resolve() == folder.resolve():
                return row.id
        except OSError:
            continue
    loop = hub.add_jobs_loop
    if loop is None:
        raise RuntimeError("the add job has no event loop")
    fut = asyncio.run_coroutine_threadsafe(hub.add(AddRepoRequest(path=str(folder), explore=explore)), loop)
    return fut.result(REGISTER_TIMEOUT_S).repo.id


def _after_create(hub: "Hub", repo_id: str, seed_design: bool) -> None:
    ctx = hub.get(repo_id)
    explore_after_merge.defer(RuntimePaths(ctx.project))
    if seed_design:
        seed_design_workflow(ctx)


def seed_design_workflow(ctx: object) -> bool:
    """Create the `design` workflow from the packaged template (not activated). False when there is no template or
    the repo has one already."""
    project = ctx.project  # type: ignore[attr-defined]
    store: WorkflowStore = ctx.workflows  # type: ignore[attr-defined]
    if store.exists(DESIGN_WORKFLOW_ID):
        return False
    with Session(ctx.engine) as session:  # type: ignore[attr-defined]
        ids = {c.path: c.id for c in checks.scan_checks(project, session) if c.id}
    graph = templates.load_template(DESIGN_TYPE, ids)
    if graph is None:
        return False
    from datetime import datetime, timezone

    meta = WorkflowMeta(
        id=DESIGN_WORKFLOW_ID, name="Design studio", description="Shape an idea into a design before building it",
        type=DESIGN_TYPE, created_at=iso(datetime.now(timezone.utc)), active_version=None,
    )
    store.create(meta, graph, note="Created from the design template")
    templates.ensure_template_files(project, graph)
    ctx.bus.workflows()  # type: ignore[attr-defined]
    return True


def remember(hub: "Hub", owner: str, visibility: str, parent: str) -> GlobalSettings:
    from .home import remember_add_repo

    return remember_add_repo(hub.home, owner, visibility, parent)
