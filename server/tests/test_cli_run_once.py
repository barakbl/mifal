"""`mifal run --once` end to end over two repos: real git repos + bare origins, MIFAL_FAKE=1 (fake GitHub per
repo under <repo>/.mifal/runtime, fake agents)."""

from __future__ import annotations

import json
import os
import socket
from datetime import datetime, timezone
from pathlib import Path

import pytest
from cli_helpers import (
    activate_default_workflow,
    add_repo,
    deactivate_workflows,
    make_git_repo,
    runner,
    seed_issue,
)

from mifal.cli import app
from mifal.config import Project
from mifal.db import make_engine
from mifal.home import Home, dispose_home_engines, save_global_settings
from mifal.runtime.paths import RuntimePaths
from mifal.runtime.ports import FakeGitHubState
from mifal.runtime.runindex import RunIndex
from mifal.schemas import GlobalSettings
from mifal.settings import RUNTIME_PAUSED, set_setting


@pytest.fixture
def repos(tmp_path: Path, monkeypatch) -> tuple[Project, Project]:
    monkeypatch.setenv("MIFAL_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.delenv("MIFAL_FAKE_GITHUB", raising=False)
    monkeypatch.setenv("MIFAL_RUNTIME", "0")
    one = add_repo(make_git_repo(tmp_path / "alpha", origin=True), "alpha")
    two = add_repo(make_git_repo(tmp_path / "beta", origin=True), "beta")
    for p in (one, two):
        activate_default_workflow(p)
    save_global_settings(Home(tmp_path / "home"), GlobalSettings(node_name="cli-node", auto_take_authors=["octocat"]))
    yield one, two
    dispose_home_engines()


def run_record(project: Project, ticket: str):
    engine = make_engine(project.db_path)
    try:
        return RunIndex(project, engine).load(ticket, 1)
    finally:
        engine.dispose()


def test_run_once_processes_both_repos(repos):
    alpha, beta = repos
    a_state = seed_issue(alpha, 7, slug="acme/alpha")
    b_state = seed_issue(beta, 8, slug="acme/beta")
    result = runner.invoke(app, ["run", "--once"])
    assert result.exit_code == 0, result.output
    assert "alpha run 7/1 [default·v1] started" in result.output and "beta run 8/1 [default·v1] started" in result.output
    assert "alpha run 7/1 succeeded" in result.output and "beta run 8/1 succeeded" in result.output
    assert "step 02-planner succeeded" in result.output and "idle; done" in result.output
    assert [pr.head for pr in FakeGitHubState.model_validate_json(a_state.read_text()).prs] == ["mifal/issue-7"]
    assert [pr.head for pr in FakeGitHubState.model_validate_json(b_state.read_text()).prs] == ["mifal/issue-8"]
    assert run_record(alpha, "7").status == "succeeded" and run_record(beta, "8").pr is not None
    assert not RuntimePaths(alpha).lock.exists() and not RuntimePaths(beta).lock.exists()


def test_run_once_repo_filter_only_runs_that_repo(repos):
    alpha, beta = repos
    seed_issue(alpha, 7, slug="acme/alpha")
    b_state = seed_issue(beta, 8, slug="acme/beta")
    result = runner.invoke(app, ["run", "--once", "--repo", "alpha"])
    assert result.exit_code == 0, result.output
    assert "alpha run 7/1 succeeded" in result.output and "beta" not in result.output
    assert FakeGitHubState.model_validate_json(b_state.read_text()).prs == []


def test_run_once_with_nothing_to_do_exits_cleanly(repos):
    alpha, beta = repos
    seed_issue(alpha, 7, ready=False)
    seed_issue(beta, 8, ready=False)
    result = runner.invoke(app, ["run", "--once"])
    assert result.exit_code == 0 and "idle; done" in result.output and "started" not in result.output.replace("engine started", "")


def test_run_exits_nonzero_when_every_selected_repo_is_locked(repos):
    alpha, _ = repos
    lock = RuntimePaths(alpha).lock
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_text(json.dumps({
        "pid": os.getppid(), "host": socket.gethostname(), "mode": "ui",
        "started_at": datetime.now(timezone.utc).isoformat(),
    }))
    result = runner.invoke(app, ["run", "--once", "--repo", "alpha"])
    assert result.exit_code == 1 and "already running" in result.output
    assert lock.exists()  # not ours: left alone


def test_run_warns_without_an_active_workflow(repos):
    alpha, _ = repos
    deactivate_workflows(alpha)
    result = runner.invoke(app, ["run", "--once", "--repo", "alpha"])
    assert result.exit_code == 0 and "no active workflow" in result.output


def test_run_once_skips_a_paused_repo_instead_of_waiting_for_it(repos):

    alpha, beta = repos
    engine = make_engine(beta.db_path)
    set_setting(engine, RUNTIME_PAUSED, True)
    engine.dispose()
    seed_issue(alpha, 7, slug="acme/alpha")
    seed_issue(beta, 8, slug="acme/beta")
    result = runner.invoke(app, ["run", "--once", "--timeout", "60"])
    assert result.exit_code == 0, result.output
    assert "beta: paused; skipped" in result.output and "alpha run 7/1 succeeded" in result.output
    only_paused = runner.invoke(app, ["run", "--once", "--repo", "beta", "--timeout", "60"])
    assert only_paused.exit_code == 0 and "every selected repo is paused" in only_paused.output
