"""Small repos and run records for the Lab's bench tests (#1387). Everything lives under `tmp_path`: no test reads the real
`.mifal` folder or the real repo."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from mifal.config import Project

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
