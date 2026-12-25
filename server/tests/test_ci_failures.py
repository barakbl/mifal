"""#1481: browser failures read from a job log, the command that runs one here, and what stays open for the Coder."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from mifal import merge_ci
from mifal.runtime import ci_failures, junit
from mifal.runtime.ports import GhCheck
from mifal.schemas import CiOpenFailure, RunRecord, StepRecord

LINE = (
    'Error: /r/:repo/w/:workflow | iphone-open | dark | open-failed: [Run sheet of a card with a run] nothing matching '
    '[data-testid="run-sheet"] opened: locator.waitFor: Timeout 5000ms exceeded.'
)
ID = "/r/:repo/w/:workflow | iphone-open | dark | open-failed"


def test_the_line_of_the_real_case_is_a_failed_test_with_page_size_theme_rule_and_message():
    log = f"2026-12-25T10:46:36.7910832Z   {LINE}\n2026-12-25T10:46:36.7910832Z   1 failed\n"
    found = junit.parse_browser(log)
    assert list(found) == [ID]
    assert found[ID].startswith("[Run sheet of a card with a run] nothing matching")
    assert found[ID].endswith("Timeout 5000ms exceeded.")
    assert junit.is_browser_id(ID)


def test_a_line_printed_twice_keeps_the_longer_message_and_an_engine_prefix_is_allowed():
    short = "/a | 390 | light | tab-bar: hidden"
    longer = "webkit: /a | 390 | light | tab-bar: hidden behind the keyboard by 12 px"
    found = junit.parse_browser(f"{short}\n{longer}\n")
    assert found == {"/a | 390 | light | tab-bar": "hidden behind the keyboard by 12 px"}


def test_stale_and_rules_lines_and_generic_playwright_failures_are_read():
    log = (
        "  STALE /x | 360 | dark | overflow no longer fails: remove it\n"
        "  RULES TEST FAILED phone-audit-selftest.spec.ts: the rule sees a clipped label\n"
        "  1) [chromium] › e2e/board.spec.ts:12:5 › the board opens ──────\n"
        "  2) [phone-audit-webkit] › e2e/phone-audit.spec.ts:90:7 › every page ──────\n"
    )
    found = junit.parse_browser(log)
    assert "[chromium] e2e/board.spec.ts:12 › the board opens" in found
    assert any(i.startswith("STALE /x") for i in found)
    assert any(i.startswith("RULES TEST FAILED") for i in found)
    assert "[phone-audit-webkit] e2e/phone-audit.spec.ts:90 › every page" in found  # no phone line says more: keep it
    with_lines = junit.parse_browser(log + f"  {LINE}\n")
    assert ID in with_lines and not any("phone-audit.spec.ts" in i for i in with_lines)  # the cases are the better ids


def test_a_test_that_passed_on_a_retry_is_not_a_failure():
    # Playwright's order: the numbered detail blocks (failed, then flaky), then the summary that lists the flaky ones
    log = (
        "  1) [chromium] › e2e/a.spec.ts:3:1 › fails for real ──\n\n  2) [chromium] › e2e/b.spec.ts:4:1 › flaked ──\n\n"
        "  1 failed\n    [chromium] › e2e/a.spec.ts:3:1 › fails for real ────\n  1 flaky\n    [chromium] › e2e/b.spec.ts:4:1 › flaked ────\n  5 passed (1m)\n"
    )
    assert list(junit.parse_browser(log)) == ["[chromium] e2e/a.spec.ts:3 › fails for real"]
    # a second job's log after a first job whose summary says "flaky": its failures still count
    second = "  1) [chromium] › e2e/c.spec.ts:9:1 › other ──\n  1 failed\n"
    assert "[chromium] e2e/c.spec.ts:9 › other" in junit.parse_browser(log + second)


def test_a_crashed_page_view_and_a_stale_case_get_a_command_for_their_page():
    crashed = ci_failures.command_for("RULES TEST FAILED page view crashed outside the rules: /r/:repo/w/:workflow")
    assert "PHONE_AUDIT_ROUTES='/r/:repo/w/:workflow'" in crashed and "--project=phone-audit-webkit" in crashed
    assert "rules" not in crashed.split("npx")[1]
    assert ci_failures.command_for("RULES TEST FAILED page view crashed outside the rules: /a';ls;'") == ""
    assert ci_failures.command_for("RULES TEST FAILED phone-audit-rules.spec.ts: fold") == "cd web && npx playwright test --project=phone-audit-webkit-rules"
    assert ci_failures.command_for("STALE " + ID) == ci_failures.command_for(ID) != ""


def test_a_failed_job_that_names_nothing_is_listed_next_to_a_job_that_names_a_test():
    from mifal import merge_ci
    from mifal.github.gh import JOB_MARK

    assert JOB_MARK == junit.JOB_MARK
    log = f"{JOB_MARK} phone-audit-run (webkit 1)\n{LINE}\n{JOB_MARK} phone-audit-run (webkit 2)\nsetup died\nno space left\n{JOB_MARK} phone-audit\nx\n"
    bad = junit.unreadable_jobs(log)
    assert list(bad) == ["phone-audit-run (webkit 2)"] and "no space left" in bad["phone-audit-run (webkit 2)"]
    read = merge_ci.ReportRead(merge_ci.CiScan(job="phone-audit-run (webkit 1), phone-audit-run (webkit 2), phone-audit"),
                               failed_now={ID: 1}, unreadable_jobs=bad)
    found = ci_failures.entries("h" * 8, read)
    assert [f.test for f in found] == [ID, "failed job: phone-audit-run (webkit 2)"]
    assert "no space left" in ci_failures.unreadable_text(read)


def test_two_runner_failures_with_only_the_exit_code_line_are_not_the_same_failure():
    from mifal import merge_ci

    def read(err: str):
        return merge_ci.ReportRead(merge_ci.CiScan(job="lint"), error=err)

    a = ci_failures.signature(read("runner lost\n##[error]Process completed with exit code 1."))
    b = ci_failures.signature(read("disk full\n##[error]Process completed with exit code 2."))
    assert a and b and not ci_failures.same_failure(a, b)
    assert ci_failures.same_failure(a, ci_failures.signature(read("runner lost\n##[error]Process completed with exit code 9.")))
    assert ci_failures.same_failure(["x"], ["x", "y"]) and not ci_failures.same_failure([], ["x"])


def test_the_command_runs_just_that_page_size_theme_and_engine():
    assert ci_failures.command_for(ID) == (
        "cd web && PHONE_AUDIT_ROUTES='/r/:repo/w/:workflow' PHONE_AUDIT_SIZES=iphone-open PHONE_AUDIT_THEMES=dark "
        "npx playwright test --project=phone-audit-webkit"
    )
    assert "--project=phone-audit" in ci_failures.command_for("/a | 390 | light | overflow")
    assert "webkit" not in ci_failures.command_for("/a | 390 | light | overflow")
    assert ci_failures.command_for("[chromium] e2e/b.spec.ts:4 › t") == "cd web && npx playwright test e2e/b.spec.ts:4 --project=chromium"


def test_a_hostile_id_gives_no_command():
    for bad in (
        "/a';rm -rf ~;' | 390 | light | overflow", "/a | 39 0$(id) | light | overflow", "/a | 390 | purple | overflow",
        "[chromium] ../../x.spec.ts:4 › t", "[chro mium] e2e/b.spec.ts:4 › t", "[chromium] e2e/b.spec.ts;ls:4 › t",
    ):
        assert ci_failures.command_for(bad) == "", bad


def read_of(**kw) -> merge_ci.ReportRead:
    r = merge_ci.ReportRead(merge_ci.CiScan(job=kw.pop("job", "")))
    for k, v in kw.items():
        setattr(r, k, v)
    return r


def test_a_signature_names_the_tests_else_the_jobs_and_the_error_lines_without_digits_and_an_empty_log_has_none():
    assert ci_failures.signature(read_of(failed_now={"b": 1, "a": 1})) == ["a", "b"]
    one = read_of(job="test, phone-audit", error="2026-12-25T10:00:01Z ##[error]The job exceeded 61 minutes: exit code 137\n")
    two = read_of(job="phone-audit, test", error="2026-12-25T11:30:59Z ##[error]The job exceeded 74 minutes: exit code 137\n")
    assert ci_failures.signature(one) == ci_failures.signature(two)
    assert ci_failures.signature(one)[0] == "job: phone-audit"
    assert ci_failures.signature(read_of(job="test", error="  \n")) == []


def test_nothing_readable_gives_one_entry_with_the_last_lines_of_the_log():
    log = "\n".join(f"line {i}" for i in range(20)) + "\n##[error]Process completed with exit code 1.\n"
    (entry,) = ci_failures.entries("abcdef1234", read_of(job="phone-audit", error=log))
    assert entry.test == "failed jobs: phone-audit" and "no failing test could be read" in entry.message
    assert "Process completed with exit code 1" in entry.message and "line 0\n" not in entry.message


def test_the_brief_section_lists_test_message_command_and_the_head_and_says_when_it_is_an_older_one():
    r = RunRecord.model_construct(ci_open=[], steps=[])
    assert ci_failures.render(r) == ""
    r.ci_open = [CiOpenFailure(head="aaaaaaa1", test=ID, message="open-failed: x", command=ci_failures.command_for(ID), checks=["phone-audit-run (webkit 2)"])]
    text = ci_failures.render(r)
    assert text.startswith("## CI failures") and f"`{ID}`" in text and "open-failed: x" in text
    assert "failed on `aaaaaaa`" in text and "phone-audit-run (webkit 2)" in text and "PHONE_AUDIT_SIZES=iphone-open" in text
    assert "older version" not in text
    r.steps = [StepRecord(id="09-ci", index=9, node_id="ci", node_type="check", node_name="GitHub CI", check_kind="ci", ci_heads=["bbbbbbb2"])]
    assert "on an older version, not yet seen passing on the new one" in ci_failures.render(r)
    ci_failures.clear(r)
    assert ci_failures.render(r) == ""


def test_a_complete_verdict_replaces_the_open_failures_and_a_partial_one_adds_new_ones():
    r = RunRecord.model_construct(ci_open=[])
    a = CiOpenFailure(head="h1", test="a")
    b = CiOpenFailure(head="h1", test="b")
    ci_failures.record(r, [a], replace=False)
    ci_failures.record(r, [a, b], replace=False)
    assert [f.test for f in r.ci_open] == ["a", "b"]
    ci_failures.record(r, [b], replace=True)
    assert [f.test for f in r.ci_open] == ["b"]


class _Gh:
    def __init__(self, checks: list[GhCheck], log: str) -> None:
        self.checks, self.log, self.listed = checks, log, 0

    def list_checks(self, head: str) -> list[GhCheck]:
        self.listed += 1
        return self.checks

    def run_report(self, run_id: int, name: str):
        return None

    def failed_job_log(self, run_id: int) -> str:
        return self.log


def _ex(gh: _Gh, early: bool = True):
    step = StepRecord(id="09-ci", index=9, node_id="ci", node_type="check", node_name="GitHub CI", check_kind="ci",
                      status="skipped", ci_early=early, ci_heads=["headabc1"])
    rec = RunRecord.model_construct(ci_open=[], ci_signatures={}, steps=[step], ci_refreshed=[], ticket="1", seq=1)
    saved: list[int] = []
    return SimpleNamespace(record=rec, env=SimpleNamespace(ports=SimpleNamespace(github=gh)), _save=lambda *a: saved.append(1)), saved


def test_a_failure_that_comes_in_after_an_early_end_is_added_and_read_once_for_good_before_the_push():
    url = "https://github.com/acme/widgets/actions/runs/77/job/1"
    gh = _Gh([GhCheck(name="phone-audit-run (webkit 2)", state="failure", url=url)], f"2026-12-25T10:00:00Z {LINE}\n")
    ex, _ = _ex(gh)
    asyncio.run(ci_failures.refresh(ex))  # when the Coder starts: not final, CI may still be running
    assert [f.test for f in ex.record.ci_open] == [ID] and ex.record.ci_refreshed == []
    assert ex.record.ci_signatures == {"headabc1": [ID]}  # the next version failing the same way is "the same failure"
    asyncio.run(ci_failures.refresh(ex, final=True))  # right before the push
    assert [f.test for f in ex.record.ci_open] == [ID] and ex.record.ci_refreshed == ["headabc1"]
    listed = gh.listed
    asyncio.run(ci_failures.refresh(ex, final=True))
    assert gh.listed == listed  # read once


def test_a_step_that_waited_is_never_refreshed_and_a_broken_github_never_raises():
    gh = _Gh([], "")
    ex, _ = _ex(gh, early=False)
    asyncio.run(ci_failures.refresh(ex))
    assert gh.listed == 0
    ex, _ = _ex(gh)
    gh.list_checks = lambda head: (_ for _ in ()).throw(RuntimeError("boom"))  # type: ignore[method-assign]
    asyncio.run(ci_failures.refresh(ex, final=True))
    assert ex.record.ci_open == []


def test_the_cleanup_after_the_failed_step_does_not_make_two_failures_look_alike():
    cleanup = "##[group]Post job cleanup.\nPost job cleanup.\nCleaning up orphan processes\n"

    def read(err: str):
        return merge_ci.ReportRead(merge_ci.CiScan(job="lint"), error=err)

    a = read("##[mifal-job] lint\nruntime lost\n##[error]Process completed with exit code 1.\n" + cleanup)
    b = read("##[mifal-job] lint\ndisk full\n##[error]Process completed with exit code 1.\n" + cleanup)
    assert not ci_failures.same_failure(ci_failures.signature(a), ci_failures.signature(b))
    assert ci_failures.same_failure(ci_failures.signature(a), ci_failures.signature(read(a.error.replace("1.", "7."))))
    assert "orphan" not in ci_failures.tail_lines(a.error) and "runtime lost" in ci_failures.tail_lines(a.error)
    # no failed-step line: the log ends before the cleanup
    assert "orphan" not in junit.failed_step_text("boom\n" + cleanup)


def test_two_different_errors_differ_through_read_report_with_long_cleanup_and_a_trailing_test_job():
    cleanup = "Post job cleanup.\n" + "Cleaning up orphan processes\n" * 400

    def read(err: str):
        log = (f"##[mifal-job] lint\n{err}\n##[error]Process completed with exit code 1.\n{cleanup}"
               "##[mifal-job] test\nGate: failed\n##[error]Process completed with exit code 1.\n")
        url = "https://github.com/acme/widgets/actions/runs/5/job/1"
        checks = [GhCheck(name="lint", state="failure", url=url), GhCheck(name="test", state="failure", url=url)]
        gh = SimpleNamespace(list_checks=lambda head: checks, run_report=lambda run_id, name: None,
                             failed_job_log=lambda run_id: log)
        return asyncio.run(merge_ci.read_report(gh, "abc1234"))

    a, b = read("runtime lost"), read("disk full")
    assert len(a.error) <= merge_ci.ERROR_TAIL and "runtime lost" not in a.error  # the old window misses the failure
    assert "lint" in a.unreadable_jobs and "test" not in a.unreadable_jobs
    assert not ci_failures.same_failure(ci_failures.signature(a), ci_failures.signature(b))
    assert ci_failures.same_failure(ci_failures.signature(a), ci_failures.signature(read("runtime lost")))
    assert "runtime lost" in ci_failures.log_tail(a)
