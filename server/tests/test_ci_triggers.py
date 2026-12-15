"""#954: which workflows run for a PR into a base branch (`mifal/umbrella-N`)."""

from __future__ import annotations

from pathlib import Path

import pytest

from mifal.runtime import ci_triggers as ct

ROOT = Path(__file__).resolve().parents[2]


def wf(tmp_path: Path, name: str, text: str) -> Path:
    d = tmp_path / "workflows"
    d.mkdir(exist_ok=True)
    (d / name).write_text(text)
    return d


@pytest.mark.parametrize("patterns,base,ok", [
    (["main"], "main", True),
    (["main"], "mifal/umbrella-9", False),
    (["main", "mifal/umbrella-*"], "mifal/umbrella-951", True),
    (["mifal/*"], "mifal/umbrella/x", False),  # `*` does not cross `/`
    (["mifal/**"], "mifal/umbrella/x", True),
    (["release/v?"], "release/v1", True),
    (["release/v[12]"], "release/v3", False),
    (["**", "!mifal/**"], "mifal/umbrella-1", False),
    (["**", "!mifal/**"], "main", True),
])
def test_branch_matches(patterns, base, ok):
    assert ct.branch_matches(patterns, base) is ok


def test_branches_filter_misses_the_umbrella_branch(tmp_path):
    d = wf(tmp_path, "ci.yml", "on:\n  pull_request:\n    branches: [main]\n  push:\n    branches: [main]\n")
    triggers = ct.pr_workflows(d)
    assert [t.file for t in triggers] == ["ci.yml"]
    note = ct.uncovered_note(triggers, "mifal/umbrella-951")
    assert note == "`ci.yml` runs on pull requests to `main` only; this PR targets `mifal/umbrella-951`"
    assert ct.uncovered_note(triggers, "main") is None


def test_glob_branches_cover_the_umbrella_branch(tmp_path):
    d = wf(tmp_path, "ci.yml", "on:\n  pull_request:\n    branches: [main, 'mifal/umbrella-*']\n")
    assert ct.uncovered_note(ct.pr_workflows(d), "mifal/umbrella-951") is None
    assert ct.run_as_one_warning(d, 951) is None


def test_branches_ignore(tmp_path):
    d = wf(tmp_path, "ci.yml", "on:\n  pull_request:\n    branches-ignore: ['mifal/**']\n")
    triggers = ct.pr_workflows(d)
    assert ct.uncovered_note(triggers, "mifal/umbrella-1") is not None
    assert ct.uncovered_note(triggers, "main") is None


def test_no_filter_covers_every_base(tmp_path):
    d = wf(tmp_path, "ci.yml", "on: pull_request\n")
    assert ct.uncovered_note(ct.pr_workflows(d), "mifal/umbrella-1") is None
    d = wf(tmp_path, "b.yml", "on: [push, pull_request]\n")
    assert ct.uncovered_note(ct.pr_workflows(d), "anything") is None
    d = wf(tmp_path, "c.yml", "on:\n  pull_request:\n")
    assert [t.file for t in ct.pr_workflows(d)] == ["b.yml", "c.yml", "ci.yml"]


def test_one_covering_workflow_is_enough(tmp_path):
    wf(tmp_path, "a.yml", "on:\n  pull_request:\n    branches: [main]\n")
    d = wf(tmp_path, "b.yml", "on:\n  pull_request:\n    branches: ['mifal/umbrella-*']\n")
    assert ct.uncovered_note(ct.pr_workflows(d), "mifal/umbrella-3") is None


def test_no_pull_request_workflow_or_bad_yaml_gives_no_note(tmp_path):
    d = wf(tmp_path, "push.yml", "on:\n  push:\n    branches: [main]\n")
    wf(tmp_path, "bad.yml", "on: [unclosed\n")
    assert ct.pr_workflows(d) == []
    assert ct.uncovered_note([], "mifal/umbrella-1") is None
    assert ct.pr_workflows(tmp_path / "missing") == []
    assert ct.run_as_one_warning(d, 4) == "CI won't run on PRs into mifal/umbrella-4: no workflow runs on pull requests"


def test_the_warning_names_the_workflow_file(tmp_path):
    d = wf(tmp_path, "ci.yml", "on:\n  pull_request:\n    branches: [main]\n")
    assert ct.run_as_one_warning(d, 951) == (
        "CI won't run on PRs into mifal/umbrella-951: add it to the pull_request branches of ci.yml"
    )


def test_this_repos_ci_runs_for_umbrella_branches():
    assert ct.uncovered_note(ct.pr_workflows(ROOT / ".github" / "workflows"), "mifal/umbrella-951") is None
    assert ct.run_as_one_warning(ROOT / ".github" / "workflows", 951) is None
