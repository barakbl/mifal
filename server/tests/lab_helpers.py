"""Helpers of the Lab's tests: a scripted runner and an approved experiment (#1386), and small repos and run records for the
bench tests (#1387). Everything lives under `tmp_path`: no test reads the real `.mifal` folder or the real repo."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from pathlib import Path
from typing import Any

import yaml

from mifal import lab
from mifal.config import Project
from mifal.lab_runner import JobContext, JobResult, JobSpec, LabUsageLimited

REPO = "r"


class FakeRunner:
    """A runner with scripted jobs: `keys` are planned once, a job in `hold` waits for its `asyncio.Event`, one in `fail`
    raises, one in `limited` is refused with the usage limit. `calls` counts the runs of each key, `started` is set when a
    key's job begins."""

    billing = "subscription"

    def __init__(self, keys: tuple[str, ...] = ("a", "b"), max_usd: float = 2.0, cost: float = 1.0, verdict: str = "clear") -> None:
        self.keys, self.max_usd, self.cost, self.verdict = keys, max_usd, cost, verdict
        self.started_on: list[int] = []
        self.calls: dict[str, int] = {}
        self.begun: dict[str, asyncio.Event] = {}
        self.hold: dict[str, asyncio.Event] = {}
        self.fail: set[str] = set()
        self.limited: set[str] = set()
        self.unbookable: set[str] = set()  # returns a result that cannot be stored
        self.report_then_wait: set[str] = set()
        self.returns_after_cancel = False
        self.cancelled: list[str] = []
        self.finished_with: list[int] = []

    def start(self, engine, row) -> None:
        self.started_on.append(row.id)

    def begin_event(self, key: str) -> asyncio.Event:
        return self.begun.setdefault(key, asyncio.Event())

    def holding(self, key: str) -> asyncio.Event:
        """Make the job of `key` wait; set the event to let it go."""
        return self.hold.setdefault(key, asyncio.Event())

    async def plan(self, engine, row, jobs) -> list[JobSpec]:
        have = {j.key for j in jobs}
        return [JobSpec(key=k, title=f"job {k}", max_usd=self.max_usd) for k in self.keys if k not in have]

    async def run(self, job, ctx: JobContext) -> JobResult:
        self.calls[job.key] = self.calls.get(job.key, 0) + 1
        self.begin_event(job.key).set()
        if job.key in self.report_then_wait:
            ctx.report_cost(0.5)
        try:
            if job.key in self.hold:
                await self.hold[job.key].wait()
        except asyncio.CancelledError:
            self.cancelled.append(job.key)
            if self.returns_after_cancel:
                return JobResult({"late": True}, self.cost, "subscription")
            raise
        if job.key in self.fail:
            raise RuntimeError(f"job {job.key} broke")
        if job.key in self.limited:
            raise LabUsageLimited(None)
        if job.key in self.unbookable:
            return JobResult({"key": object()}, self.cost, "subscription")
        return JobResult({"key": job.key}, self.cost, "subscription")

    async def finish(self, engine, row, jobs) -> tuple[str, dict[str, Any]]:
        self.finished_with.append(row.id)
        return self.verdict, {"jobs": len(jobs)}


def install(monkeypatch, runner: FakeRunner | None = None) -> FakeRunner:
    runner = runner or FakeRunner()
    monkeypatch.setitem(lab.RUNNERS, ("trial", "planner"), runner)
    monkeypatch.setitem(lab.RUNNERS, ("explore", "planner"), runner)
    return runner


def body(**kw) -> dict[str, Any]:
    d = yaml.safe_load(lab.TEMPLATE)
    d.update(kw)
    return d


def approved(engine, repo: str = REPO, no_wait: bool = False, **kw) -> int:
    """An experiment moved to `running` by the real writers (a runner must be installed). `no_wait`: approved with the
    option "does not wait for tickets" (#1409)."""
    i = lab.create(engine, repo, body(**kw), "owner").id
    lab.submit(engine, repo, i, "owner")
    lab.approve(engine, repo, i, "owner", no_wait=no_wait)
    return i

_ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
}


def git(root: Path, *args: str, stdin: str | None = None) -> str:
    p = subprocess.run(["git", "-C", str(root), *args], input=stdin, capture_output=True, text=True, env=_ENV, check=False)
    assert p.returncode == 0, (args, p.stderr)
    return p.stdout.strip()


def make_repo(path: Path) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q", "-b", "main")
    commit(path, {"README.md": "# r\n", "server/base.py": "x = 1\n", ".gitignore": ".mifal/\n"}, "base")
    return path


def commit(repo: Path, files: dict[str, str | None], message: str) -> str:
    """Write the files (None deletes one) and commit them; returns the sha."""
    for name, text in files.items():
        p = repo / name
        if text is None:
            p.unlink()
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def project(repo: Path) -> Project:
    return Project(root=repo, config={})


def prompt_text(start: str, *, real_diff: tuple[str, ...] = (), brain: bool = True, section: bool = True) -> str:
    lines = ["# Issue #1: do a thing", "", "Plan it.", ""]
    if section:
        lines += [
            "## The worktree", "",
            f"Check the worktree (`git status`, `git log --oneline {start}..HEAD`, `git diff {start} --stat`) before you claim.",
            "", "The branch's real diff against `main` right now:",
        ]
        lines += [f"- `{f}` (+1 -0)" for f in real_diff] if real_diff else ["(empty: the branch is at `main`)"]
        lines.append("")
    if brain:
        lines += ["## Brain briefing", "", "### [[repos/x/conventions/a-note]]", "", "A note that must stay.", ""]
    return "\n".join(lines)


def prompt_with_notes(start: str, *, role: str = "planner", own_headings: bool = True, search: bool = False, pack: bool = True) -> str:
    """A saved Planner prompt with a real brain section (the one `brief.brain_section` writes, in the form of a pack or of a hub and
    a menu), between the worktree section and `## Your step` as `build_brief` puts it. The note has `##` and `###` headings of its own."""
    from mifal import brain_pack
    from mifal.runtime.brief import brain_section

    body = "A note that must stay.\n"
    if own_headings:
        body += "\n## Your step\n\nA heading named like a real section.\n\n### Time limit\n\nAnd another one.\n"
    nid = "repos/x/conventions/a-note"
    if pack:
        section = brain_section(
            role=role, hub="", menu="", vault="/v", repo="x/r", search=search,
            pack=brain_pack.Pack(core="Core of the repo.", notes=[(nid, f"# A note\n\n{body}")]),
        )
    else:
        section = brain_section(role=role, hub=f"The hub.\n\n{body}", menu=f"- [[{nid}]] a note about decisions\n  /decisions/x.md", vault="/v", repo="x/r", search=search)
    return prompt_text(start, brain=False) + "\n" + section + "\n\n## Your step\n\n- Node: **Planner** (attempt 1)\n- Role: planner\n"


def write_run(
    proj: Project, ticket: int, seq: int = 1, *, base_sha: str, start: str | None = None, pr: int | None = None,
    status: str = "succeeded", kind: str = "issue", plan_files: list[str] | None = ("server/a.py",), prompt: str | None = "",
    created_at: str = "2026-01-01T00:00:00+00:00", real_diff: tuple[str, ...] = (), section: bool = True, main_merges: tuple[str, ...] = (),
    planner_succeeded: bool = True,
) -> Path:
    """One `run.json` with a Planner step (`prompt.md`, `planner.json`) and a first Coder round. `prompt=""` writes the default
    prompt, None writes none; `plan_files=None` writes no `planner.json`."""
    run_dir = proj.mifal_dir / "runtime" / str(ticket) / "runs" / str(seq)
    step_dir = run_dir / "steps" / "02-planner"
    step_dir.mkdir(parents=True, exist_ok=True)
    if prompt is not None:
        (step_dir / "prompt.md").write_text(prompt or prompt_text(start or base_sha, real_diff=real_diff, section=section), encoding="utf-8")
    if plan_files is not None:
        (step_dir / "planner.json").write_text(json.dumps({"files": list(plan_files)}), encoding="utf-8")
    steps = [
        {"id": "02-planner", "index": 2, "role": "planner", "node_type": "agent", "status": "succeeded" if planner_succeeded else "failed",
         "files": {"prompt": "prompt.md", "planner": "planner.json"}},
        {"id": "04-coder", "index": 4, "role": "coder", "node_type": "agent", "status": "succeeded", "attempt": 1},
    ]
    data = {
        "ticket": str(ticket), "seq": seq, "kind": kind, "status": status, "base_sha": base_sha, "created_at": created_at,
        "pr": {"number": pr, "url": "u"} if pr is not None else None, "steps": steps, "main_merges": list(main_merges), "clean_merges": [],
    }
    path = run_dir / "run.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path
