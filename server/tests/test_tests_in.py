"""`tests_in` (#838): where a ticket's tests run, ci or local; its default comes from the detected CI workflow."""

from __future__ import annotations

import pytest

from mifal import merge_tests_default
from mifal.db import create_tables, make_engine
from mifal.schemas import RepoSettings
from mifal.settings import load_settings, repo_settings_view, save_repo_settings
from test_merge_tests_default import add_lint_workflow, add_pr_workflow, add_test_workflow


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
    add_test_workflow(project)
    merge_tests_default.refresh(project, engine)
    s = load_settings(project, apply_env=False)
    assert (s.tests_in, s.merge_tests) == ("ci", "ci")


def test_a_lint_only_workflow_keeps_the_tests_local(project, engine):
    add_lint_workflow(project)
    merge_tests_default.refresh(project, engine)
    s = load_settings(project, apply_env=False)
    assert (s.tests_in, s.merge_tests) == ("local", "ci")  # merge_tests still follows the pull_request workflow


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
    add_test_workflow(project)
    view = repo_settings_view(project)
    assert view.overrides.tests_in is None
    assert (view.tests_in_default, view.tests_in_reason) == ("ci", "this repo runs tests in CI")
    assert view.effective.tests_in == "ci"


def test_the_view_says_local_for_a_lint_only_repo(project):
    add_lint_workflow(project)
    view = repo_settings_view(project)
    assert (view.tests_in_default, view.tests_in_reason) == ("local", "no workflow runs the tests")
    assert view.effective.tests_in == "local"


def test_refuse_tests_in_ci_needs_a_test_workflow(project):
    assert merge_tests_default.refuse_tests_in_ci(project)
    add_lint_workflow(project)
    assert merge_tests_default.refuse_tests_in_ci(project)
    add_test_workflow(project)
    assert merge_tests_default.refuse_tests_in_ci(project) is None


# ---- #849: the repo-wide guard tests run before the PR with `tests_in: ci` ------------------------------------------

GUARD = ("from pathlib import Path\n\ndef test_rule():\n    root = Path(__file__).parent\n"
         "    assert not list(root.rglob('*.bad'))\n")


def _guard_harness(tmp_path, tests_in, plan_checks=None, files=None):
    from engine_stubs import sh
    from test_local_tests import BOTH, REPO, make, write

    from mifal.schemas import RepoSettings
    from mifal.settings import save_repo_settings

    h = make(tmp_path, [{"match": {"role": "coder"}, "edits": [{"path": "server/src/app/mod.py", "content": "X = 2\n"}]}],
             setting="", command=BOTH, plan_checks=plan_checks, base_files={
                 "server/tests/test_guard_rule.py": GUARD, "web/src/rule.test.ts":
                 "import { readdirSync } from 'node:fs'\nreaddirSync('.')\n", **(files or {})})
    save_repo_settings(h.project, RepoSettings(tests_in=tests_in))
    return h


async def _go(h):
    await h.rt.start()
    n = h.issue()
    await h.run_to_idle()
    rec = h.record(n)
    await h.rt.stop()
    return rec


def test_ci_runs_only_the_guard_tests_and_says_which(tmp_path):
    import asyncio

    from test_local_tests import check_calls
    from test_phase6_runtime import steps

    async def main():
        h = _guard_harness(tmp_path, "ci")
        rec = await _go(h)
        assert rec.status == "succeeded", rec.error
        (call, *_) = check_calls(h)
        cmd = call.env["MIFAL_TEST_CMD"]
        assert "tests/test_guard_rule.py" in cmd and "src/rule.test.ts" in cmd and "test_mod.py" not in cmd
        step = steps(rec, "Run tests")[0]
        assert step.outcome == "pass" and step.summary.startswith("Ran 2 repo-wide guard test files in "), step.summary
        assert "test_guard_rule.py" in step.summary

    asyncio.run(main())


def test_a_failing_guard_test_fails_the_step_and_goes_to_the_coder(tmp_path):
    import asyncio

    from test_phase6_runtime import steps

    async def main():
        h = _guard_harness(tmp_path, "ci", plan_checks={"run-tests.sh": ["fail", "pass"]})
        rec = await _go(h)
        tests = steps(rec, "Run tests")
        assert tests[0].outcome == "fail", [(x.node_name, x.outcome) for x in rec.steps]
        assert "guard test" in tests[0].summary, tests[0].summary
        coders = [s for s in rec.steps if s.node_name == "Coder"]
        assert len(coders) >= 2 and rec.steps.index(coders[1]) > rec.steps.index(tests[0])  # back to the Coder

    asyncio.run(main())


def test_ci_without_guard_tests_keeps_the_skip(tmp_path):
    import asyncio

    from test_local_tests import check_calls
    from test_phase6_runtime import steps

    async def main():
        h = _guard_harness(tmp_path, "ci")
        for f in ("server/tests/test_guard_rule.py", "web/src/rule.test.ts"):
            (h.root / f).unlink()
        from engine_stubs import sh
        sh("git", "add", "-A", cwd=h.root)
        sh("git", "commit", "-m", "drop", cwd=h.root)
        sh("git", "push", "origin", "main", cwd=h.root)
        rec = await _go(h)
        assert steps(rec, "Run tests")[0].summary == "Tests run in CI"
        assert not check_calls(h)

    asyncio.run(main())


def test_local_tests_do_not_run_the_guard_selection(tmp_path):
    import asyncio

    from test_local_tests import check_calls

    async def main():
        h = _guard_harness(tmp_path, "local")
        await _go(h)
        (call, *_) = check_calls(h)
        assert "test_guard_rule" not in call.env.get("MIFAL_TEST_CMD", "")

    asyncio.run(main())


def test_a_guard_run_that_times_out_keeps_the_limit_event_and_the_step_error(tmp_path):
    import asyncio

    from mifal.schemas import CheckRunResult
    from test_phase6_runtime import steps

    timeout = CheckRunResult(status="fail", summary="timed out", error="timeout after 60s", exit_code=None, duration_ms=1)

    async def main():
        h = _guard_harness(tmp_path, "ci", plan_checks={"run-tests.sh": [timeout, "pass"]})
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        first = steps(h.record(n), "Run tests")[0]
        events = h.events(n)
        await h.rt.stop()
        assert first.outcome == "fail" and first.error is not None
        assert first.error.reason == "limit:check_timeout"
        assert any(e["type"] == "limit.hit" for e in events)

    asyncio.run(main())


def test_a_plain_guard_failure_has_no_limit_event(tmp_path):
    import asyncio

    from test_phase6_runtime import steps

    async def main():
        h = _guard_harness(tmp_path, "ci", plan_checks={"run-tests.sh": ["fail", "pass"]})
        await h.rt.start()
        n = h.issue()
        await h.run_to_idle()
        first = steps(h.record(n), "Run tests")[0]
        events = h.events(n)
        await h.rt.stop()
        assert first.error is None
        assert not any(e["type"] == "limit.hit" for e in events)

    asyncio.run(main())
