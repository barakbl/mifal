from __future__ import annotations

from pathlib import Path

import pytest
from cli_helpers import (
    activate_default_workflow,
    add_repo,
    deactivate_workflows,
    make_git_repo,
    runner,
)

from mifal.cli import app
from mifal.home import dispose_home_engines


@pytest.fixture(autouse=True)
def fake_env(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.delenv("MIFAL_FAKE_GITHUB", raising=False)
    monkeypatch.setenv("MIFAL_HOME", str(tmp_path / "home"))
    # these tests are about the repo checks: the machine's own tools, PATH and server are covered in test_doctor_json.py
    from mifal import doctor

    monkeypatch.setattr(doctor, "run_local", lambda root: doctor.run_machine())
    yield
    dispose_home_engines()


def test_doctor_machine_checks_need_no_repo():
    result = runner.invoke(app, ["doctor"])
    assert result.exit_code in (0, 1), result.output
    assert "ok (fake)" in result.output


def test_doctor_unknown_repo(tmp_path):
    result = runner.invoke(app, ["doctor", "--repo", "nope"])
    assert result.exit_code == 4 and "nope" in result.output


def test_doctor_repo_checks_the_active_workflow(tmp_path):
    project = add_repo(make_git_repo(tmp_path / "ready"), "ready")
    activate_default_workflow(project)
    result = runner.invoke(app, ["doctor", "--repo", "ready"])
    assert result.exit_code == 0, result.output
    assert "'default' is valid" in result.output and "ERROR" not in result.output


def test_doctor_repo_fails_without_active_workflow(tmp_path):
    project = add_repo(make_git_repo(tmp_path / "bare"), "bare")
    deactivate_workflows(project)  # `repo add` activates the seeded default workflow: undo that
    result = runner.invoke(app, ["doctor", "--repo", "bare"])
    assert result.exit_code == 1 and "ERROR" in result.output


def test_run_without_repos_exits_2():
    result = runner.invoke(app, ["run", "--once"])
    assert result.exit_code == 2 and "mifal repo add" in result.output


def test_run_unknown_repo_exits_2(tmp_path):
    add_repo(make_git_repo(tmp_path / "a"), "a")
    result = runner.invoke(app, ["run", "--once", "--repo", "nope"])
    assert result.exit_code == 2 and "unknown repo" in result.output


def test_project_option_is_gone(tmp_path):
    assert runner.invoke(app, ["run", "--once", "--project", str(tmp_path)]).exit_code != 0
