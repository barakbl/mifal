"""The default of `merge_tests` for a repo that sets none (docs/merge-stage.md step 2)."""

from __future__ import annotations

import pytest

from mifal import initialize, merge_tests_default, profile, settings as settings_mod
from mifal.db import create_tables, make_engine
from mifal.schemas import RepoSettings
from mifal.settings import load_settings, repo_settings_view, save_repo_settings, set_setting


def add_pr_workflow(project) -> None:
    wf = project.root / ".github" / "workflows"
    wf.mkdir(parents=True, exist_ok=True)
    (wf / "ci.yml").write_text("on:\n  pull_request:\njobs: {}\n")


def add_test_workflow(project) -> None:
    """A pull_request workflow that runs the repo's tests (what `tests_in: ci` needs)."""
    wf = project.root / ".github" / "workflows"
    wf.mkdir(parents=True, exist_ok=True)
    (wf / "ci.yml").write_text(
        "on:\n  pull_request:\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: uv run pytest -q\n")


def add_lint_workflow(project) -> None:
    wf = project.root / ".github" / "workflows"
    wf.mkdir(parents=True, exist_ok=True)
    (wf / "lint.yml").write_text(
        "on:\n  pull_request:\njobs:\n  lint:\n    runs-on: ubuntu-latest\n    steps:\n      - run: ruff check .\n")


@pytest.fixture
def engine(project):
    eng = make_engine(project.db_path)
    create_tables(eng)
    yield eng
    eng.dispose()


def test_a_repo_without_ci_defaults_to_local(project, engine):
    d = merge_tests_default.compute(project, engine)
    assert (d.value, d.reason) == ("local", "this repo has no CI")
    assert load_settings(project, apply_env=False).merge_tests == "local"


def test_a_repo_with_pull_request_workflows_defaults_to_ci(project, engine):
    add_pr_workflow(project)
    d = merge_tests_default.refresh(project, engine)
    assert (d.value, d.reason) == ("ci", "this repo has CI")
    assert load_settings(project, apply_env=False).merge_tests == "ci"


def test_a_workflow_that_does_not_run_on_pull_requests_is_not_ci(project, engine):
    wf = project.root / ".github" / "workflows"
    wf.mkdir(parents=True)
    (wf / "nightly.yml").write_text("on:\n  schedule: []\n")
    assert merge_tests_default.compute(project, engine).value == "local"


def test_saved_required_checks_default_to_ci_but_the_unsaved_default_does_not(project, engine):
    assert merge_tests_default.compute(project, engine).value == "local"  # the default rules list "test"
    set_setting(engine, "merge_rules:default", {"required_checks": []})
    assert merge_tests_default.compute(project, engine).value == "local"
    set_setting(engine, "merge_rules:default", {"required_checks": ["build"]})
    d = merge_tests_default.compute(project, engine)
    assert (d.value, d.reason) == ("ci", "the merge rules require checks")


@pytest.mark.parametrize("explicit", ["local", "ci"])
def test_an_explicit_value_always_wins(project, engine, explicit):
    add_pr_workflow(project) if explicit == "local" else None
    save_repo_settings(project, RepoSettings(merge_tests=explicit))
    assert load_settings(project, apply_env=False).merge_tests == explicit


def test_the_engine_path_reads_the_cache_and_never_rescans(project, engine, monkeypatch):
    add_pr_workflow(project)
    merge_tests_default.refresh(project, engine)

    def boom(_root):
        raise AssertionError("the merge path must not scan the workflows")

    monkeypatch.setattr(merge_tests_default, "has_pr_ci", boom)
    assert load_settings(project).merge_tests == "ci"


def test_the_view_carries_the_default_and_its_reason(project):
    add_pr_workflow(project)
    view = repo_settings_view(project)
    assert view.overrides.merge_tests is None
    assert (view.merge_tests_default, view.merge_tests_reason) == ("ci", "this repo has CI")
    assert view.effective.merge_tests == "ci"


def test_setup_shows_the_chosen_value(project):
    add_pr_workflow(project)
    notes = initialize.seed_repo(project)
    assert "Tests after a rebase: In GitHub CI only (default: this repo has CI)" in notes


def test_an_existing_explicit_local_stays_after_a_refresh(project, engine):
    save_repo_settings(project, RepoSettings(merge_tests="local"))
    add_pr_workflow(project)
    view = repo_settings_view(project)
    assert view.overrides.merge_tests == "local" and view.effective.merge_tests == "local"
    assert view.merge_tests_default == "ci"


def test_doctor_warns_when_the_repo_has_ci_but_local_is_set(project, engine):
    from mifal import doctor

    add_pr_workflow(project)
    assert doctor._check_merge_tests(project, engine) == []  # nothing set
    save_repo_settings(project, RepoSettings(merge_tests="local"))
    [check] = doctor._check_merge_tests(project, engine)
    assert check.status == "warn" and "merge tests run locally and in CI" in check.detail and check.fix is None


def test_doctor_is_quiet_for_local_without_ci_and_for_ci(project, engine):
    from mifal import doctor

    save_repo_settings(project, RepoSettings(merge_tests="local"))
    assert doctor._check_merge_tests(project, engine) == []
    add_pr_workflow(project)
    save_repo_settings(project, RepoSettings(merge_tests="ci"))
    assert doctor._check_merge_tests(project, engine) == []


def test_cached_opens_the_db_once_per_ttl(tmp_path, monkeypatch):
    from sqlalchemy import create_engine

    from mifal import db as db_mod
    from mifal.config import load_project

    root = tmp_path / "repo"
    root.mkdir()
    project = load_project(root)
    project.db_path.parent.mkdir(parents=True, exist_ok=True)
    project.db_path.write_text("")
    opened = []
    monkeypatch.setattr(db_mod, "make_engine", lambda path: opened.append(path) or create_engine("sqlite://"))  # no tables: not stored
    now = [10.0]
    monkeypatch.setattr(merge_tests_default, "_clock", lambda: now[0])
    first = merge_tests_default.cached(project)
    assert merge_tests_default.cached(project) == first and len(opened) == 1
    now[0] += merge_tests_default._MEMO_TTL_S + 1
    merge_tests_default.cached(project)
    assert len(opened) == 2
