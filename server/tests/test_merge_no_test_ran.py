"""#1498: pytest's exit code 5 ("no test was collected") is no failure in the merge stage and no pass either: the step says
"No test ran" and why, and the repo's own test command checks the code instead. Real git, fake GitHub, a scripted shell."""

from __future__ import annotations

import pytest
from api_helpers import ctx_of
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import merge, merge_on, seed  # noqa: F401  (merge_on: autouse fixture)
from test_merge_manager import board_card, fake, merge_manager, state_of  # noqa: F401
from test_merge_stage import (  # noqa: F401  (fixtures and helpers)
    NOT_PERF, PYTEST, Fixer, Resolver, git, land_on_main, set_resolver, stage, stage_env, step_names,
)

from mifal import merge_stage
from mifal.runtime.checks_runner import ShellResult

SKIPPED = "1 skipped in 0.01s"
UI_TEST = 'import pytest\n\npytest.importorskip("no_such_module_for_mifal_1498")\n\n\ndef test_ui():\n    pass\n'


def opt_in_pr(live, number: int, rel: str = "tests/e2e/test_ui.py", text: str = UI_TEST) -> int:
    """A PR whose branch changes only one opt-in test file; main then moves, so the stage rebases it."""
    pr = seed(live, number, "low")
    root = ctx_of(live).project.root
    branch = f"mifal/issue-{number}"
    git(root, "checkout", "-q", "main")
    git(root, "checkout", "-q", "-b", branch)
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_text(text)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "an opt-in test")
    git(root, "push", "-q", "origin", branch)
    git(root, "checkout", "-q", "main")
    land_on_main(live, "another change (#498)")
    return pr


def scripted(monkeypatch, answer) -> list[str]:
    """`answer(command, n)` -> (exit code, output) for the n-th command the stage runs; returns the commands run."""
    ran: list[str] = []

    async def shell(command, *, cwd, env, timeout_s, cap=0):
        ran.append(command)
        code, output = answer(command, len(ran))
        return ShellResult(code, output)

    monkeypatch.setattr(merge_stage, "run_shell", shell)
    return ran


def the_tests_step(live, number: int) -> dict:
    return next(s for s in stage(live, number)["steps"] if s["name"] == "Tests")


def test_a_pr_with_only_an_opt_in_test_merges_after_a_rebase_with_no_coder_round(live, stage_env, monkeypatch):
    _, _, pushes = stage_env
    ran = scripted(monkeypatch, lambda cmd, n: (0, "12 passed"))
    pr = opt_in_pr(live, 701)
    resolver = Resolver(None)
    set_resolver(live, resolver)

    assert merge(live, 701) == {701: "merged"}

    assert state_of(live, pr) == "merged" and resolver.requests == [] and len(pushes) == 1
    # the opt-in file is not picked: the repo's own test command checks the code instead
    assert ran == [f"{PYTEST}{NOT_PERF}"]
    step = the_tests_step(live, 701)
    assert step["status"] == "succeeded"
    assert step["detail"].startswith("No test ran: `tests/e2e/test_ui.py` is an opt-in test")
    assert "ran instead and passed" in step["detail"] and "Tests passed" not in step["detail"]


def test_a_test_file_that_skips_itself_leads_to_the_repo_command_and_a_pass_merges(live, stage_env, monkeypatch):
    ran = scripted(monkeypatch, lambda cmd, n: (5, SKIPPED) if "tests/test_ui.py" in cmd else (0, "30 passed"))
    pr = opt_in_pr(live, 702, "tests/test_ui.py")
    resolver = Resolver(None)
    set_resolver(live, resolver)

    assert merge(live, 702) == {702: "merged"}

    assert state_of(live, pr) == "merged" and resolver.requests == []
    assert ran == [f"{PYTEST} tests/test_ui.py{NOT_PERF}", f"{PYTEST}{NOT_PERF}"]
    step = the_tests_step(live, 702)
    assert step["status"] == "succeeded"
    assert step["detail"].startswith("No test ran: `tests/test_ui.py` skipped itself.")
    assert "Tests passed" not in step["detail"] and "passed: `" in step["detail"]


def test_when_the_repo_command_fails_after_exit_code_five_the_merge_fails(live, stage_env, monkeypatch):
    _, _, pushes = stage_env
    ran = scripted(monkeypatch, lambda cmd, n: (5, SKIPPED) if "tests/test_ui.py" in cmd
                   else (1, "FAILED tests/test_other.py::test_x - assert 0\n1 failed"))
    pr = opt_in_pr(live, 703, "tests/test_ui.py")
    set_resolver(live, Fixer())

    assert merge(live, 703) == {703: "merge_failed"}

    assert state_of(live, pr) == "open" and pushes == []
    rec = stage(live, 703)
    assert rec["category"] == "tests" and "test_other.py::test_x" in rec["detail"]
    assert any(c == f"{PYTEST}{NOT_PERF}" for c in ran)


def test_when_the_repo_command_runs_no_test_either_the_step_is_skipped_and_the_merge_goes_on(live, stage_env, monkeypatch):
    scripted(monkeypatch, lambda cmd, n: (5, SKIPPED))
    pr = opt_in_pr(live, 704, "tests/test_ui.py")
    set_resolver(live, Resolver(None))

    assert merge(live, 704) == {704: "merged"}

    assert state_of(live, pr) == "merged"
    step = the_tests_step(live, 704)
    assert step["status"] == "skipped"
    assert step["detail"].startswith("No test ran: `tests/test_ui.py` skipped itself.")
    assert "ran no test either" in step["detail"] and "board's merge rules" in step["detail"]
    assert "Tests passed" not in step["detail"] and "passed." not in step["detail"]


@pytest.mark.parametrize("code", [1, 2])
def test_a_failing_test_and_a_broken_test_file_still_fail_the_merge(live, stage_env, monkeypatch, code):
    ran = scripted(monkeypatch, lambda cmd, n: (code, "FAILED tests/test_ui.py::test_ui - assert 0\n1 failed"))
    pr = opt_in_pr(live, 710 + code, "tests/test_ui.py", "def test_ui():\n    assert 0\n")
    set_resolver(live, Fixer())

    assert merge(live, 710 + code) == {710 + code: "merge_failed"}

    assert state_of(live, pr) == "open"
    rec = stage(live, 710 + code)
    assert rec["category"] == "tests" and f"exited with {code}" in rec["detail"]
    assert ran[0].startswith(f"{PYTEST} tests/test_ui.py")


def test_a_failure_whose_rerun_runs_no_test_still_fails(live, stage_env, monkeypatch):
    def answer(cmd, n):
        return (5, SKIPPED) if n == 2 else (1, "FAILED tests/test_ui.py::test_ui - assert 0\n1 failed")

    scripted(monkeypatch, answer)
    pr = opt_in_pr(live, 715, "tests/test_ui.py", "def test_ui():\n    assert 0\n")
    set_resolver(live, Fixer())

    assert merge(live, 715) == {715: "merge_failed"}

    assert state_of(live, pr) == "open" and stage(live, 715)["category"] == "tests"


def test_the_fix_brief_starts_with_the_command_and_its_exit_code_even_with_a_long_output(live, stage_env, monkeypatch):
    noise = "\n".join(f"line {i} " + "x" * 90 for i in range(100))  # 10,000 characters and more
    scripted(monkeypatch, lambda cmd, n: (1, f"{noise}\nFAILED tests/test_ui.py::test_ui - assert 0\n1 failed in 0.1s"))
    opt_in_pr(live, 716, "tests/test_ui.py", "def test_ui():\n    assert 0\n")
    fixer = Fixer()
    set_resolver(live, fixer)

    assert merge(live, 716) == {716: "merge_failed"}

    prompt = fixer.requests[0].prompt
    lines = prompt.split("## Failing test output\n\n```\n", 1)[1].splitlines()
    assert lines[0] == f"`{PYTEST} tests/test_ui.py::test_ui` exited with 1 (again on a second run):"  # the rerun's command
    assert lines[1] == "FAILED tests/test_ui.py::test_ui - assert 0"
    assert lines[2] == "End of the output:"
    assert "1 failed in 0.1s" in prompt
    detail = stage(live, 716)["detail"]
    assert "exited with 1" in detail and "tests/test_ui.py::test_ui" in detail
