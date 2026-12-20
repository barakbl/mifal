"""`mifal merge defaults` and the auto-merge line of `mifal repo add` (#1187)."""

from __future__ import annotations

import json

import pytest
from cli_helpers import make_git_repo, runner

from mifal.cli import app
from mifal.home import load_global_settings, open_home


@pytest.fixture
def home():
    return open_home()


def run(*args: str):
    return runner.invoke(app, ["merge", "defaults", *args])


def test_no_flags_prints_what_applies_and_writes_nothing(home):
    result = run()
    assert result.exit_code == 0, result.output
    assert "Auto-merge: off" in result.stdout
    assert load_global_settings(home).merge_default_auto is None


def test_it_sets_and_prints_the_defaults(home):
    result = run("--on", "--auto", "low,medium", "--author", "yoav")
    assert result.exit_code == 0, result.output
    assert "Auto-merge: on, your tickets (yoav), low and medium risk" in result.stdout
    saved = load_global_settings(home)
    assert saved.merge_manager and saved.merge_default_auto == ["low", "medium"] and saved.merge_default_authors == ["yoav"]
    assert "yoav" in run().stdout
    run("--off")
    assert not load_global_settings(home).merge_manager


def test_dry_run_writes_nothing(home):
    result = run("--on", "--auto", "all", "--author", "yoav", "--dry-run")
    assert result.exit_code == 0, result.output
    assert "dry run: would turn the merge manager on" in result.stdout
    saved = load_global_settings(home)
    assert not saved.merge_manager and saved.merge_default_auto is None and saved.merge_default_authors == []


def test_json_matches_its_schema(home):
    doc = json.loads(run("--on", "--auto", "low,medium", "--author", "yoav", "--json").stdout)
    assert doc["schema"] == 1 and doc["ok"] is True and doc["changed"] is True
    assert doc["merge_manager"] is True and doc["auto"] == ["low", "medium"] and doc["authors"] == ["yoav"]
    assert doc["summary"].startswith("Auto-merge: on")
    again = json.loads(run("--json").stdout)
    assert again["changed"] is False and again["would"] == []
    dry = json.loads(run("--off", "--dry-run", "--json").stdout)
    assert dry["dry_run"] is True and dry["would"] == ["turn the merge manager off"]


def test_a_bad_auto_value_or_login_is_a_usage_error(home):
    result = run("--auto", "everything")
    assert result.exit_code == 2
    assert "error:" in result.stderr and "next:" in result.stderr
    result = run("--author", "not a login!")
    assert result.exit_code == 2 and "next:" in result.stderr
    assert load_global_settings(home).merge_default_auto is None


def test_repo_add_prints_the_auto_merge_line(home, tmp_path):
    root = make_git_repo(tmp_path / "proj")
    run("--on", "--auto", "low,medium", "--author", "yoav")
    result = runner.invoke(app, ["repo", "add", str(root), "--id", "proj", "--no-explore"])
    assert result.exit_code == 0, result.output
    assert "Auto-merge: on, your tickets (yoav), low and medium risk. Change: mifal merge defaults" in result.stdout


def test_repo_add_json_has_the_line(home, tmp_path):
    root = make_git_repo(tmp_path / "proj")
    doc = json.loads(runner.invoke(app, ["repo", "add", str(root), "--id", "proj", "--no-explore", "--json"]).stdout)
    assert doc["merge_defaults"].startswith("Auto-merge: off")
