"""`mifal repo add|list|remove|rename` and the CLI surface (typer CliRunner, tmp MIFAL_HOME, tmp git repos)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from cli_helpers import add_repo, make_git_repo, runner
from mifal.cli import app
from mifal.home import dispose_home_engines


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch) -> Path:
    h = tmp_path / "home"
    monkeypatch.setenv("MIFAL_HOME", str(h))
    monkeypatch.setenv("MIFAL_FAKE", "1")
    monkeypatch.delenv("MIFAL_FAKE_GITHUB", raising=False)
    yield h
    dispose_home_engines()


def test_repo_list_empty():
    result = runner.invoke(app, ["repo", "list"])
    assert result.exit_code == 0 and "No repos registered" in result.output


def test_repo_add_registers_and_seeds(tmp_path):
    root = make_git_repo(tmp_path / "bblog")
    result = runner.invoke(app, ["repo", "add", str(root), "--no-explore"])
    assert result.exit_code == 0, result.output
    assert "Added repo bblog" in result.output and str(root) in result.output
    assert (root / ".mifal" / "workflows" / "default" / "workflow.yaml").is_file()
    assert (root / ".mifal" / "workflows" / "default" / "versions" / "v1.yaml").is_file()
    assert not (root / ".mifal" / "factories").exists()
    assert not (root / ".mifal" / ".core").exists() and not (root / ".mifal" / "mifal").exists()
    listed = runner.invoke(app, ["repo", "list"])
    assert listed.exit_code == 0
    assert "bblog" in listed.output and "ok" in listed.output and str(root) in listed.output


def test_repo_add_with_id_and_name(tmp_path):
    root = make_git_repo(tmp_path / "some-folder")
    result = runner.invoke(app, ["repo", "add", str(root), "--id", "blog", "--name", "My Blog", "--no-explore"])
    assert result.exit_code == 0, result.output
    out = runner.invoke(app, ["repo", "list"]).output
    assert "blog" in out and "My Blog" in out


def test_repo_add_uses_home_option(tmp_path, monkeypatch):
    monkeypatch.delenv("MIFAL_HOME")
    other = tmp_path / "other-home"
    root = make_git_repo(tmp_path / "r")
    result = runner.invoke(app, ["repo", "add", str(root), "--no-explore", "--home", str(other)])
    assert result.exit_code == 0, result.output
    assert (other / "mifal.db").is_file()
    assert "r" in runner.invoke(app, ["repo", "list", "--home", str(other)]).output


def test_repo_add_rejects_non_git_and_subdir(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    result = runner.invoke(app, ["repo", "add", str(plain), "--no-explore"])
    assert result.exit_code == 1 and "Cannot add" in result.output

    root = make_git_repo(tmp_path / "top")
    sub = root / "pkg"
    sub.mkdir()
    result = runner.invoke(app, ["repo", "add", str(sub), "--no-explore"])
    assert result.exit_code == 1 and str(root) in result.output


def test_repo_add_duplicate_path_names_existing(tmp_path):
    root = make_git_repo(tmp_path / "dup")
    add_repo(root, "first")
    result = runner.invoke(app, ["repo", "add", str(root), "--id", "second", "--no-explore"])
    assert result.exit_code == 1 and "first" in result.output


def test_repo_add_prints_migration_notes(tmp_path):
    root = make_git_repo(tmp_path / "old")
    core = root / ".mifal" / ".core"
    core.mkdir(parents=True)
    (core / "x").write_text("x")
    (root / ".mifal" / "mifal").write_text("#!/bin/sh\n")
    result = runner.invoke(app, ["repo", "add", str(root), "--no-explore"])
    assert result.exit_code == 0, result.output
    assert "  - " in result.output  # notes from AddRepoResult
    assert not core.exists() and not (root / ".mifal" / "mifal").exists()


def test_repo_rename_and_remove(tmp_path):
    root = make_git_repo(tmp_path / "one")
    add_repo(root, "one")
    result = runner.invoke(app, ["repo", "rename", "one", "uno"])
    assert result.exit_code == 0, result.output
    out = runner.invoke(app, ["repo", "list"]).output
    assert out.split("\n")[1].startswith("uno")

    assert runner.invoke(app, ["repo", "rename", "nope", "x"]).exit_code == 1
    result = runner.invoke(app, ["repo", "remove", "uno"])
    assert result.exit_code == 0 and "Removed repo uno" in result.output
    assert (root / ".mifal").is_dir()  # files untouched
    assert "No repos registered" in runner.invoke(app, ["repo", "list"]).output
    assert runner.invoke(app, ["repo", "remove", "uno"]).exit_code == 1


def test_repo_rename_conflict(tmp_path):
    add_repo(make_git_repo(tmp_path / "a"), "a")
    add_repo(make_git_repo(tmp_path / "b"), "b")
    result = runner.invoke(app, ["repo", "rename", "a", "b"])
    assert result.exit_code == 1 and "Cannot rename" in result.output


def test_repo_list_marks_missing_repos(tmp_path):
    root = make_git_repo(tmp_path / "gone")
    add_repo(root, "gone")
    subprocess.run(["rm", "-rf", str(root)], check=True)
    out = runner.invoke(app, ["repo", "list"]).output
    assert "gone" in out and "missing" in out


def test_init_and_project_option_are_gone(tmp_path):
    assert runner.invoke(app, ["init"]).exit_code != 0
    assert runner.invoke(app, ["run", "--project", str(tmp_path)]).exit_code != 0
    assert runner.invoke(app, ["doctor", "--project", str(tmp_path)]).exit_code != 0


def test_help_lists_commands():
    out = runner.invoke(app, ["--help"]).output
    for word in ("ui", "run", "repo", "doctor", "version"):
        assert word in out
    ui = runner.invoke(app, ["ui", "--help"]).output
    assert "--no-open" in ui and "--reload" in ui and "--port" in ui and "--home" in ui


def test_python_m_entry():
    out = subprocess.run([sys.executable, "-m", "mifal.cli", "version"], capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout.strip()


def test_repo_add_with_explore_queues_a_run(tmp_path):
    root = make_git_repo(tmp_path / "ex")
    result = runner.invoke(app, ["repo", "add", str(root)])
    assert result.exit_code == 0, result.output
    assert "Added repo ex" in result.output and "Explore run" in result.output and "queued" in result.output
