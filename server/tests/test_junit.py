from pathlib import Path

from mifal.runtime import junit

DATA = Path(__file__).parent / "data"


def test_retry_that_passed_is_a_flake():
    results = {r.nodeid: r for r in junit.parse_junit((DATA / "junit_green_retry.xml").read_text())}
    assert results["tests/test_a.py::test_race"].flaky
    assert not results["tests/test_a.py::test_one"].flaky
    assert "tests/test_b.py::TestK::test_m" in results


def test_failure_after_retry_is_not_a_flake():
    results = {r.nodeid: r for r in junit.parse_junit((DATA / "junit_double_fail.xml").read_text())}
    bad = results["tests/test_b.py::test_bad"]
    assert bad.failed and bad.attempts == 2 and not bad.flaky


def test_real_pytest_report_with_reruns():
    results = {r.nodeid: r for r in junit.parse_junit((DATA / "junit_retry_and_fail.xml").read_bytes())}
    assert results["test_demo.py::test_flaky"].flaky
    assert results["test_demo.py::test_bad"].failed


def test_bad_xml_raises():
    import pytest
    with pytest.raises(ValueError):
        junit.parse_junit("<nope")


def test_failure_text():
    text = junit.failure_text((DATA / "junit_double_fail.xml").read_text(), ["tests/test_b.py::test_bad"])
    assert "assert 1 == 2" in text


def test_log_pytest_and_vitest():
    assert junit.parse_log((DATA / "ci_log_pytest.txt").read_text()) == [
        "tests/test_b.py::test_bad", "tests/test_c.py::TestK::test_m[param-1]", "tests/test_d.py::test_setup"]
    assert junit.parse_log((DATA / "ci_log_vitest.txt").read_text()) == [
        "src/features/board/Card.test.tsx > renders the title", "src/lib/x.test.ts > does a thing"]


def test_file_of_and_excerpt():
    assert junit.file_of("tests/test_a.py::TestK::t") == "tests/test_a.py"
    assert junit.file_of("src/a.test.ts > does it") == "src/a.test.ts"
    out = junit.excerpt("x" * 5000 + "end")
    assert len(out.encode()) <= junit.EXCERPT_CAP and out.endswith("end")


def test_the_retried_attempt_text_keeps_the_last_attempt_and_its_tail_and_skips_bad_lines():
    import json

    lines = [
        json.dumps({"nodeid": "tests/a.py::t", "when": "call", "longrepr": "first"}),
        "not json",
        json.dumps({"nodeid": "tests/a.py::t", "when": "call", "longrepr": "\x1b[31mred\x1b[0m " + "x" * 5000 + "END"}),
        json.dumps({"nodeid": "tests/a.py::empty", "when": "call", "longrepr": "  "}),
        json.dumps(["list"]),
        json.dumps({"nodeid": 1, "longrepr": "x"}),
    ]
    out = junit.parse_rerun_text("\n".join(lines))
    assert list(out) == ["tests/a.py::t"]
    assert len(out["tests/a.py::t"]) == 4000 and out["tests/a.py::t"].endswith("END")
    assert junit.parse_rerun_text(None) == {} and junit.parse_rerun_text(b"") == {}


VITEST = ("2026-12-14T10:46:36.7910832Z \x1b[41m\x1b[1m FAIL \x1b[22m\x1b[49m src/lib/no-info-title.test.ts"
          "\x1b[2m > \x1b[22mno informational title\x1b[2m > \x1b[22mevery native title repeats an aria-label or visible text")


def test_a_timestamped_vitest_fail_line_with_ansi_codes_gives_the_test_id():
    assert junit.parse_log(VITEST) == [
        "src/lib/no-info-title.test.ts > no informational title > every native title repeats an aria-label or visible text"]


def test_a_timestamped_pytest_failed_line_gives_the_node_id():
    log = "2026-12-14T10:00:00.1234567Z FAILED tests/test_a.py::test_x - assert 1 == 2\n2026-12-14T10:00:01Z 1 failed\n"
    assert junit.parse_log(log) == ["tests/test_a.py::test_x"]


def test_excerpt_and_log_tail_drop_the_timestamps_and_are_never_empty_for_a_log_with_text():
    log = "2026-12-14T10:00:00.1Z building\n2026-12-14T10:00:01.2Z ##[error]Process completed with exit code 1.\n"
    assert junit.excerpt(log) == "building\n##[error]Process completed with exit code 1."
    assert junit.log_tail(log) == "##[error]Process completed with exit code 1."
    assert junit.log_tail("2026-12-14T10:00:00Z only this\n") == "only this"
    assert junit.log_tail("") == ""


def test_log_tail_keeps_the_failed_tests_block():
    log = "2026-12-14T10:00:00Z noise\n2026-12-14T10:00:01Z Failed Tests 1\n2026-12-14T10:00:02Z  FAIL a.test.ts > x\n"
    assert junit.log_tail(log).startswith("Failed Tests 1")
