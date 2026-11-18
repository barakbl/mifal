"""Test harness for the engine: a real git repo with a bare origin, FakeGitHub, scripted agents and checks."""

from __future__ import annotations

import asyncio
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from mifal.config import Project, load_project
from mifal.db import create_tables, make_engine
from mifal.github.fake import FakeGitHub
from mifal.initialize import init_project
from mifal.runtime.agent_fake import FakeAgentRunner
from mifal.runtime.bus import EventBus
from mifal.runtime.engine import Runtime
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.ports import CheckRequest, Ports
from mifal.schemas import CheckRunResult, RunRecord, RuntimeSettings
from mifal.settings import ACTIVE_FACTORY, load_settings, save_settings, set_setting
from mifal.vcs.git import GitCli


def sh(*args: str, cwd: Path) -> str:
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def make_repo(root: Path) -> Path:
    """`root` becomes a git repo on `main` with one commit pushed to a bare `origin.git` next to it."""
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
            "verdict": verdict, "summary": f"{node} says {verdict}",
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
    factory: str = "default"

    def __post_init__(self) -> None:
        self.root = self.tmp / "proj"
        self.bare = make_repo(self.root)
        init_project(self.root)
        self.project: Project = load_project(self.root)
        if self.runtime_settings:
            current = load_settings(self.project).model_dump()
            save_settings(self.project, RuntimeSettings.model_validate({**current, **self.runtime_settings}))
        self.engine = make_engine(self.project.db_path)
        create_tables(self.engine)
        self.paths = RuntimePaths(self.project)
        self.bus = EventBus()
        self.gh = FakeGitHub()
        script = self.tmp / "agents.yaml"
        script.write_text(yaml.safe_dump({"defaults": self.defaults, "responses": self.responses}))
        self.agents = FakeAgentRunner(script)
        self.git = GitCli(self.root)
        self.ports = Ports(github=self.gh, git=self.git, agents=self.agents, checks=self.checks, fake=True)  # type: ignore[arg-type]
        set_setting(self.engine, ACTIVE_FACTORY, self.factory)
        self.rt = self.make_runtime()

    def make_runtime(self, mode: str = "ui") -> Runtime:
        rt = Runtime(self.project, self.engine, self.bus, mode=mode, ports=self.ports)  # type: ignore[arg-type]
        rt.comment_debounce_s = 0.0
        rt.watch_interval_s = 0.05
        rt.tick_s = 0.05
        return rt

    # ---- helpers ----
    def issue(self, title: str = "Fix the thing", labels: tuple[str, ...] = ("mifal:ready",), **kw: Any) -> int:
        return self.gh.add_issue(title, body="Please fix.", labels=labels, **kw).number

    def record(self, number: int | str, seq: int | None = None) -> RunRecord:
        ticket = str(number)
        return self.rt.index.load(ticket, seq or self.paths.list_seqs(ticket)[-1])

    def events(self, number: int | str, seq: int | None = None) -> list[dict[str, Any]]:
        import json

        t = str(number)
        path = self.paths.events(t, seq or self.paths.list_seqs(t)[-1])
        return [json.loads(line) for line in path.read_text().splitlines()]

    async def run_to_idle(self, timeout: float = 30) -> None:
        await self.rt.sync_now()
        await self.rt.run_until_idle(timeout)

    def step_names(self, rec: RunRecord) -> list[str]:
        return [f"{s.index:02d}-{s.node_name}" for s in rec.steps]


async def wait_for(pred, timeout: float = 10.0, interval: float = 0.02):
    """Poll `pred()` until truthy; returns its value or raises TimeoutError."""
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        value = pred()
        if value:
            return value
        await asyncio.sleep(interval)
    raise TimeoutError("condition not met")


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
