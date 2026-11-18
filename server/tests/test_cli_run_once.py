"""`mifal run --once` end to end: real git repo + bare origin, MIFAL_FAKE=1 (fake GitHub, fake agents)."""

from __future__ import annotations

import json
import os
import socket
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest
from typer.testing import CliRunner

from api_helpers import save_default_factory
from mifal.cli import app
from mifal.config import Project, load_project
from mifal.db import create_tables, make_engine
from mifal.initialize import init_project
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.ports import FakeGitHubState, GhIssueDetail
from mifal.runtime.runindex import RunIndex
from mifal.settings import ACTIVE_FACTORY, set_setting

runner = CliRunner()


def sh(*args: str, cwd: Path) -> None:
    subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True)


@pytest.fixture
def repo_project(tmp_path: Path, monkeypatch) -> Project:
    root = tmp_path / "repo"
    root.mkdir()
    sh("git", "init", "-b", "main", cwd=root)
    sh("git", "config", "user.email", "t@example.com", cwd=root)
    sh("git", "config", "user.name", "Test", cwd=root)
    (root / "README.md").write_text("# demo\n")
    (root / ".gitignore").write_text(".mifal/\n")
    sh("git", "add", "-A", cwd=root)
    sh("git", "commit", "-m", "init", cwd=root)
    bare = tmp_path / "origin.git"
    sh("git", "clone", "--bare", str(root), str(bare), cwd=tmp_path)
    sh("git", "remote", "add", "origin", str(bare), cwd=root)
    sh("git", "fetch", "origin", cwd=root)
    init_project(root)
    project = load_project(root)
    engine = make_engine(project.db_path)
    create_tables(engine)
    save_default_factory(project, engine)
    set_setting(engine, ACTIVE_FACTORY, "default")
    engine.dispose()
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.setenv("MIFAL_RUNTIME", "0")
    return project


def seed_issue(project: Project, number: int = 7) -> Path:
    state = FakeGitHubState(issues=[GhIssueDetail(number=number, title="Fix the thing", body="It is broken", labels=["mifal:ready"],
                                                  url=f"https://github.com/acme/widgets/issues/{number}")])
    path = RuntimePaths(project).fake_github_state
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(state.model_dump_json())
    return path


def test_run_once_processes_ready_issue_to_a_pr(repo_project: Project):
    state_path = seed_issue(repo_project)
    result = runner.invoke(app, ["run", "--once", "--project", str(repo_project.root)])
    assert result.exit_code == 0, result.output
    assert "mifal engine started" in result.output and "run 7/1 started" in result.output
    assert "run 7/1 succeeded" in result.output and "step 02-planner succeeded" in result.output
    assert "idle; done" in result.output
    state = FakeGitHubState.model_validate_json(state_path.read_text())
    assert [pr.head for pr in state.prs] == ["mifal/issue-7"]
    engine = make_engine(repo_project.db_path)
    record = RunIndex(repo_project, engine).load("7", 1)
    engine.dispose()
    assert record.status == "succeeded" and record.pr is not None
    assert not RuntimePaths(repo_project).lock.exists()  # lock released


def test_run_once_with_nothing_to_do_exits_cleanly(repo_project: Project):
    seed_issue(repo_project)
    state_path = RuntimePaths(repo_project).fake_github_state
    state = FakeGitHubState.model_validate_json(state_path.read_text())
    state.issues[0].labels = []
    state_path.write_text(state.model_dump_json())
    result = runner.invoke(app, ["run", "--once", "--project", str(repo_project.root)])
    assert result.exit_code == 0 and "idle; done" in result.output and "started" not in result.output.split("engine started")[1]


def test_run_exits_nonzero_when_another_engine_holds_the_lock(repo_project: Project):
    lock = RuntimePaths(repo_project).lock
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(json.dumps({
        "pid": os.getppid(), "host": socket.gethostname(), "mode": "ui",
        "started_at": datetime.now(timezone.utc).isoformat(),
    }))
    result = runner.invoke(app, ["run", "--once", "--project", str(repo_project.root)])
    assert result.exit_code == 1
    assert "already running" in result.output
    assert lock.exists()  # not ours: left alone


def test_run_warns_without_an_active_factory(repo_project: Project):
    engine = make_engine(repo_project.db_path)
    set_setting(engine, ACTIVE_FACTORY, None)
    engine.dispose()
    result = runner.invoke(app, ["run", "--once", "--project", str(repo_project.root)])
    assert result.exit_code == 0 and "no active factory" in result.output
