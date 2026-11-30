"""The one-line summary of a failed merge stage (merge_summary.py), built from real outputs."""
from mifal import merge_summary as ms

PYTEST = """\
============================= test session starts ==============================
FAILED tests/test_move_rules.py::test_a - AssertionError
FAILED tests/test_move_rules.py::test_b - AssertionError
/private/var/folders/xx/T/pytest-of-barak/pytest-12/test_a0/repo/x.py:3: AssertionError
=========================== short test summary info ============================
5 failed, 40 passed in 12.34s
"""

VITEST = """\
 FAIL  src/features/board/lib.test.ts > canMarkReviewed > hides it
AssertionError: expected true to be false
 Test Files  1 failed | 20 passed (21)
      Tests  2 failed | 359 passed (361)
"""


def test_pytest_uses_runner_summary_and_file_not_temp_path():
    s = ms.summarize("tests", "`pytest` exited with 1:\n...", output=PYTEST)
    assert s == "Tests failed after rebase: 5 failed, 40 passed in tests/test_move_rules.py"
    assert "/var/folders" not in s and "pytest-of-" not in s


def test_vitest():
    s = ms.summarize("tests", "x", output=VITEST)
    assert s == "Tests failed after rebase: 2 failed in src/features/board/lib.test.ts"


def test_tests_timeout():
    assert ms.summarize("tests", "The tests timed out after 600s: pytest") == "Tests timed out after rebase: 600s"


def test_conflict_files():
    s = ms.summarize("conflict", "Could not resolve the conflict in a.py, b.py, c.py.")
    assert s.startswith("Conflict in 3 files")
    assert ms.summarize("conflict", "main kept moving: re-rebased 3 times", ) == "Conflict: main kept moving, retry the merge"


def test_checks_failed():
    s = ms.summarize("checks", "x", ci={"test_ids": ["a", "b"], "job": "test"})
    assert s == "Checks failed: test (2 failed tests)"


def test_timeout():
    assert ms.summarize("timeout", "Still waiting", ci={"job": "test"}) == "Timed out waiting for CI: test"
    assert ms.summarize("timeout", "Still waiting") == "Timed out waiting for CI"


def test_restart_constant():
    assert ms.RESTART == "Interrupted by a restart"


def test_error_falls_back_to_first_line_and_caps_length():
    s = ms.summarize("error", "GitHub: " + "boom " * 100)
    assert len(s) <= ms.MAX_LEN and s.endswith("…")


def test_fallback_old_detail_skips_prefix_and_paths():
    detail = "Merge failed: the merge stage failed. \n/var/folders/ab/pytest-of-x/pytest-1\nGit failed: nope"
    assert ms.fallback_summary(detail) == "Git failed: nope"
    assert ms.fallback_summary("") == ""


def test_tests_category_with_timed_out_in_output_does_not_raise():
    msg = "The tests failed after the rebase:\nE   requests.exceptions.ReadTimeout: Read timed out\n1 failed in 3s"
    out = ms.summarize("tests", msg, msg, output="FAILED tests/test_net.py::test_timed_out\n1 failed in 3s")
    assert out.startswith("Tests failed after rebase")
    assert len(out) <= 140
