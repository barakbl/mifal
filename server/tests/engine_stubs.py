"""Test harness for the engine: a real git repo with a bare origin, FakeGitHub, scripted agents and checks."""

from __future__ import annotations

import asyncio
import subprocess
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import repo_template
import yaml
from timing import limit

from mifal import autonomy
from mifal.config import Project, load_project
from mifal.db import create_tables, make_engine
from mifal.github.fake import FakeGitHub
from mifal.initialize import seed_repo
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.bus import EventBus
from mifal.runtime.engine import Runtime
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.ports import CheckRequest, Ports
from mifal.schemas import CheckRunResult, RepoSettings, RunRecord
from mifal.settings import save_repo_settings
from mifal.vcs.git import GitCli
from mifal.workflows import WorkflowStore


def sh(*args: str, cwd: Path) -> str:
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def make_repo(root: Path) -> Path:
    """`root` becomes a git repo on `main` with one commit pushed to a bare `origin.git` next to it."""
    if repo_template.copy_repo(root, root.parent / "origin.git"):
        return root.parent / "origin.git"
    root.mkdir(parents=True, exist_ok=True)
    sh("git", "init", "-b", "main", cwd=root)
    sh("git", "config", "user.email", "t@example.com", cwd=root)
    sh("git", "config", "user.name", "Test", cwd=root)
    (root / "README.md").write_text("# demo\n")
    (root / ".gitignore").write_text(".mifal/\n")
    sh("git", "add", "-A", cwd=root)
    sh("git", "commit", "-m", "init", cwd=root)
    bare = root.parent / "origin.git"
    sh("git", "clone", "--bare", str(root), str(bare), cwd=root.parent)
    sh("git", "remote", "add", "origin", str(bare), cwd=root)
    sh("git", "fetch", "origin", cwd=root)
    sh("git", "branch", "--set-upstream-to=origin/main", "main", cwd=root)
    return bare


class NullBaseline:
    """No baselines: the real service would run the scripted checks again on the base commit and eat their results."""

    async def get(self, *args: Any, **kw: Any) -> None:
        return None

    def prefetch(self, *args: Any, **kw: Any) -> None:
        pass

    def seed(self, *args: Any, **kw: Any) -> None:
        pass


class ScriptedChecks:
    """CheckRunner stub: `results["run-tests.sh"] = ["fail", "pass"]` consumed in order, the last one repeats."""

    def __init__(self, results: dict[str, list[str]] | None = None, delay_s: float = 0.0) -> None:
        self.results = results or {}
        self.delay_s = delay_s
        self.calls: list[CheckRequest] = []

    async def run(self, req: CheckRequest) -> CheckRunResult:
        self.calls.append(req)
        await asyncio.sleep(self.delay_s)
        seen = sum(1 for c in self.calls if c.script.name == req.script.name)
        seq = self.results.get(req.script.name, ["pass"])
        status = seq[min(seen, len(seq)) - 1]
        (req.step_dir).mkdir(parents=True, exist_ok=True)
        (req.step_dir / "stdout.log").write_text(f"{req.script.name} -> {status}\n")
        return CheckRunResult(
            status=status, summary=f"{req.script.stem} {status}ed" if status == "pass" else f"{req.script.stem} failed: 2 problems",  # type: ignore[arg-type]
            exit_code=0 if status == "pass" else 1, duration_ms=1,
        )


def reviewer(node: str, verdict: str = "request_changes", **extra: Any) -> dict[str, Any]:
    """A fake-agent rule making reviewer `node` return a verdict with one blocking finding."""
    findings = [{"severity": "blocking", "summary": f"{node} found a problem", "file": "a.py", "line": 3}]
    rule: dict[str, Any] = {
        "match": {"node": node, **{k: v for k, v in extra.items() if k == "attempt"}},
        "structured": {
            "verdict": verdict, "summary": f"{node} says {verdict} after reading the whole diff and the tests",
            "findings": findings if verdict == "request_changes" else [],
        },
    }
    return rule


@dataclass
class Harness:
    tmp: Path
    responses: list[dict[str, Any]] = field(default_factory=list)
    defaults: dict[str, Any] = field(default_factory=dict)
    checks: ScriptedChecks = field(default_factory=ScriptedChecks)
    runtime_settings: dict[str, Any] = field(default_factory=dict)
    #: workflow to activate (version 1) on creation; None = leave every workflow inactive
    workflow: str | None = "default"
    #: keep the seed's `paths` filters (UI/UX reviewers only run for web/** changes); off so every reviewer runs
    keep_paths: bool = False
    #: #739: keep the review panel rule (a small low-risk change skips Code and Security); off so every reviewer runs
    panel: bool = False
    #: issue #622: the board's autonomy default (None = 3, decide for me: the Planner never asks)
    autonomy: int | None = None
    #: the engine's background loops (`engine.LOOPS`). Only the scheduler, which acts on what the test queued: the others
    #: act on their own clock and race the test. A test about another loop names it.
    loops: Collection[str] = ("scheduler",)

    def __post_init__(self) -> None:
        self.root = self.tmp / "proj"
        self.bare = make_repo(self.root)
        seed_repo(load_project(self.root))
        self.project: Project = load_project(self.root)
        if self.runtime_settings:  # per-repo overrides (RepoSettings fields)
            save_repo_settings(self.project, RepoSettings.model_validate(self.runtime_settings))
        self.engine = make_engine(self.project.db_path)
        create_tables(self.engine)
        if self.autonomy is not None:
            autonomy.set_default(self.engine, self.workflow or "default", self.autonomy)  # type: ignore[arg-type]
        self.paths = RuntimePaths(self.project)
        self.bus = EventBus()
        self.gh = FakeGitHub()
        script = self.tmp / "agents.yaml"
        script.write_text(yaml.safe_dump({"defaults": self.defaults, "responses": self.responses}))
        self.agents = FakeAgentRunner(script)
        self.git = GitCli(self.root)
        self.ports = Ports(github=self.gh, git=self.git, agents=self.agents, checks=self.checks, fake=True)  # type: ignore[arg-type]
        if not self.keep_paths or not self.panel:
            self._drop_paths(drop_paths=not self.keep_paths)
        if self.workflow is not None:
            WorkflowStore(self.project).set_active(self.workflow, 1)
        self.rt = self.make_runtime()

    def _drop_paths(self, drop_paths: bool = True) -> None:
        """Rewrite version 1 of every workflow without agent `paths` and with `run_on: every`, so engine tests run all five
        reviewers."""
        from mifal.util import atomic_write
        from mifal.workflows import _dump, version_file_name

        store = WorkflowStore(self.project)
        for wf_id in store.ids():
            v = store.version(wf_id, 1)
            for node in v.graph.nodes:
                if node.type == "agent":
                    if drop_paths:
                        node.paths = None
                    if not self.panel:
                        node.run_on = "every"
            atomic_write(store._versions_dir(wf_id) / version_file_name(1), _dump(v.model_dump(mode="json")))

    def make_runtime(self, mode: str = "ui") -> Runtime:
        rt = Runtime(self.project, self.engine, self.bus, mode=mode, ports=self.ports, loops=self.loops)  # type: ignore[arg-type]
        rt._baseline = NullBaseline()  # type: ignore[assignment]
        rt.comment_debounce_s = 0.0
        rt.watch_interval_s = 0.05
        rt.tick_s = 0.05
        rt.stack_wait_s = 0.0  # a stack starts at once; the tests of the wait set it
        return rt

    # ---- helpers ----
    def issue(self, title: str = "Fix the thing", labels: tuple[str, ...] = ("mifal:ready",), **kw: Any) -> int:
        return self.gh.add_issue(title, body="Please fix.", labels=labels, **kw).number

    def add_workflow(
        self, workflow_id: str, trigger: str | None = None, *, type_id: str = "dev", activate: bool = True,
        created_at: str | None = None,
    ) -> None:
        """A second workflow: a copy of `default` v1 whose Start node listens for `trigger` (default: the same)."""
        from mifal.schemas import WorkflowMeta

        store = WorkflowStore(self.project)
        graph = store.latest("default").graph.model_copy(deep=True)
        if trigger:
            next(n for n in graph.nodes if n.type == "start").trigger_label = trigger
        store.create(WorkflowMeta(
            id=workflow_id, name=workflow_id.title(), description="Test workflow", type=type_id,
            created_at=created_at or f"2026-01-01T00:00:{len(store.ids()):02d}+00:00",
        ), graph)
        if activate:
            store.set_active(workflow_id, 1)

    def labels(self, number: int) -> list[str]:
        """GitHub labels of the issue without the `mifal:wf:` claim label and the risk labels (they outlive runs)."""
        return [x for x in self.gh.labels_of(number) if not x.startswith(("mifal:wf:", "mifal:risk:"))]

    def record(self, number: int | str, seq: int | None = None) -> RunRecord:
        ticket = str(number)
        return self.rt.index.load(ticket, seq or self.paths.list_seqs(ticket)[-1])

    def events(self, number: int | str, seq: int | None = None) -> list[dict[str, Any]]:
        import json

        t = str(number)
        path = self.paths.events(t, seq or self.paths.list_seqs(t)[-1])
        return [json.loads(line) for line in path.read_text().splitlines()]

    async def run_to_idle(self, timeout: float = 60) -> None:
        await self.rt.sync_now()
        await self.rt.run_until_idle(limit(timeout), background=True)

    def step_names(self, rec: RunRecord) -> list[str]:
        return [f"{s.index:02d}-{s.node_name}" for s in rec.steps]


def _timeout_message(timeout: float, value: Any, pred: Any, describe: Callable[[], str] | None) -> str:
    """One message for both wait helpers: the scaled timeout, the last value and, when given, the runs still active."""
    extra = f"; {describe()}" if describe is not None else ""
    return f"condition not met after {timeout}s (last value: {value!r}, predicate: {pred!r}{extra})"


async def wait_for(pred, timeout: float = 30.0, interval: float = 0.005, describe: Callable[[], str] | None = None):
    """Poll `pred()` until truthy; returns its value or raises TimeoutError.

    The deadline is `limit(timeout)`, so `MIFAL_TEST_TIME_FACTOR` scales it. The default is generous on purpose: under
    `pytest -n N` a loaded machine can starve the event loop for seconds, and a passing test never waits the full time.
    `describe` names what is still going on (the active runs) in the timeout error."""
    loop = asyncio.get_running_loop()
    scaled = limit(timeout)
    end = loop.time() + scaled
    value = pred()
    while not value and loop.time() < end:
        await asyncio.sleep(interval)
        value = pred()
    if not value:
        raise TimeoutError(_timeout_message(scaled, value, pred, describe))
    return value


def wait_for_sync(pred, timeout: float = 30.0, interval: float = 0.05, describe: Callable[[], str] | None = None):
    """`wait_for` for tests without an event loop (the API tests): the same scaled deadline and message."""
    end = time.monotonic() + limit(timeout)
    value = pred()
    while not value and time.monotonic() < end:
        time.sleep(interval)
        value = pred()
    if not value:
        raise TimeoutError(_timeout_message(limit(timeout), value, pred, describe))
    return value


def slow(node: str, delay_s: float, **extra: Any) -> dict[str, Any]:
    return {"match": {"node": node}, "delay_s": delay_s, **extra}


class FlakyReviewer:
    """Agent runner wrapper: the first `invalid` calls of reviewer `node` return no structured output."""

    def __init__(self, inner: Any, node: str, invalid: int) -> None:
        self.inner, self.node, self.invalid, self.calls = inner, node, invalid, 0

    async def run(self, req: Any, on_trace: Any) -> Any:
        result = await self.inner.run(req, on_trace)
        if req.node_name == self.node:
            self.calls += 1
            if self.calls <= self.invalid:
                result.structured = {"nonsense": True}
        return result
