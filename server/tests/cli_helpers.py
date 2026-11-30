"""Shared helpers for the CLI tests: tmp git repos with a bare origin, registered through the CLI."""

from __future__ import annotations

import subprocess
from pathlib import Path

from api_helpers import save_workflow
from repo_template import copy_repo
from typer.testing import CliRunner

from mifal.cli import app
from mifal.config import Project, load_project
from mifal.db import create_tables, make_engine
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.ports import FakeGitHubState, GhIssueDetail

runner = CliRunner()


def sh(*args: str, cwd: Path) -> None:
    subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True)


def make_git_repo(root: Path, *, origin: bool = False) -> Path:
    """A git work tree at `root` (the top level); `origin=True` also adds a bare origin next to it."""
    bare = root.parent / f"{root.name}-origin.git" if origin else None
    if copy_repo(root, bare):
        return root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    sh("git", "init", "-b", "main", cwd=root)
    sh("git", "config", "user.email", "t@example.com", cwd=root)
    sh("git", "config", "user.name", "Test", cwd=root)
    (root / "README.md").write_text("# demo\n")
    (root / ".gitignore").write_text(".mifal/\n")
    sh("git", "add", "-A", cwd=root)
    sh("git", "commit", "-m", "init", cwd=root)
    if origin:
        bare = root.parent / f"{root.name}-origin.git"
        sh("git", "clone", "--bare", str(root), str(bare), cwd=root.parent)
        sh("git", "remote", "add", "origin", str(bare), cwd=root)
        sh("git", "fetch", "origin", cwd=root)
    return root.resolve()


def add_repo(root: Path, repo_id: str, *extra: str) -> Project:
    """`mifal repo add ROOT --id ID --no-explore` (MIFAL_HOME must point at a tmp dir)."""
    result = runner.invoke(app, ["repo", "add", str(root), "--id", repo_id, "--no-explore", *extra])
    assert result.exit_code == 0, result.output
    return load_project(root)


def activate_default_workflow(project: Project) -> None:
    engine = make_engine(project.db_path)
    create_tables(engine)
    save_workflow(project, engine, "default", activate=True)
    engine.dispose()


def deactivate_workflows(project: Project) -> None:
    """`repo add` activates the seeded default workflow: undo that."""
    from mifal.workflows import WorkflowStore

    store = WorkflowStore(project)
    for wid in store.ids():
        store.set_active(wid, None)


def seed_issue(project: Project, number: int = 7, *, ready: bool = True, slug: str = "acme/widgets") -> Path:
    state = FakeGitHubState(issues=[GhIssueDetail(
        number=number, title="Fix the thing", body="It is broken", labels=["mifal:ready"] if ready else [],
        url=f"https://github.com/{slug}/issues/{number}",
    )])
    path = RuntimePaths(project).fake_github_state
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(state.model_dump_json())
    return path
