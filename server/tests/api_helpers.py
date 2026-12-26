"""Shared fixtures-as-functions for the API/board tests: a stub engine and run-file builders."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Collection
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlmodel import Session

from mifal.app import create_app
from mifal.checks import scan_checks
from mifal.config import Project
from mifal.db import IssueRow
from mifal.github.fake import FakeGitHub
from mifal.hub import RepoContext
from mifal.runtime.bus import Bus
from mifal.runtime.paths import RuntimePaths, step_id
from mifal.runtime.ports import FakeGitHubState, Ports
from mifal.runtime.runindex import RunIndex, save_record
from mifal.runtime.slots import RunSlots
from mifal.schemas import (
    AddRepoRequest,
    IssueRef,
    MoveIssueRequest,
    PrRef,
    RunError,
    RunRecord,
    RunSummary,
    RuntimeStatus,
    StepRecord,
    WorkflowGraph,
    WorkflowMeta,
)
from mifal.templates import load_template
from mifal.workflows import WorkflowStore, dump_graph

R = "/api/repos/test"  # the `client` fixture registers the tmp project under this id


def git_init(path: Path) -> None:
    """Make `path` a git work tree top level (idempotent)."""
    path.mkdir(parents=True, exist_ok=True)
    if not (path / ".git").exists():
        subprocess.run(["git", "init", "-q", str(path)], check=True)


@contextmanager
def app_client(
    project: Project, web_dist: Path, *, repo_id: str = "test", runtime_factory=None, start_runtime: bool | None = None,
    register: bool = True, background: bool = False, loops: Collection[str] = (),
):
    """A TestClient on a fresh app (home from $MIFAL_HOME) with `project` registered as `repo_id`. Frozen by default:
    no hub or runtime loop runs, so nothing races the test's own seeding and requests. `loops` names the engine loops the
    test needs (`loops=("scheduler",)` to start queued runs); `background=True` is the whole moving server."""
    git_init(project.root)
    app = create_app(web_dist=web_dist, runtime_factory=runtime_factory, start_runtime=start_runtime, background=background,
                     runtime_loops=True if background else loops)
    with TestClient(app) as c:
        if register and repo_id not in app.state.hub.ids():
            c.portal.call(app.state.hub.add, AddRepoRequest(path=str(project.root), id=repo_id, explore=False))
        yield c


def engine_loops(request: pytest.FixtureRequest) -> tuple[str, ...]:
    """The loops the test asked for with `@pytest.mark.engine("scheduler", ...)` (docs/flaky-tests.md, "A still engine");
    none without the marker. The marker closest to the test wins, so a test can override its file's `pytestmark`."""
    marker = request.node.get_closest_marker("engine")
    return tuple(marker.args) if marker is not None else ()


def ctx_of(client: TestClient, repo_id: str = "test") -> RepoContext:
    return client.app.state.hub.get(repo_id)


def iso_ago(seconds: float = 0) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat()


class StubRuntime:
    """Minimal `RuntimeLike`: records calls, answers from canned values. Uses the real RunIndex."""

    def __init__(self, project: Project, engine: Engine, bus: Bus) -> None:
        self.project = project
        self.bus = bus
        self.index = RunIndex(project, engine)
        self.ports = Ports(github=FakeGitHub(state=FakeGitHubState()), git=None, agents=None, checks=None, fake=True)  # type: ignore[arg-type]
        self.paused = False
        self.started = False
        self.stopped = False
        self.calls: list[tuple[str, Any]] = []
        self.activity: list[str] = []  # note_activity reasons (#259)
        self.errors: dict[str, Exception] = {}

    @property
    def active(self) -> dict[str, int]:
        """workflow id -> active version, read from the store."""
        return {m.id: m.active_version for m in WorkflowStore(self.project).list() if m.active_version}

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.stopped = True

    def status(self) -> RuntimeStatus:
        return RuntimeStatus(
            state="paused" if self.paused else "running", active_workflows=sorted(self.active), repo="acme/widgets",
            last_sync_at="2026-01-01T00:00:00+00:00",
        )

    def _maybe_raise(self, name: str) -> None:
        if name in self.errors:
            raise self.errors[name]

    def wake(self) -> None:
        self.calls.append(("wake", None))

    def note_activity(self, reason: str = "") -> None:
        self.activity.append(reason)

    async def sync_now(self) -> RuntimeStatus:
        self.calls.append(("sync", None))
        return self.status()

    async def pause(self) -> RuntimeStatus:
        self.paused = True
        return self.status()

    async def resume(self) -> RuntimeStatus:
        self.paused = False
        return self.status()

    def active_workflows(self) -> list[WorkflowMeta]:
        metas = [m for m in WorkflowStore(self.project).list() if m.active_version is not None]
        return sorted(metas, key=lambda m: (m.created_at, m.id))

    async def set_active_version(self, workflow_id: str, version: int | None) -> None:
        self.calls.append(("set_active_version", (workflow_id, version)))
        self._maybe_raise("set_active_version")
        WorkflowStore(self.project).set_active(workflow_id, version)

    async def move_issue(self, number: int, req: MoveIssueRequest) -> str | None:
        self.calls.append(("move", (number, req)))
        self._maybe_raise("move")
        return req.workflow

    async def claim_issue(self, number: int, workflow_id: str) -> None:
        self.calls.append(("claim", (number, workflow_id)))
        self._maybe_raise("claim")

    async def recheck_design(self, number: int) -> int:
        self.calls.append(("recheck_design", number))
        self._maybe_raise("recheck_design")
        return 2

    def picks_review(self, number: int) -> tuple[Any, Any]:
        """Same contract as `Engine.picks_review`: NotWaiting, or LookupError when the question has no answer round."""
        from mifal.runtime.engine import NotWaiting

        record = self.index.latest_for_issue(number)
        step = next((s for s in (record.steps if record else []) if s.status == "waiting" and s.review is not None), None)
        if record is None or record.status != "waiting" or step is None:
            raise NotWaiting(number)
        if step.review.picks is None:
            raise LookupError("this question has no answer round")
        return record, step

    def _summary(self, ticket: str) -> RunSummary:
        return RunSummary(
            ticket=ticket, seq=1, kind="issue", status="queued", workflow_id=next(iter(self.active), None), issue=None,
            created_at=iso_ago(), started_at=None, finished_at=None, duration_ms=None, cost_usd=0.0, error=None,
            pr=None,
        )

    async def cancel_issue(self, number: int) -> RunSummary:
        self.calls.append(("cancel", number))
        self._maybe_raise("cancel")
        return self._summary(str(number))

    async def retry_issue(
        self, number: int, mode: str, from_seq: int | None = None, confirm_replace: bool = False,
        ok_texts: dict[str, str] | None = None,
    ) -> RunSummary:
        self.calls.append(("retry", (number, mode) if from_seq is None else (number, mode, from_seq)))
        self._maybe_raise("retry")
        return self._summary(str(number))

    async def rerun_reviews(self, number: int) -> RunSummary:
        self.calls.append(("rerun_reviews", number))
        self._maybe_raise("rerun_reviews")
        return self._summary(str(number))

    async def send_back(self, number: int, note: str, model: str | None = None, effort: str | None = None) -> RunSummary:
        self.calls.append(("send_back", (number, note) if model is None and effort is None else (number, note, model, effort)))
        self._maybe_raise("send_back")
        return self._summary(str(number))

    async def one_more_round(self, number: int) -> dict:
        self.calls.append(("one_more_round", number))
        self._maybe_raise("one_more_round")
        return {"available": True, "pr": 11, "note": "- [blocking] left"}

    async def stack_retry_blocker(self, number: int) -> RunSummary:
        self.calls.append(("stack_retry_blocker", number))
        self._maybe_raise("stack_retry_blocker")
        return self._summary(str(number))

    async def stack_unstack(self, number: int) -> RunSummary:
        self.calls.append(("stack_unstack", number))
        self._maybe_raise("stack_unstack")
        return self._summary(str(number))

    async def release_hold(self, number: int) -> RunSummary:
        self.calls.append(("release_hold", number))
        self._maybe_raise("release_hold")
        return self._summary(str(number))

    async def stack_cancel(self, number: int) -> list[RunSummary]:
        self.calls.append(("stack_cancel", number))
        self._maybe_raise("stack_cancel")
        return [self._summary(str(number))]

    async def start_explore(self) -> RunSummary:
        self.calls.append(("explore", None))
        self._maybe_raise("explore")
        return self._summary("explore")

    async def cancel_explore(self) -> RunSummary:
        self.calls.append(("cancel_explore", None))
        self._maybe_raise("cancel_explore")
        return self._summary("explore")


def stub_factory(holder: list[StubRuntime] | None = None):
    def make(ctx: RepoContext, slots: RunSlots, mode: str) -> StubRuntime:
        rt = StubRuntime(ctx.project, ctx.engine, ctx.bus)
        if holder is not None:
            holder.append(rt)
        return rt

    return make


def default_graph(project: Project, engine: Engine, type_id: str = "dev") -> WorkflowGraph:
    """The type's template resolved against this project's checks."""
    with Session(engine) as session:
        ids = {c.path: c.id for c in scan_checks(project, session) if c.id}
    graph = load_template(type_id, ids)
    assert graph is not None
    return graph


def save_workflow(
    project: Project, engine: Engine, workflow_id: str = "default", *, graph: WorkflowGraph | None = None,
    type_id: str = "dev", activate: bool = False,
) -> WorkflowGraph:
    """Make sure workflow `workflow_id` exists (v1 = `graph` or the type template); optionally activate v1."""
    store = WorkflowStore(project)
    graph = graph or default_graph(project, engine, type_id)
    if not store.exists(workflow_id):
        store.create(WorkflowMeta(
            id=workflow_id, name=workflow_id.title(), description="Test workflow", type=type_id,
            created_at=iso_ago(), active_version=None,
        ), graph)
    if activate:
        store.set_active(workflow_id, 1)
    return graph


def add_issue(engine: Engine, number: int, *, title: str | None = None, labels: list[str] | None = None,
              state: str = "open", updated_at: str | None = None, queue_pos: float | None = None,
              ready_since: datetime | None = None, workflow_id: str | None = None) -> None:
    with Session(engine) as s:
        s.merge(IssueRow(
            number=number, title=title or f"Issue {number}", state=state, url=f"https://github.com/acme/widgets/issues/{number}",
            labels_json=json.dumps(labels or []), created_at="2026-01-01T00:00:00+00:00",
            updated_at=updated_at or f"2026-01-01T00:00:{number % 60:02d}+00:00", queue_pos=queue_pos, ready_since=ready_since,
            workflow_id=workflow_id,
        ))
        s.commit()


def step(index: int, node_id: str, name: str, ntype: str = "agent", status: str = "succeeded", **kw: Any) -> StepRecord:
    return StepRecord(id=step_id(index, name), index=index, node_id=node_id, node_type=ntype, node_name=name,  # type: ignore[arg-type]
                      status=status, **kw)  # type: ignore[arg-type]


def write_run(
    project: Project, engine: Engine, ticket: str, seq: int, *, status: str, steps: list[StepRecord] | None = None,
    active: list[str] | None = None, kind: str = "issue", workflow: WorkflowGraph | None = None,
    workflow_id: str | None = None, workflow_version: int | None = None,
    error: RunError | None = None, pr: PrRef | None = None, started_at: str | None = None,
    duration_ms: int | None = None, cost_usd: float = 0.0,
) -> RunRecord:
    paths = RuntimePaths(project)
    record = RunRecord(
        ticket=ticket, seq=seq, kind=kind, status=status,  # type: ignore[arg-type]
        workflow_id=workflow_id, workflow_version=workflow_version,
        issue=IssueRef(number=int(ticket), title=f"Issue {ticket}", url="u") if ticket.isdigit() else None,
        created_at=iso_ago(60), started_at=started_at, duration_ms=duration_ms, cost_usd=cost_usd,
        steps=steps or [], active=active or [], error=error, pr=pr,
    )
    save_record(paths, record)
    if workflow is not None:
        paths.run_workflow(ticket, seq).parent.mkdir(parents=True, exist_ok=True)
        paths.run_workflow(ticket, seq).write_text(dump_graph(workflow), encoding="utf-8")
    RunIndex(project, engine).upsert(record)
    return record


def add_repo_dir(client: TestClient, path: Path, repo_id: str, github: str | None = None) -> None:
    """Create a git work tree at `path` (optionally with a GitHub `origin`) and register it in the app's hub."""
    git_init(path)
    if github:
        subprocess.run(["git", "-C", str(path), "remote", "add", "origin", f"https://github.com/{github}.git"], check=True)
    client.portal.call(client.app.state.hub.add, AddRepoRequest(path=str(path), id=repo_id, explore=False))


def set_features(home, **by_setting: bool) -> None:
    """Turn mifal's own toggles on or off, named by the setting each replaced (`skill_buttons=True`, ...)."""
    from mifal import features

    for key, on in by_setting.items():
        features.set_feature(home, features.LEGACY_SETTINGS[key], "on" if on else "off", by="test")
