from __future__ import annotations

import subprocess

import pytest
from typer.testing import CliRunner

from api_helpers import save_default_factory
from mifal.cli import app
from mifal.config import Project
from mifal.db import create_tables, make_engine
from mifal.settings import ACTIVE_FACTORY, set_setting

runner = CliRunner()


@pytest.fixture(autouse=True)
def fake_env(monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")


def test_doctor_requires_a_project(tmp_path):
    result = runner.invoke(app, ["doctor", "--project", str(tmp_path)])
    assert result.exit_code == 2 and "mifal init" in result.output


def test_doctor_fails_when_a_check_errors(project: Project):
    result = runner.invoke(app, ["doctor", "--project", str(project.root)])
    assert result.exit_code == 1
    assert "ERROR" in result.output and "not a git repository" in result.output and "fix: git init" in result.output
    assert "ok (fake)" in result.output


def test_doctor_passes_for_a_ready_project(project: Project):
    subprocess.run(["git", "init", "-q"], cwd=project.root, check=True)
    engine = make_engine(project.db_path)
    create_tables(engine)
    save_default_factory(project, engine)
    set_setting(engine, ACTIVE_FACTORY, "default")
    engine.dispose()
    result = runner.invoke(app, ["doctor", "--project", str(project.root)])
    assert result.exit_code == 0, result.output
    assert "'default' is valid" in result.output and "ERROR" not in result.output


def test_run_requires_a_project(tmp_path):
    result = runner.invoke(app, ["run", "--once", "--project", str(tmp_path)])
    assert result.exit_code == 2 and "mifal init" in result.output
