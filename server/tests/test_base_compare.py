"""#242: failing test ids of a check, the comparison with the base, and where the list shows (status comment, PR text)."""

from __future__ import annotations

from mifal.runtime import status_comment
from mifal.runtime.base_compare import OUTPUT_TAIL_CAP, compare, failed_ids, usable_base_ids
from mifal.runtime.deliver import pr_body
from mifal.schemas import BaselineRef, CheckRunResult, RunRecord, StepRecord

JUNIT = """<testsuites><testsuite>
<testcase classname="tests.test_a" name="test_ok"/>
<testcase classname="tests.test_a" name="test_bad"><failure message="boom">x</failure></testcase>
<testcase classname="tests.test_a.TestK" name="test_err"><error message="e">x</error></testcase>
</testsuite></testsuites>"""


def fail(tail: str = "", **kw) -> CheckRunResult:
    return CheckRunResult(status="fail", summary="failed", details={"output_tail": tail}, **kw)


def test_ids_from_a_junit_file(tmp_path):
    (tmp_path / "junit.xml").write_text(JUNIT)
    assert failed_ids(fail("no names"), tmp_path) == ["tests/test_a.py::test_bad", "tests/test_a.py::TestK::test_err"]


def test_junit_file_wins_over_the_log(tmp_path):
    (tmp_path / "junit.xml").write_text(JUNIT)
    assert "tests/test_a.py::test_bad" in failed_ids(fail("FAILED other.py::t"), tmp_path)  # type: ignore[operator]


def test_ids_from_the_log_without_a_report(tmp_path):
    assert failed_ids(fail("FAILED a.py::t1 - boom\nFAILED a.py::t2\n2 failed"), tmp_path) == ["a.py::t1", "a.py::t2"]


def test_a_cut_log_gives_no_ids(tmp_path):
    tail = "FAILED a.py::t1\n" + "x" * OUTPUT_TAIL_CAP
    assert failed_ids(fail(tail[-OUTPUT_TAIL_CAP:]), tmp_path) is None


def test_a_crash_or_a_timeout_gives_no_ids(tmp_path):
    assert failed_ids(fail("FAILED a.py::t1", error="timeout after 5s"), tmp_path) is None


def test_no_names_and_a_broken_report_give_none(tmp_path):
    (tmp_path / "junit.xml").write_text("<testsuites><oops")
    assert failed_ids(fail("2 failed"), tmp_path) is None


def test_ids_on_the_result_are_kept(tmp_path):
    assert failed_ids(fail("", failed_tests=["x"]), tmp_path) == ["x"]


def test_compare_splits_new_from_base():
    assert compare(["a", "b", "c"], ["b", "z"]) == (["a", "c"], ["b"])


def test_usable_base_ids():
    assert usable_base_ids(fail(failed_tests=["a"]), "code") == ["a"]
    assert usable_base_ids(fail(failed_tests=["a"]), "environment") is None
    assert usable_base_ids(fail(failed_tests=["a"], error="crash"), None) is None
    assert usable_base_ids(fail(failed_tests=[]), None) is None
    assert usable_base_ids(None, None) is None


def record() -> RunRecord:
    rec = RunRecord(ticket="7", seq=1, kind="issue", created_at="t", status="running", base_branch="main", base_sha="abc1234def")
    rec.steps = [StepRecord(
        id="02-tests", index=2, node_id="t", node_type="check", node_name="Run tests", status="succeeded", outcome="pass",
        summary="2 tests fail; all of them also fail on main", failure_category="preexisting",
        baseline=BaselineRef(base_sha="abc1234def", status="fail"), base_failed_tests=["a.py::t1", "a.py::t2"],
    )]
    return rec


def test_status_comment_lists_the_base_failures():
    text = status_comment.render(record())
    assert "2 already failing on main (`abc1234`): `a.py::t1`, `a.py::t2`" in text


def test_pr_text_lists_the_base_failures(tmp_path):
    from mifal.runtime.paths import RuntimePaths

    env = type("Env", (), {"paths": RuntimePaths(tmp_path)})()
    body = pr_body(env, record())  # type: ignore[arg-type]
    assert "## Already failing on the base" in body
    assert "`main` (`abc1234`) fails these tests too" in body and "- `a.py::t1`" in body and "- `a.py::t2`" in body


def test_log_ids_must_match_the_summary_count(tmp_path):
    assert failed_ids(fail("FAILED a.py::t1\n2 failed, 3 passed"), tmp_path) is None
    assert failed_ids(fail("FAILED a.py::t1\n1 failed, 1 error, 3 passed"), tmp_path) is None
    assert failed_ids(fail("FAILED a.py::t1\nno summary"), tmp_path) is None


def test_vitest_suite_failure_makes_log_ids_unknown(tmp_path):
    tail = (
        " FAIL  a.test.ts > t1\n FAIL  b.test.ts [ suite failed ]\n"
        " Test Files  2 failed | 3 passed (5)\n      Tests  1 failed | 9 passed (10)\n"
    )
    assert failed_ids(fail(tail), tmp_path) is None
    ok = " FAIL  a.test.ts > t1\n Test Files  1 failed | 3 passed (4)\n      Tests  1 failed | 9 passed (10)\n"
    assert failed_ids(fail(ok), tmp_path) == ["a.test.ts > t1"]
