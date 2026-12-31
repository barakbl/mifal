"""CI recovery in the merge stage (fake GitHub with JUnit reports and logs, real git): flakes are recorded, a failure that
is not a test failure reruns the failed jobs once, a failing test is triaged, and the limits and the off switch hold."""

from __future__ import annotations

import json

import subprocess
from pathlib import Path

import pytest
from api_helpers import R, ctx_of
from test_api_integration import live  # noqa: F401  (fixture)
from test_merge_manager import (  # noqa: F401  (fixtures and helpers)
    board_card, eventually, fake, merge_manager, merge_on, merge_started, outcome_of, seed, set_max_wait, set_state,
    sha_of, stage_of, still_clock, wait_for_stages, waits,
)

from mifal import flaky, merge_ci, merge_stage, merge_store
from mifal.runtime.ports import GhCheck

DATA = Path(__file__).parent / "data"
GREEN_RETRY = (DATA / "junit_green_retry.xml").read_text()  # tests/test_a.py::test_race failed once, then passed
DOUBLE_FAIL = (DATA / "junit_double_fail.xml").read_text()  # tests/test_b.py::test_bad failed both attempts
TEST_RACE = "tests/test_a.py::test_race"
BAD = "tests/test_b.py::test_bad"


def url(run: int) -> str:
    return f"https://github.com/acme/widgets/actions/runs/{run}/job/1"


def running(live, number: int, run: int, report: str | None = GREEN_RETRY) -> int:
    """A task whose PR waits for the `test` check of workflow run `run`; its report is the artifact."""
    pr = seed(live, number, "low")
    fake(live).set_checks(sha_of(live, pr), [GhCheck(name="test", state="pending", url=url(run))])
    set_state(live, pr, "unstable")
    if report is not None:
        fake(live).set_run_report(run, merge_ci.TEST_REPORT, report)
    return pr


def start(live, number: int) -> None:
    assert outcome_of(live, number)["outcome"] == "merging"


def green(live, pr: int) -> None:
    fake(live).set_check_state(sha_of(live, pr), "test", "success")
    set_state(live, pr, "clean")


def red(live, pr: int, name: str = "test") -> None:
    fake(live).set_check_state(sha_of(live, pr), name, "failure")


def engine(live):
    return ctx_of(live).engine


def fix_tickets(live) -> list:
    return [i for i in fake(live).list_open_issues() if i.title.startswith("Fix flaky test")]


@pytest.fixture(autouse=True)
def no_grace(monkeypatch):
    monkeypatch.setattr(merge_stage, "RERUN_GRACE_S", 0.0)


def finished(live, number: int, status: str) -> bool:
    return stage_of(live, number).get("status") == status


# ---- recording ---------------------------------------------------------------------------------------------------


def test_a_retry_flake_is_recorded_from_a_green_job(live, waits):
    pr = running(live, 70, 700)
    start(live, 70)
    green(live, pr)
    wait_for_stages(live)

    assert fake(live).get_pr(pr).state == "merged"
    row = flaky.get(engine(live), TEST_RACE)
    assert row is not None and row.count == 1 and row.state == "active"
    occ = flaky.occurrences(row)[0]
    assert occ["pr"] == pr and occ["head"] == sha_of(live, pr) and occ["source"] == "retry"
    assert occ["run_url"] == url(700) and not occ["both_attempts_failed"]
    assert flaky.get(engine(live), "tests/test_a.py::test_one") is None  # a test that never retried is not a flake


def test_a_retried_test_keeps_the_failure_text_of_its_first_attempt(live, waits):
    import json

    pr = running(live, 71, 710)
    text = json.dumps({"nodeid": TEST_RACE, "when": "call", "longrepr": "assert 1 == 2\nthe race lost"}) + "\n"
    fake(live).set_run_report(710, merge_ci.RERUN_TEXT, text + "not json\n")
    start(live, 71)
    green(live, pr)
    wait_for_stages(live)

    occ = flaky.occurrences(flaky.get(engine(live), TEST_RACE))[0]
    assert occ["excerpt"] == "assert 1 == 2\nthe race lost"


def test_a_retried_test_without_the_text_file_is_still_recorded(live, waits):
    pr = running(live, 72, 720)
    start(live, 72)
    green(live, pr)
    wait_for_stages(live)

    assert flaky.occurrences(flaky.get(engine(live), TEST_RACE))[0]["excerpt"] == ""


def test_a_changed_test_that_failed_the_stability_job_gets_a_line_in_the_stage(live, waits):
    import json

    pr = running(live, 73, 730)
    report = {"files": ["tests/test_new.py"], "runs": 10, "chaos_delay": 0.3, "failures": [
        {"nodeid": "tests/test_new.py::test_racy", "run": 3, "mode": "plain", "text": "assert 0"},
        {"nodeid": "tests/test_new.py::test_racy", "run": 1, "mode": "chaos", "text": "assert 0"}]}
    fake(live).set_run_report(730, merge_ci.STABILITY_REPORT, json.dumps(report))
    start(live, 73)
    green(live, pr)
    wait_for_stages(live)

    assert not [c for c in fake(live).pr_comment_bodies(pr) if "mifal:stability:" in c]  # the job comments itself (ci.yml)
    assert stage_of(live, 73)["stability"] == {"tests": ["tests/test_new.py::test_racy"], "runs": 10}
    assert fake(live).get_pr(pr).state == "merged"  # a warning only


def test_two_flakes_in_a_week_open_one_low_priority_fix_ticket_and_a_third_adds_a_comment(live, waits):
    for number, run in ((81, 801), (82, 802), (83, 803)):
        pr = running(live, number, run)
        fake(live).set_run_report(run, merge_ci.RERUN_TEXT, json.dumps(  # a fix ticket needs a failure text
            {"nodeid": TEST_RACE, "when": "call", "longrepr": "assert 1 == 2"}) + "\n")
        start(live, number)
        green(live, pr)
        wait_for_stages(live)
        if number == 81:
            assert fix_tickets(live) == []
    tickets = fix_tickets(live)
    assert len(tickets) == 1
    t = tickets[0]
    assert t.title == f"Fix flaky test `{TEST_RACE}`"
    body = fake(live).get_issue(t.number).body
    assert "docs/flaky-tests.md" in body and "PR #" in body
    row = flaky.get(engine(live), TEST_RACE)
    assert row.count == 3 and row.fix_ticket == t.number
    # claimed for the board's workflow with low priority (it runs now only because no other task waits)
    card = board_card(live, t.number)
    assert card["workflow_id"] == "default" and card["low_priority"] is True
    # the third flake commented on the open ticket instead of opening another
    assert any("flaked again" in c for c in fake(live).comment_bodies(t.number))


def test_a_flake_gets_a_raw_brain_note(live, waits):
    from mifal.runtime import librarian

    pr = running(live, 84, 804)
    start(live, 84)
    green(live, pr)
    wait_for_stages(live)
    vault = librarian.vault_of(ctx_of(live).runtime._exec_env())
    notes = [e for e in vault.list_raw() if TEST_RACE in e.title]
    assert len(notes) == 1 and "flaky" in notes[0].body_md


def test_the_same_test_failing_on_two_commits_is_not_a_flake(live, waits):
    """A failure on one commit and a pass on another is never recorded: it may be a real breakage."""
    first = running(live, 85, 805, DOUBLE_FAIL)
    clean = '<testsuites><testsuite><testcase classname="tests.test_b" name="test_bad"/></testsuite></testsuites>'
    second = running(live, 86, 806, clean)
    start(live, 85)
    red(live, first)
    wait_for_stages(live)
    start(live, 86)
    green(live, second)
    wait_for_stages(live)
    assert flaky.get(engine(live), BAD) is None


# ---- the whole-job rerun (fallback) ------------------------------------------------------------------------------


def test_a_lint_failure_gets_one_rerun_and_then_merges(live, waits):
    pr = running(live, 90, 900, DATA.joinpath("junit_double_fail.xml").read_text().replace("<failure", "<skipped").replace("</failure>", "</skipped>"))
    fake(live).set_checks(sha_of(live, pr), [GhCheck(name="lint", state="pending", url=url(900)),
                                              GhCheck(name="test", state="success", url=url(900))])
    start(live, 90)
    red(live, pr, "lint")
    assert eventually(lambda: fake(live)._state.reruns == [900], seen=lambda: stage_of(live, 90))
    assert eventually(lambda: "Rerunning failed jobs (1 of 1)" in [s["name"] for s in stage_of(live, 90)["steps"]],
                      seen=lambda: stage_of(live, 90))
    assert stage_of(live, 90)["status"] == "running"  # the stage keeps waiting
    fake(live).set_check_state(sha_of(live, pr), "lint", "success")
    set_state(live, pr, "clean")
    wait_for_stages(live)
    assert fake(live).get_pr(pr).state == "merged"
    assert fake(live)._state.reruns == [900]


def test_a_second_infrastructure_failure_on_the_same_head_fails_the_stage(live, waits):
    pr = running(live, 91, 910)
    start(live, 91)
    red(live, pr)
    assert eventually(lambda: fake(live)._state.reruns == [910], seen=lambda: stage_of(live, 91))
    # GitHub still shows the old red (or the rerun failed again): no second rerun
    wait_for_stages(live)
    rec = stage_of(live, 91)
    assert rec["status"] == "failed" and rec["category"] == "checks"
    assert fake(live)._state.reruns == [910]
    assert rec["ci"]["triage"].startswith("failed")


SKIPPED = DOUBLE_FAIL.replace("<failure", "<skipped").replace("</failure>", "</skipped>")


def lint_and_test(live, number: int, run: int, report: str = SKIPPED) -> int:
    """A PR whose `lint` and `test` jobs of workflow run `run` both run."""
    pr = running(live, number, run, report)
    fake(live).set_checks(sha_of(live, pr), [GhCheck(name="lint", state="pending", url=url(run)),
                                              GhCheck(name="test", state="pending", url=url(run))])
    return pr


def step_texts(live, number: int) -> str:
    return " | ".join(f"{s['name']}: {s.get('detail', '')}" for s in stage_of(live, number)["steps"])


def test_a_failed_job_waits_for_the_other_jobs_before_the_rerun(live, waits):
    pr = lint_and_test(live, 100, 1000)
    start(live, 100)
    red(live, pr, "lint")  # `test` still runs: GitHub would answer 403
    assert eventually(lambda: "Waiting for the other CI jobs before a rerun" in step_texts(live, 100),
                      seen=lambda: stage_of(live, 100))
    assert fake(live)._state.reruns == [] and stage_of(live, 100)["status"] == "running"
    fake(live).set_check_state(sha_of(live, pr), "test", "success")  # the run completed
    assert eventually(lambda: fake(live)._state.reruns == [1000], seen=lambda: stage_of(live, 100))
    fake(live).set_check_state(sha_of(live, pr), "lint", "success")
    set_state(live, pr, "clean")
    wait_for_stages(live)
    assert fake(live).get_pr(pr).state == "merged"
    assert fake(live)._state.reruns == [1000]


def test_an_already_running_403_on_the_rerun_is_a_wait(live, waits):
    pr = running(live, 101, 1010)
    fake(live)._state.rerun_error = ("GitHub returned HTTP 403 for POST repos/acme/widgets/actions/runs/1010/"
                                     "rerun-failed-jobs: This workflow is already running")
    start(live, 101)
    red(live, pr)
    assert eventually(lambda: fake(live)._state.reruns == [1010], seen=lambda: stage_of(live, 101))
    assert stage_of(live, 101)["status"] == "running"
    green(live, pr)
    wait_for_stages(live)
    assert fake(live).get_pr(pr).state == "merged"
    assert fake(live)._state.reruns == [1010]


def test_another_403_on_the_rerun_still_fails_the_stage(live, waits):
    pr = running(live, 102, 1020)
    fake(live)._state.rerun_error = "GitHub returned HTTP 403 for POST repos/acme/widgets/actions/runs/1020/rerun-failed-jobs: Resource not accessible"
    start(live, 102)
    red(live, pr)
    wait_for_stages(live)
    rec = stage_of(live, 102)
    assert rec["status"] == "failed" and rec["category"] == "checks"
    assert "rerunning the failed jobs failed" in rec["detail"] and fake(live)._state.reruns == []


def test_a_test_failing_again_after_the_rerun_goes_back_to_the_coder(live, waits, monkeypatch):
    pr = running(live, 103, 1030, SKIPPED)
    start(live, 103)
    red(live, pr)
    assert eventually(lambda: fake(live)._state.reruns == [1030], seen=lambda: stage_of(live, 103))
    fake(live).set_run_report(1030, merge_ci.TEST_REPORT, DOUBLE_FAIL)  # the rerun failed on a test
    wait_for_stages(live)
    rec = stage_of(live, 103)
    assert rec["status"] == "failed" and rec["category"] in ("checks_feedback", "checks_unmapped", "checks")
    assert fake(live)._state.reruns == [1030]


def test_retry_merge_on_red_ci_offers_the_rerun_while_one_is_left(live, waits):
    pr = running(live, 104, 1040, SKIPPED)
    start(live, 104)
    red(live, pr)
    assert eventually(lambda: fake(live)._state.reruns == [1040], seen=lambda: stage_of(live, 104))
    wait_for_stages(live)  # the rerun is used up and the head is still red: the stage failed
    assert stage_of(live, 104)["category"] == "checks"
    out = outcome_of(live, 104)  # Retry merge: nothing left to rerun
    assert out["outcome"] == "checks" and "already rerun" in out["detail"]
    assert fake(live)._state.reruns == [1040]


def test_retry_merge_on_red_ci_starts_a_stage_that_reruns(live, waits):
    pr = running(live, 105, 1050, SKIPPED)
    fake(live).set_check_state(sha_of(live, pr), "test", "failure")  # red before any stage ran
    out = outcome_of(live, 105)
    assert out["outcome"] == "merging", out
    assert eventually(lambda: fake(live)._state.reruns == [1050], seen=lambda: stage_of(live, 105))
    green(live, pr)
    wait_for_stages(live)
    assert fake(live).get_pr(pr).state == "merged"


def test_the_off_switch_stops_the_rerun(live, waits):
    live.put(f"{R}/workflows/default/merge-rules", json={"auto_ci_recovery": False})
    pr = running(live, 92, 920)
    start(live, 92)
    red(live, pr)
    wait_for_stages(live)
    assert fake(live)._state.reruns == []
    assert stage_of(live, 92)["category"] == "checks"


def test_a_failure_without_a_run_url_is_not_rerun(live, waits):
    pr = seed(live, 93, "low")
    fake(live).set_checks(sha_of(live, pr), [GhCheck(name="test", state="pending")])
    set_state(live, pr, "unstable")
    start(live, 93)
    red(live, pr)
    wait_for_stages(live)
    assert fake(live)._state.reruns == [] and stage_of(live, 93)["status"] == "failed"


# ---- triage of a real test failure --------------------------------------------------------------------------------


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def pr_touching_feature(live, number: int, run: int, report: str) -> int:
    """A task whose branch changes `feature.py` and `tests/test_feature.py` (real git); main also has an untouched test."""
    pr = running(live, number, run, report)
    root = ctx_of(live).project.root
    (root / "tests").mkdir(exist_ok=True)
    if not (root / "tests" / "test_b.py").exists():
        (root / "tests" / "test_b.py").write_text("def test_bad():\n    pass\n")
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "an unrelated test")
        git(root, "push", "-q", "origin", "main")
    branch = f"mifal/issue-{number}"
    git(root, "checkout", "-q", "-b", branch)
    (root / "feature.py").write_text("VALUE = 1\n")
    (root / "tests" / "test_feature.py").write_text("import feature\n\n\ndef test_it():\n    assert feature.VALUE\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "branch work")
    git(root, "push", "-q", "origin", branch)
    git(root, "checkout", "-q", "main")
    return pr


MAPPED_FAIL = DOUBLE_FAIL.replace("tests.test_b", "tests.test_feature").replace("test_bad", "test_it")


@pytest.fixture
def feedback_calls(live, monkeypatch):
    calls: list[tuple[int, int, str]] = []

    async def start_run(number, pr, text):
        calls.append((number, pr, text))
        return True

    monkeypatch.setattr(ctx_of(live).runtime, "start_checks_feedback_run", start_run)
    return calls


def test_a_failing_test_the_pr_touches_goes_back_to_the_coder_once_per_head(live, waits, feedback_calls):
    pr = pr_touching_feature(live, 100, 1000, MAPPED_FAIL)
    start(live, 100)
    red(live, pr)
    wait_for_stages(live)

    rec = stage_of(live, 100)
    assert rec["status"] == "failed" and rec["category"] == "checks_feedback"
    assert "sent back to the Coder" in rec["detail"]
    assert [(n, p) for n, p, _ in feedback_calls] == [(100, pr)]
    text = feedback_calls[0][2]
    assert "tests/test_feature.py::test_it" in text and "assert 1 == 2" in text
    assert rec["ci"]["test_ids"] == ["tests/test_feature.py::test_it"] and rec["ci"]["job"] == "test"
    assert rec["ci"]["run_url"] == url(1000) and len(rec["ci"]["excerpt"].encode()) <= 2048
    assert fake(live).comment_bodies(100) == []  # the Coder run tells the story: no "could not merge" comment
    assert fake(live).get_pr(pr).state == "open"

    # CI is rerun on the same head by a person and fails again: no second automatic run, a person decides
    fake(live).set_check_state(sha_of(live, pr), "test", "pending")
    start(live, 100)
    red(live, pr)
    wait_for_stages(live)
    assert len(feedback_calls) == 1
    assert stage_of(live, 100)["category"] == "checks"
    assert "touches" in stage_of(live, 100)["detail"]


def test_a_third_new_head_with_the_same_failing_test_starts_no_feedback_run(live, waits, feedback_calls):
    pr = pr_touching_feature(live, 107, 1070, MAPPED_FAIL)
    for old in ("1" * 40, "2" * 40):  # two earlier heads: each had its one automatic Coder run
        merge_store.save_ci_state(engine(live), 107, {"head": old, "feedback": 1})
    start(live, 107)
    red(live, pr)
    wait_for_stages(live)

    rec = stage_of(live, 107)
    assert feedback_calls == []
    assert rec["status"] == "failed" and rec["category"] == "checks"
    assert rec["ci"]["triage"] == "failed again after the Coder's attempt"


def test_a_failing_test_the_pr_does_not_touch_fails_with_one_comment(live, waits, feedback_calls):
    pr = pr_touching_feature(live, 101, 1010, DOUBLE_FAIL)
    start(live, 101)
    red(live, pr)
    wait_for_stages(live)
    rec = stage_of(live, 101)
    assert rec["category"] == "checks_unmapped"
    assert f"CI failed on tests this PR does not touch: {BAD}" in rec["detail"]
    assert feedback_calls == [] and fake(live)._state.reruns == [1010]  # outside the PR: one rerun, no Coder (#383)
    comments = fake(live).comment_bodies(101)
    assert len(comments) == 1 and BAD in comments[0]
    # not a flake: it was not seen to pass on the same commit
    assert flaky.get(engine(live), BAD) is None
    # a rerun of CI on the same head fails again: still one comment
    fake(live).set_check_state(sha_of(live, pr), "test", "pending")
    start(live, 101)
    red(live, pr)
    wait_for_stages(live)
    assert len(fake(live).comment_bodies(101)) == 1


def test_the_log_is_the_fallback_when_there_is_no_report(live, waits, feedback_calls):
    pr = pr_touching_feature(live, 102, 1020, None)
    fake(live).set_run_log(1020, "..\nFAILED tests/test_feature.py::test_it - assert 0\n1 failed\n")
    start(live, 102)
    red(live, pr)
    wait_for_stages(live)
    rec = stage_of(live, 102)
    assert rec["category"] == "checks_feedback" and rec["ci"]["test_ids"] == ["tests/test_feature.py::test_it"]
    assert "FAILED tests/test_feature.py::test_it" in rec["ci"]["excerpt"]


def test_automatic_feedback_off_leaves_a_mapped_failure_to_a_person(live, waits, feedback_calls):
    live.put(f"{R}/workflows/default/merge-rules", json={"auto_ci_recovery": False})
    pr = pr_touching_feature(live, 103, 1030, MAPPED_FAIL)
    start(live, 103)
    red(live, pr)
    wait_for_stages(live)
    assert feedback_calls == [] and stage_of(live, 103)["category"] == "checks"


def test_merge_tests_ci_sends_red_ci_after_a_rebase_back_to_the_coder_with_the_rebase_note(
        live, waits, feedback_calls, monkeypatch):
    from mifal.schemas import RepoSettings
    from mifal.settings import save_repo_settings

    save_repo_settings(ctx_of(live).project, RepoSettings(merge_tests="ci"))
    pr = pr_touching_feature(live, 104, 1040, DOUBLE_FAIL)  # the failing test is one the PR does not touch
    root = ctx_of(live).project.root
    (root / "landed.txt").write_text("landed\n")  # main moved: the stage rebases
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "another PR merged (#497)")
    git(root, "push", "-q", "origin", "main")
    with fake(live)._mutate() as s:
        s.pr_checks[str(pr)] = "behind"
    git_port = ctx_of(live).runtime.ports.git
    original_push = git_port.push

    def push(worktree, branch, force_with_lease=True):  # GitHub shows the pushed head and a mergeable PR again
        original_push(worktree, branch, force_with_lease)
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=worktree, check=True, capture_output=True, text=True)
        with fake(live)._mutate() as s:
            s.pr_checks.pop(str(pr), None)
        fake(live).set_head_sha(pr, head.stdout.strip())
        fake(live).set_checks(head.stdout.strip(), [GhCheck(name="test", state="failure", url=url(1040))])

    monkeypatch.setattr(git_port, "push", push)
    start(live, 104)
    red(live, pr)
    wait_for_stages(live)

    rec = stage_of(live, 104)
    assert rec["status"] == "failed" and rec["category"] == "checks_feedback"
    assert "after the rebase" in rec["detail"] and rec["ci"]["triage"] == "sent back to the Coder (after the rebase)"
    assert [(n, p) for n, p, _ in feedback_calls] == [(104, pr)]
    text = feedback_calls[0][2]
    assert BAD in text and "rebased" in text and "merged code wins" in text and "#497" in text
    assert next(s for s in rec["steps"] if s["name"] == "Tests")["status"] == "skipped"


def test_tests_in_ci_sends_a_red_head_to_the_coder_at_the_start_of_the_turn_and_the_place_is_kept(
        live, waits, feedback_calls):
    """#838: the tests ran only in CI, so a red CI on the current head (no rebase) goes straight to a Fix round, whatever the test."""
    from mifal.schemas import RepoSettings
    from mifal.settings import save_repo_settings

    save_repo_settings(ctx_of(live).project, RepoSettings(tests_in="ci"))
    pr = pr_touching_feature(live, 105, 1050, DOUBLE_FAIL)  # a failing test the PR does not touch
    start(live, 105)
    red(live, pr)
    wait_for_stages(live)

    rec = stage_of(live, 105)
    assert rec["status"] == "failed" and rec["category"] == "checks_feedback"
    assert [(n, p) for n, p, _ in feedback_calls] == [(105, pr)]
    text = feedback_calls[0][2]
    assert BAD in text and "rebased" not in text  # no rebase paragraph: the branch was up to date
    assert fake(live).comment_bodies(105) == []


# ---- quarantine --------------------------------------------------------------------------------------------------


def test_a_test_that_fails_both_attempts_twice_but_passes_on_a_rerun_is_quarantined(live, waits):
    """Failed twice in the job, then passed when the same commit was rerun (two commits in a week): quarantined."""
    root = ctx_of(live).project.root
    (root / "tests").mkdir(exist_ok=True)
    (root / "tests" / "test_b.py").write_text("def test_bad():\n    pass\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "a racy test")
    git(root, "push", "-q", "origin", "main")
    passing = DOUBLE_FAIL.replace("<failure", "<skipped").replace("</failure>", "</skipped>")
    prs = []
    for number, run in ((110, 1100), (111, 1110)):
        pr = running(live, number, run, DOUBLE_FAIL)
        prs.append(pr)
        start(live, number)
        red(live, pr)
        wait_for_stages(live)
        assert stage_of(live, number)["category"] == "checks_unmapped"
        # a person reruns CI on the same commit and it is green
        fake(live).set_run_report(run, merge_ci.TEST_REPORT, passing)
        green(live, pr)
        merge_started(live, number)
        wait_for_stages(live)
        assert fake(live).get_pr(pr).state == "merged"

    row = flaky.get(engine(live), BAD)
    assert row.state == "quarantined" and row.quarantined_at is not None
    assert [o["source"] for o in flaky.occurrences(row)] == ["rerun", "rerun"]
    assert all(o["both_attempts_failed"] for o in flaky.occurrences(row))
    assert row.fix_ticket is None and not fix_tickets(live)  # a fix ticket needs 3 flakes in 7 days (#383)
    # the marker goes to the repo in a small PR of its own, and the fix ticket is told
    prs_open = [p for p in fake(live).list_prs("mifal/quarantine-", state="open")]
    assert len(prs_open) == 1 and "Quarantine flaky test" in prs_open[0].title
    subprocess.run(["git", "fetch", "-q", "origin"], cwd=root, check=True)
    shown = subprocess.run(["git", "show", f"origin/{prs_open[0].head}:tests/test_b.py"], cwd=root, check=True,
                           capture_output=True, text=True).stdout
    assert "@pytest.mark.quarantine" in shown and "import pytest" in shown


def test_a_stage_gives_up_its_turn_before_it_leaves_the_running_stages(live, waits, monkeypatch):
    """Whoever sees no running stage (`wait_for_stages`) must find the line free: else the next PR is told `train` (#424)."""
    rt = ctx_of(live).runtime
    original = rt.release_turn
    seen: list[bool] = []

    def release_turn(base, number):
        seen.append(number in rt._stages)
        original(base, number)

    monkeypatch.setattr(rt, "release_turn", release_turn)
    pr = running(live, 130, 1300)
    start(live, 130)
    green(live, pr)
    wait_for_stages(live)
    assert seen and all(seen) and rt.line_holders == {}


def test_the_quarantine_job_report_feeds_the_release_streak(live, waits, monkeypatch):
    monkeypatch.setattr(flaky, "RELEASE_PASSES", 3)
    flaky.record_flake(engine(live), BAD, pr=1, head="x", run_url="", source="rerun", both_attempts_failed=True)
    flaky.quarantine(engine(live), BAD)
    flaky.set_fix_ticket(engine(live), BAD, 4)  # task 4 exists in the fake
    for i in range(flaky.RELEASE_PASSES):
        number, run = 120 + i, 1200 + i
        pr = running(live, number, run)
        fake(live).set_run_report(run, merge_ci.QUARANTINE_REPORT,
                                  '<testsuites><testsuite><testcase classname="tests.test_b" name="test_bad"/></testsuite></testsuites>')
        start(live, number)
        green(live, pr)
        wait_for_stages(live)
    assert flaky.get(engine(live), BAD).quarantine_passes == flaky.RELEASE_PASSES
    ready = [c for c in fake(live).comment_bodies(4) if "ready to leave quarantine" in c]
    assert len(ready) == 1


# ---- CI workflow -------------------------------------------------------------------------------------------------


def ci_workflow() -> dict:
    import yaml

    return yaml.safe_load((Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ci.yml").read_text())


def test_ci_shards_server_tests_and_runs_quarantined_ones_in_shard_one():
    wf = ci_workflow()
    assert "quarantine" not in wf["jobs"]
    server = wf["jobs"]["server"]
    assert server["strategy"]["matrix"]["shard"] == [1, 2, 3, 4, 5, 6]
    steps = {s.get("name"): s for s in server["steps"]}
    run = steps["Server tests"]["run"]
    assert "--reruns 1" in run and "--reruns-delay 0" in run and "--rerun-except Timeout" in run and "-n auto" in run
    assert '-m "not quarantine and not perf"' in run and "--shard ${{ matrix.shard }}/6" in run and "--junitxml" in run
    assert "actions/upload-artifact" in steps["Upload the JUnit report"]["uses"]
    quarantine = steps["Quarantined server tests"]
    assert quarantine["continue-on-error"] is True and "-m quarantine" in quarantine["run"]
    assert quarantine["if"] == "matrix.shard == 1"
    assert steps["Upload the quarantine report"]["with"]["name"] == merge_ci.QUARANTINE_REPORT
    perf = steps["Perf tests (not blocking)"]  # speed is measured here, never asserted in the required run
    assert perf["continue-on-error"] is True and "-m perf" in perf["run"] and perf["if"] == "matrix.shard == 1"
    assert steps["Upload the perf report"]["with"]["name"] == "perf-junit"
    check = steps["Every test is in exactly one shard"]["run"]
    assert '-m "not quarantine and not perf"' in check and "check_shards.py 6 " in check  # the same number of shards
    assert "--reruns" not in " ".join(s.get("run", "") for s in wf["jobs"]["web"]["steps"])  # web tests: no retries


def test_the_lab_box_job_runs_the_docker_tests_on_github_and_fails_without_docker():
    """#1390: the box tests need Docker. The job is fixed to ubuntu-latest, requires Docker and leaves no container."""
    wf = ci_workflow()
    box = wf["jobs"]["lab-box"]
    assert box["runs-on"] == "ubuntu-latest" and box["needs"] == "changes" and box["if"] == "needs.changes.outputs.box == 'true'"
    steps = {s.get("name"): s for s in box["steps"]}
    assert "docker pull" in steps["Pull the box image"]["run"]
    run = steps["Box tests"]["run"]
    assert "MIFAL_REQUIRE_DOCKER=1" in run and "tests/test_lab_box_docker.py" in run
    assert steps["Upload the JUnit report"]["with"]["name"] == "server-junit-shard-box"  # the test job merges `server-junit-shard-*`
    assert "mifal.lab" in steps["Containers left behind"]["run"]
    assert wf["jobs"]["changes"]["outputs"]["box"] == "${{ steps.filter.outputs.box }}"


def test_the_aggregate_test_job_keeps_its_name_and_needs_every_job():
    wf = ci_workflow()
    test = wf["jobs"]["test"]
    assert test["name"] == "test" and wf["jobs"]["lint"]["name"] == "lint"
    assert set(test["needs"]) == {"changes", "server", "web", "lab-box", "wall-linux", "phone-audit"} and test["if"] == "always()"
    upload = next(s for s in test["steps"] if s.get("with", {}).get("name") == merge_ci.TEST_REPORT)
    assert "actions/upload-artifact" in upload["uses"]


def test_the_phone_audit_is_required_a_failure_fails_test_and_a_skip_does_not():
    """#1376: no `continue-on-error` on the audit jobs, `test` needs the aggregate, and the gate fails only on failure or cancelled."""
    wf = ci_workflow()
    run, audit, test = wf["jobs"]["phone-audit-run"], wf["jobs"]["phone-audit"], wf["jobs"]["test"]
    assert "continue-on-error" not in run and "continue-on-error" not in audit
    assert "phone-audit" in test["needs"] and audit["needs"] == ["changes", "phone-audit-run"]
    # without web changes the audit does not run: `test` treats a skipped job as a pass
    # ... and #1508: a change that needs no audit skips the parts, while `phone-audit` still runs and is green
    assert run["if"] == "needs.changes.outputs.web == 'true' && needs.changes.outputs.audit != 'none'" and "needs.changes.outputs.web == 'true'" in audit["if"]
    assert "audit" not in audit["if"]
    gate = next(s for s in test["steps"] if s.get("name") == "Gate")["run"]
    assert '*" failure "*|*" cancelled "*) echo "a job failed or was cancelled"; exit 1' in gate
    assert gate.count("exit 1") == 1 and "skipped" in gate and "exit 1" not in gate.split("skipped")[1].split("esac")[0]
    # a part job that did not succeed (failed, cancelled, timed out) fails the audit, whatever its reports say
    verdict = next(s for s in audit["steps"] if s.get("name") == "Fail when a part job did not succeed")
    assert verdict["if"] == "always() && needs.changes.outputs.audit != 'none'" and "needs.phone-audit-run.result" in verdict["env"]["RUN_RESULT"] and "exit 1" in verdict["run"]


def test_the_webkit_audit_runs_in_three_parallel_parts_with_their_own_ports_and_a_limit_that_leaves_room():
    """#1481: Chromium and three WebKit parts, one iPhone size per part (`PHONE_AUDIT_SIZES`), one report per part, one required `phone-audit` check."""
    wf = ci_workflow()
    run, audit = wf["jobs"]["phone-audit-run"], wf["jobs"]["phone-audit"]
    parts = run["strategy"]["matrix"]["include"]
    assert [p["name"] for p in parts] == ["chromium", "webkit 1", "webkit 2", "webkit 3"]
    assert run["name"] == "phone-audit-run (${{ matrix.name }})" and run["strategy"]["fail-fast"] is False
    webkit = [p for p in parts if p["engine"] == "webkit"]
    assert [p["sizes"] for p in webkit] == ["iphone-closed", "iphone-open", "iphone-open-portrait"]
    assert [("rules" in p["projects"]) for p in webkit] == [True, False, False]  # the rules' tests run once
    assert all(p["limit"] <= 20 for p in webkit) and run["timeout-minutes"] == "${{ matrix.limit }}"
    ports = [int(p["port"]) for p in parts]
    assert len(set(ports)) == 4 and 8790 not in ports
    assert all(abs(a - b) >= 2 for a in ports for b in ports if a != b)  # the toggles server takes the next port
    assert len({p["artifact"] for p in parts}) == 4
    step = next(s for s in run["steps"] if s.get("name") == "Run the phone audit")
    assert "--shard" not in step["run"] and step["env"]["PHONE_AUDIT_SIZES"] == "${{ matrix.sizes }}" and step["env"]["PHONE_AUDIT_PORT"] == "${{ matrix.port }}"
    assert "${{ matrix.artifact }}" in step["env"]["PHONE_AUDIT_ROOT"]
    # the one job `phone-audit` reads every part's report, merges them and uploads the merged one
    env = audit["env"]["REPORTS"]
    for p in parts:
        assert f"phone-audit-{p['artifact']}/report.json" in env
    assert any(s.get("with", {}).get("name") == "phone-audit-report" for s in audit["steps"])
    check = next(s for s in audit["steps"] if s.get("name") == "Fail when a part failed or left no report")
    assert "--check $REPORTS" in check["run"]


def test_the_phone_audit_checks_the_pages_the_change_touches_and_says_so():
    """#1508: the `changes` job chooses, the parts get PHONE_AUDIT_ROUTES, the work steps of `phone-audit` wait for a choice of pages."""
    wf = ci_workflow()
    changes, run, audit = wf["jobs"]["changes"], wf["jobs"]["phone-audit-run"], wf["jobs"]["phone-audit"]
    for name in ("audit", "audit_routes", "audit_summary"):
        assert changes["outputs"][name] == "${{ steps.audit." + "outputs." + name + " }}"
    choose = next(s for s in changes["steps"] if s.get("id") == "audit")
    assert "mifal.phone_audit_choice" in choose["run"] and "--no-renames" in choose["run"] and choose["env"]["EVENT"] == "${{ github.event_name }}"
    step = next(s for s in run["steps"] if s.get("name") == "Run the phone audit")
    assert step["env"]["PHONE_AUDIT_ROUTES"] == "${{ needs.changes.outputs.audit_routes }}"
    summary = next(s for s in audit["steps"] if s.get("name") == "Say which pages were checked")
    assert "GITHUB_STEP_SUMMARY" in summary["run"] and "${{" not in summary["run"] and "if" not in summary
    gated = [s for s in audit["steps"] if s is not summary and s.get("uses") != "actions/checkout@v4"]
    assert gated and all("needs.changes.outputs.audit != 'none'" in s["if"] for s in gated)
    comment = next(s for s in audit["steps"] if s.get("name") == "Comment on the PR")
    assert comment["env"]["PHONE_AUDIT_SCOPE"] == "${{ needs.changes.outputs.audit_summary }}"


def test_a_red_night_phone_audit_opens_an_issue_and_never_blocks_the_test_gate():
    wf = ci_workflow()
    night = wf["jobs"]["phone-audit-night-issue"]
    assert "phone-audit-night-issue" not in wf["jobs"]["test"]["needs"]
    assert "schedule" in night["if"] and "workflow_dispatch" in night["if"] and "pull_request" not in night["if"]
    assert night["needs"] == ["changes", "phone-audit"] and night["permissions"] == {"contents": "read", "issues": "write"}
    run = next(s for s in night["steps"] if s.get("name") == "Open, update or close the issue")
    assert "scripts/phone_audit_night.py" in run["run"] and "--dry-run" in run["run"] and run["env"]["RESULT"] == "${{ needs.phone-audit.result }}"


SHARD_1 = (DATA / "junit_shard_1.xml").read_text()  # test_race failed once, then passed (a flake)
SHARD_2 = (DATA / "junit_shard_2.xml").read_text()  # test_bad failed


def merged_report(shard_2: str = SHARD_2) -> str:
    from xml.etree import ElementTree as ET

    root = ET.Element("testsuites")
    for xml in (SHARD_1, shard_2):
        root.extend(ET.fromstring(xml).iter("testsuite"))
    return ET.tostring(root, encoding="unicode")


def sharded_checks(state: str, red_check: str | None = None) -> list[GhCheck]:
    names = [*(f"server ({i})" for i in range(1, 5)), "web (1)", "web (2)", "changes", "lint", "test"]
    return [GhCheck(name=n, state="failure" if n == red_check else state, url=url(950)) for n in names]


def test_a_merged_multi_shard_report_records_the_flake_of_one_shard(live, waits):
    pr = running(live, 95, 950, merged_report(SHARD_2.replace("<failure", "<skipped").replace("</failure>", "</skipped>")))
    fake(live).set_checks(sha_of(live, pr), sharded_checks("pending"))
    start(live, 95)
    fake(live).set_checks(sha_of(live, pr), sharded_checks("success"))
    set_state(live, pr, "clean")
    wait_for_stages(live)
    assert fake(live).get_pr(pr).state == "merged"
    row = flaky.get(engine(live), TEST_RACE)
    assert row is not None and row.count == 1  # the retried case of shard 1 is in the merged report
    assert flaky.get(engine(live), BAD.replace("test_b", "test_b")) is None  # a skipped case is not a flake


def test_a_red_shard_without_a_failing_test_reruns_the_failed_jobs(live, waits):
    pr = running(live, 97, 970, merged_report(SHARD_2.replace("<failure", "<skipped").replace("</failure>", "</skipped>")))
    fake(live).set_checks(sha_of(live, pr), sharded_checks("pending"))
    start(live, 97)
    fake(live).set_checks(sha_of(live, pr), sharded_checks("success", red_check="server (3)"))
    assert eventually(lambda: fake(live)._state.reruns == [950], seen=lambda: stage_of(live, 97))


def test_skipped_path_filtered_checks_count_as_success(live, waits):
    pr = running(live, 96, 960, GREEN_RETRY)
    fake(live).set_checks(sha_of(live, pr), [GhCheck(name="web (1)", state="success"), GhCheck(name="web (2)", state="success"),
                                              GhCheck(name="server (1)", state="success"), GhCheck(name="test", state="success"),
                                              GhCheck(name="lint", state="success")])
    set_state(live, pr, "clean")
    start(live, 96)
    wait_for_stages(live)
    assert fake(live).get_pr(pr).state == "merged"


# ---- known flaky tests cost no Coder run (#383) --------------------------------------------------------------------


def _known_flaky(live, test_id: str) -> None:
    flaky.record_flake(engine(live), test_id, pr=None, head="a" * 40, run_url="", source="check")


def test_a_known_flaky_failing_test_gets_one_rerun_and_no_coder_run(live, waits, feedback_calls):
    pr = pr_touching_feature(live, 120, 1200, MAPPED_FAIL)
    _known_flaky(live, "tests/test_feature.py::test_it")
    start(live, 120)
    red(live, pr)
    assert eventually(lambda: fake(live)._state.reruns == [1200], seen=lambda: stage_of(live, 120))
    assert feedback_calls == []
    # the rerun passes: the test failed and then passed on the same head, a `rerun` flake
    passing = MAPPED_FAIL.replace("<failure", "<skipped").replace("</failure>", "</skipped>")
    fake(live).set_run_report(1200, merge_ci.TEST_REPORT, passing)
    green(live, pr)
    wait_for_stages(live)
    assert fake(live).get_pr(pr).state == "merged"
    row = flaky.get(engine(live), "tests/test_feature.py::test_it")
    assert "rerun" in [o["source"] for o in flaky.occurrences(row)]
    assert feedback_calls == []


def test_a_known_flaky_test_that_fails_again_after_the_rerun_does_not_reach_the_coder(live, waits, feedback_calls):
    pr = pr_touching_feature(live, 121, 1210, MAPPED_FAIL)
    _known_flaky(live, "tests/test_feature.py::test_it")
    start(live, 121)
    red(live, pr)
    wait_for_stages(live)
    assert fake(live)._state.reruns == [1210] and feedback_calls == []
    assert stage_of(live, 121)["category"] == "checks_unmapped"


def test_tests_in_ci_reruns_a_failure_of_only_known_flaky_tests_once_before_anything_else(live, waits, feedback_calls):
    """#838: in `ci` mode every failure counts as the PR's, but a known flaky test still gets the one rerun."""
    from mifal.schemas import RepoSettings
    from mifal.settings import save_repo_settings

    save_repo_settings(ctx_of(live).project, RepoSettings(tests_in="ci"))
    pr = pr_touching_feature(live, 123, 1230, MAPPED_FAIL)
    _known_flaky(live, "tests/test_feature.py::test_it")
    start(live, 123)
    red(live, pr)
    wait_for_stages(live)
    assert fake(live)._state.reruns == [1230] and feedback_calls == []


def test_a_mapped_failing_test_that_is_not_known_flaky_still_goes_to_the_coder(live, waits, feedback_calls):
    pr = pr_touching_feature(live, 122, 1220, MAPPED_FAIL)
    start(live, 122)
    red(live, pr)
    wait_for_stages(live)
    assert len(feedback_calls) == 1 and fake(live)._state.reruns == []
    assert stage_of(live, 122)["category"] == "checks_feedback"


def test_tests_in_ci_picks_up_a_red_head_before_the_turn_and_sends_it_to_the_coder_keeping_the_place(
        live, waits, feedback_calls):
    """#838: CI is red before the merge manager first looks at the PR: it joins the line anyway, the stage sends the
    failing tests to the Coder, and the PR keeps its place."""
    from mifal.schemas import RepoSettings
    from mifal.settings import save_repo_settings

    save_repo_settings(ctx_of(live).project, RepoSettings(tests_in="ci"))
    pr = pr_touching_feature(live, 106, 1060, DOUBLE_FAIL)
    red(live, pr)  # red before anyone looks at the PR
    first = live.post(f"{R}/workflows/default/merge", json={})  # the minute loop's pass, no card named
    assert first.status_code == 200, first.text
    assert [o["outcome"] for o in first.json()["outcomes"] if o["number"] == 106] == ["merging"]
    wait_for_stages(live)
    rec = stage_of(live, 106)
    assert rec["status"] == "failed" and rec["category"] == "checks_feedback"
    assert [(n, p) for n, p, _ in feedback_calls] == [(106, pr)]
    assert BAD in feedback_calls[0][2]
    assert merge_manager.keeps_place(engine(live), 106)
    # the same head is not picked again once it went to the Coder
    again = live.post(f"{R}/workflows/default/merge", json={})
    assert again.status_code == 200, again.text
    assert [o["outcome"] for o in again.json()["outcomes"] if o["number"] == 106] == ["checks"]
    wait_for_stages(live)
    assert len(feedback_calls) == 1


def test_merge_tests_ci_reruns_a_rebased_failure_of_only_known_flaky_tests_once(live, waits, feedback_calls):
    """#838: after a rebase every failure is the PR's, but when all failing tests are known flaky the jobs rerun once."""
    from mifal.schemas import RepoSettings
    from mifal.settings import save_repo_settings

    save_repo_settings(ctx_of(live).project, RepoSettings(tests_in="ci", merge_tests="ci"))
    pr = pr_touching_feature(live, 124, 1240, MAPPED_FAIL)
    _known_flaky(live, "tests/test_feature.py::test_it")
    start(live, 124)
    red(live, pr)
    assert eventually(lambda: fake(live)._state.reruns == [1240], seen=lambda: stage_of(live, 124))
    passing = MAPPED_FAIL.replace("<failure", "<skipped").replace("</failure>", "</skipped>")
    fake(live).set_run_report(1240, merge_ci.TEST_REPORT, passing)
    green(live, pr)
    wait_for_stages(live)
    assert fake(live).get_pr(pr).state == "merged" and feedback_calls == []


# ---- every failing test job reaches the Coder in one round (#849) -------------------------------------------------

WEB_LOG = "FAIL  src/lib/no-info-title.test.ts > a title says nothing\n1 failed\n"


def _wait_all_jobs(live, number: int, run: int):
    """A PR whose server and web jobs run on one head; the report is the server's JUnit."""
    from mifal.schemas import RepoSettings
    from mifal.settings import save_repo_settings

    save_repo_settings(ctx_of(live).project, RepoSettings(tests_in="ci"))
    pr = pr_touching_feature(live, number, run, MAPPED_FAIL)
    fake(live).set_run_log(run, WEB_LOG)
    return pr


def _jobs(live, pr: int, run: int, **states: str) -> None:
    fake(live).set_checks(sha_of(live, pr), [GhCheck(name=n.replace("_", " "), state=s, url=url(run))  # type: ignore[arg-type]
                                              for n, s in states.items()])


def test_a_failing_job_waits_for_the_other_test_jobs_then_one_round_lists_every_failure(live, waits, feedback_calls):
    pr = _wait_all_jobs(live, 110, 1100)
    _jobs(live, pr, 1100, **{"server_(1)": "pending", "server_(2)": "pending", "web_(1)": "pending", "lint": "success",
                             "test": "pending"})
    start(live, 110)
    _jobs(live, pr, 1100, **{"server_(1)": "pending", "server_(2)": "pending", "web_(1)": "failure", "lint": "success",
                             "test": "pending"})
    assert eventually(lambda: "CI failed in web (1); waiting for server (1..2) before sending to the Coder"
                      in step_texts(live, 110), seen=lambda: stage_of(live, 110))
    assert feedback_calls == [] and stage_of(live, 110)["status"] == "running"
    # the server jobs finish, one of them red: now one round with the failures of both jobs
    _jobs(live, pr, 1100, **{"server_(1)": "failure", "server_(2)": "success", "web_(1)": "failure", "lint": "success",
                             "test": "failure"})
    wait_for_stages(live)
    rec = stage_of(live, 110)
    assert rec["category"] == "checks_feedback"
    assert len(feedback_calls) == 1
    text = feedback_calls[0][2]
    assert "tests/test_feature.py::test_it" in text and "src/lib/no-info-title.test.ts > a title says nothing" in text


def test_the_aggregate_test_job_and_lint_do_not_hold_the_coder_back(live, waits, feedback_calls):
    pr = _wait_all_jobs(live, 111, 1110)
    _jobs(live, pr, 1110, **{"server_(1)": "pending", "lint": "pending", "test": "pending", "phone-audit": "pending"})
    start(live, 111)
    _jobs(live, pr, 1110, **{"server_(1)": "failure", "lint": "pending", "test": "pending", "phone-audit": "pending"})
    wait_for_stages(live)
    assert stage_of(live, 111)["category"] == "checks_feedback" and len(feedback_calls) == 1


def test_a_stage_waiting_for_the_other_jobs_still_respects_the_ceiling(live, still_clock, feedback_calls):
    pr = _wait_all_jobs(live, 112, 1120)
    set_max_wait(live, 5)
    _jobs(live, pr, 1120, **{"server_(1)": "failure", "server_(2)": "pending", "test": "pending"})
    start(live, 112)
    still_clock.go()
    wait_for_stages(live)
    rec = stage_of(live, 112)
    assert feedback_calls == [] and rec["category"] == "timeout" and rec["detail"].startswith("Stepped aside: ")


def test_read_report_adds_the_failing_web_tests_to_the_junit_ones(live, waits):
    import asyncio

    pr = _wait_all_jobs(live, 113, 1130)
    _jobs(live, pr, 1130, **{"server_(1)": "failure", "web_(1)": "failure"})
    read = asyncio.run(merge_ci.read_report(fake(live), sha_of(live, pr)))
    assert set(read.failed_now) == {"tests/test_feature.py::test_it", "src/lib/no-info-title.test.ts > a title says nothing"}
    assert read.scan.source == "junit" and "no-info-title" in "".join(read.excerpts)


def test_the_web_filter_of_ci_covers_the_server_files_of_the_audit():
    """#1508: a pull request that changes only the audit's server files must still reach the audit step."""
    import re

    from mifal import phone_audit_choice

    text = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ci.yml").read_text()
    m = re.search(r"grep -qE '([^']+)' \|\| web=false", text)
    assert m, "the web filter of the changes job is gone"
    rx = re.compile(m.group(1))
    for prefix in phone_audit_choice.AUDIT_PREFIXES:
        if prefix.startswith("server/"):
            assert rx.match(prefix + "x.py"), prefix
