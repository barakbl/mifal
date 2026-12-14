"""#395: the Run tests check reuses the Coder's clean pytest run on the exact same code (tree hash)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from test_local_tests import PYTEST, check_calls, coder, make, merge_switch, run  # noqa: F401  (autouse fixture)
from test_phase6_runtime import StubBaseline, steps

from mifal.runtime import agent_tests
from mifal.schemas import RepoSettings
from mifal.settings import save_repo_settings
from mifal.vcs.git import GitCli

TREE = "a" * 40
OTHER = "b" * 40
SELECTED = ["server/tests/test_mod.py", "server/tests/test_x.py"]


def passed(n: int = 3, **extra: int) -> dict[str, int]:
    return {"passed": n, "failed": 0, "skipped": 0, "errors": 0, "deselected": 0, **extra}


def session(files: dict[str, dict[str, int]], *, sid: int = 1, start: str = TREE, end: str = TREE,
            **extra: Any) -> dict[str, Any]:
    return {"id": sid, "tree_start": start, "tree_end": end, "unstable": start != end, "partial": False,
            "stopped": False, "files": files, **extra}


# ---- the decision ---------------------------------------------------------------------------------------------


def test_a_clean_pass_on_the_same_tree_is_reused_and_names_its_session():
    got = agent_tests.reusable([session({SELECTED[0]: passed()}, sid=4)], TREE, SELECTED)
    assert got == [agent_tests.Reused(SELECTED[0], 4, TREE)]


def test_a_session_on_another_tree_reuses_nothing():
    assert agent_tests.reusable([session({SELECTED[0]: passed()})], OTHER, SELECTED) == []
    assert agent_tests.reusable([session({SELECTED[0]: passed()}, start=OTHER)], TREE, SELECTED) == []


def test_an_unstable_session_reuses_nothing():
    s = session({SELECTED[0]: passed()}, start=TREE, end=TREE)
    s["unstable"] = True
    assert agent_tests.reusable([s], TREE, SELECTED) == []
    assert agent_tests.reusable([session({SELECTED[0]: passed()}, end=OTHER)], TREE, SELECTED) == []


@pytest.mark.parametrize("counts", [passed(2, failed=1), passed(2, errors=1), passed(2, deselected=1),
                                    {"passed": 0, "failed": 0, "skipped": 3, "errors": 0, "deselected": 0}])
def test_a_failure_a_subset_or_nothing_passed_is_not_reused(counts):
    assert agent_tests.reusable([session({SELECTED[0]: counts})], TREE, SELECTED) == []


def test_a_partial_or_stopped_session_is_not_reused():
    assert agent_tests.reusable([session({SELECTED[0]: passed()}, partial=True)], TREE, SELECTED) == []
    assert agent_tests.reusable([session({SELECTED[0]: passed()}, stopped=True)], TREE, SELECTED) == []


def test_a_failure_in_any_session_on_this_tree_wins_over_a_later_pass():
    sessions = [session({SELECTED[0]: passed(1, failed=1)}, sid=1), session({SELECTED[0]: passed()}, sid=2)]
    assert agent_tests.reusable(sessions, TREE, SELECTED) == []


def test_a_failure_on_an_older_tree_does_not_count_against_a_pass_on_this_one():
    sessions = [session({SELECTED[0]: passed(1, failed=1)}, sid=1, start=OTHER, end=OTHER),
                session({SELECTED[0]: passed()}, sid=2)]
    assert [r.session for r in agent_tests.reusable(sessions, TREE, SELECTED)] == [2]


def test_files_that_were_not_selected_and_quarantined_files_are_ignored():
    s = session({SELECTED[0]: passed(), SELECTED[1]: passed(), "server/tests/other.py": passed()})
    assert [r.file for r in agent_tests.reusable([s], TREE, SELECTED)] == SELECTED
    assert [r.file for r in agent_tests.reusable([s], TREE, SELECTED, ["tests/test_x.py::test_flaky"])] == [SELECTED[0]]


def test_load_sessions_skips_what_is_unreadable(tmp_path):
    d = tmp_path / "agent-tests"
    d.mkdir()
    (d / "2.json").write_text(json.dumps(session({SELECTED[0]: passed()})))
    (d / "1.json").write_text("{not json")
    (d / "3.json").write_text("[]")
    (d / "notes.json").write_text("{}")
    assert [s["id"] for s in agent_tests.load_sessions(d)] == [2]
    assert agent_tests.load_sessions(tmp_path / "missing") == []


def test_plugin_env_appends_to_the_repos_own_options(tmp_path):
    env = agent_tests.plugin_env({"PYTEST_ADDOPTS": "-q", "PYTHONPATH": "/x"}, tmp_path / "t", tmp_path)
    assert env["PYTEST_ADDOPTS"] == "-q -p mifal_agent_tests"
    assert env["PYTHONPATH"].endswith("/x") and "agent_tests_plugin" in env["PYTHONPATH"]
    assert env["MIFAL_AGENT_TESTS_DIR"] == str(tmp_path / "t") and env["MIFAL_AGENT_TESTS_ROOT"] == str(tmp_path)


# ---- the check ------------------------------------------------------------------------------------------------

EXTRA = {"server/src/app/shared.py": "S = 1\n", "server/tests/test_shared.py": "from app import shared\n"}


@pytest.fixture(autouse=True)
def fixed_tree(monkeypatch):
    """The worktree's tree is a constant, so a session can be written before the code it ran on exists."""
    monkeypatch.setattr(GitCli, "tree_hash", lambda self, worktree: TREE)


def put_sessions(monkeypatch, sessions: list[dict[str, Any]]) -> None:
    monkeypatch.setattr(agent_tests, "load_sessions", lambda d: sessions)


EDITS = [coder(("server/src/app/mod.py", "X = 2\n"), ("server/src/app/other.py", "Y = 2\n"))]
BOTH_TESTS = ["server/tests/test_mod.py", "server/tests/test_uses_other.py"]


def test_only_the_files_that_are_not_covered_run_and_the_summary_names_the_reused_ones(tmp_path, monkeypatch):
    async def main() -> None:
        put_sessions(monkeypatch, [session({BOTH_TESTS[0]: passed()}, sid=2)])
        h = make(tmp_path, EDITS)
        rec = await run(h)
        (call, *_) = check_calls(h)
        assert call.env["MIFAL_TEST_CMD"] == f"(cd server && {PYTEST} tests/test_uses_other.py -m \"not perf\")"
        step = steps(rec, "Run tests")[0]
        assert step.summary.endswith(
            f"Ran 1 of 2 selected: 1 already passed in the Coder's run on this code (`{TREE[:7]}`); CI runs the full suite")
        assert [(r.file, r.session, r.tree) for r in step.reused_tests] == [(BOTH_TESTS[0], 2, TREE)]

    asyncio.run(main())


def test_everything_covered_passes_without_starting_a_test(tmp_path, monkeypatch):
    async def main() -> None:
        put_sessions(monkeypatch, [session({t: passed() for t in BOTH_TESTS})])
        h = make(tmp_path, EDITS)
        rec = await run(h)
        assert check_calls(h) == []
        step = steps(rec, "Run tests")[0]
        assert step.status == "skipped" and step.outcome == "pass"
        assert step.summary == (f"Ran 0 of 2 selected: 2 already passed in the Coder's run on this code "
                                f"(`{TREE[:7]}`); CI runs the full suite")
        assert sorted(r.file for r in step.reused_tests) == BOTH_TESTS

    asyncio.run(main())


@pytest.mark.parametrize("sessions", [
    [session({t: passed() for t in BOTH_TESTS}, start=OTHER, end=OTHER)],  # the tree changed afterwards
    [session({t: passed() for t in BOTH_TESTS}, start=TREE, end=OTHER)],  # unstable
    [session({t: passed(2, failed=1) for t in BOTH_TESTS})],  # failures
    [session({t: passed(1, deselected=2) for t in BOTH_TESTS})],  # a -k / node-id subset
], ids=["other-tree", "unstable", "failed", "subset"])
def test_a_session_that_does_not_qualify_changes_nothing(tmp_path, monkeypatch, sessions):
    async def main() -> None:
        put_sessions(monkeypatch, sessions)
        h = make(tmp_path, EDITS)
        rec = await run(h)
        (call, *_) = check_calls(h)
        assert "tests/test_mod.py tests/test_uses_other.py" in call.env["MIFAL_TEST_CMD"]
        step = steps(rec, "Run tests")[0]
        assert step.reused_tests == []
        assert step.summary.endswith("Ran 2 test files near the change; CI runs the full suite")

    asyncio.run(main())


def test_a_repo_without_ci_and_the_setting_off_ignore_the_sessions(tmp_path, monkeypatch):
    async def main() -> None:
        put_sessions(monkeypatch, [session({t: passed() for t in BOTH_TESTS})])
        h = make(tmp_path / "noci", EDITS, ci=False)
        rec = await run(h)
        assert "MIFAL_TEST_CMD" not in check_calls(h)[0].env
        assert steps(rec, "Run tests")[0].reused_tests == []
        off = make(tmp_path / "off", EDITS)
        save_repo_settings(off.project, RepoSettings(local_tests="near_change", reuse_agent_tests=False, tests_in="local"))
        off.rt = off.make_runtime()
        off.rt._baseline = StubBaseline()
        rec = await run(off)
        assert "tests/test_mod.py tests/test_uses_other.py" in check_calls(off)[0].env["MIFAL_TEST_CMD"]
        assert steps(rec, "Run tests")[0].reused_tests == []

    asyncio.run(main())
