"""`tests_in` (#838): where a ticket's tests run, ci or local; its default comes from the detected CI workflow."""

from __future__ import annotations

import pytest

from mifal import merge_tests_default
from mifal.db import create_tables, make_engine
from mifal.schemas import RepoSettings
from mifal.settings import load_settings, repo_settings_view, save_repo_settings
from test_merge_tests_default import add_pr_workflow


@pytest.fixture
def engine(project):
    eng = make_engine(project.db_path)
    create_tables(eng)
    yield eng
    eng.dispose()


def test_a_repo_without_ci_tests_locally(project, engine):
    s = load_settings(project, apply_env=False)
    assert (s.tests_in, s.merge_tests) == ("local", "local")


def test_a_repo_with_a_pull_request_workflow_tests_in_ci(project, engine):
    add_pr_workflow(project)
    merge_tests_default.refresh(project, engine)
    s = load_settings(project, apply_env=False)
    assert (s.tests_in, s.merge_tests) == ("ci", "ci")


@pytest.mark.parametrize("explicit", ["local", "ci"])
def test_an_explicit_value_wins(project, engine, explicit):
    if explicit == "local":
        add_pr_workflow(project)
        merge_tests_default.refresh(project, engine)
    save_repo_settings(project, RepoSettings(tests_in=explicit))
    assert load_settings(project, apply_env=False).tests_in == explicit


def test_ci_forces_the_merge_tests_to_ci_unless_the_repo_sets_them(project, engine):
    save_repo_settings(project, RepoSettings(tests_in="ci"))
    assert load_settings(project, apply_env=False).merge_tests == "ci"
    save_repo_settings(project, RepoSettings(tests_in="ci", merge_tests="local"))
    assert load_settings(project, apply_env=False).merge_tests == "local"


def test_the_view_carries_the_default_and_its_reason(project):
    add_pr_workflow(project)
    view = repo_settings_view(project)
    assert view.overrides.tests_in is None
    assert (view.tests_in_default, view.tests_in_reason) == ("ci", "this repo has CI")
    assert view.effective.tests_in == "ci"
