"""#1498: pytest's exit code 5 is "no test ran", not a failure and not a pass; a real failure names its command first."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from mifal.runtime import test_outcome as to
from mifal.runtime.test_outcome import clip, failure_text, ran_nothing, why_nothing_ran


def run_pytest(root: Path, *args: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args], cwd=root, env=env,
                          capture_output=True, text=True, check=False)


def test_a_file_that_skips_itself_ends_with_five_and_says_so(tmp_path):
    (tmp_path / "test_opt.py").write_text(
        'import pytest\n\npytest.importorskip("no_such_module_for_mifal_1498")\n\n\ndef test_x():\n    pass\n')
    done = run_pytest(tmp_path, "test_opt.py")
    assert done.returncode == 5, done.stdout
    assert ran_nothing(f"{sys.executable} -m pytest -q test_opt.py", done.returncode)
    assert why_nothing_ran(["test_opt.py"], done.stdout) == "`test_opt.py` skipped itself"


def test_a_marker_filter_that_leaves_every_test_out_has_its_own_reason(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\nmarkers = e2e: opt in\naddopts = -m \"not e2e\"\n")
    (tmp_path / "test_ui.py").write_text("import pytest\n\n\n@pytest.mark.e2e\ndef test_x():\n    pass\n")
    done = run_pytest(tmp_path, "test_ui.py")
    assert done.returncode == 5, done.stdout
    assert why_nothing_ran(["test_ui.py"], done.stdout) == "the repo's marker filter leaves out every test in `test_ui.py`"


def test_every_test_quarantined_is_the_reason_when_pytest_only_deselected(tmp_path):
    out = "1 deselected in 0.01s"
    assert why_nothing_ran(["tests/test_a.py"], out, ["tests/test_a.py::test_x"]) == (
        "every test in `tests/test_a.py` is quarantined")


def test_only_three_names_are_shown():
    files = [f"tests/test_{c}.py" for c in "abcde"]
    reason = why_nothing_ran(files, "5 skipped in 0.1s")
    assert "`tests/test_a.py`, `tests/test_b.py`, `tests/test_c.py` and 2 more" in reason


@pytest.mark.parametrize("code", [1, 2, 3, 4, 127, None, 0])
def test_every_other_exit_code_is_not_no_test_ran(code):
    assert not ran_nothing("python -m pytest -q tests/test_x.py", code)


def test_a_failed_test_and_a_broken_file_still_end_the_way_they_did(tmp_path):
    (tmp_path / "test_red.py").write_text("def test_x():\n    assert 0\n")
    (tmp_path / "test_broken.py").write_text("def test_x(:\n")
    assert run_pytest(tmp_path, "test_red.py").returncode == 1
    assert run_pytest(tmp_path, "test_broken.py").returncode == 2


def test_five_of_a_command_that_is_not_pytest_is_a_failure():
    assert not ran_nothing("npm test", 5)
    assert not ran_nothing("make test", 5)


def result(summary="Tests failed (exit code 5)", command="uv run pytest -q", **over):
    base = dict(status="fail", summary=summary, details={"command": command, "output_tail": "1 skipped"}, error=None,
                failed_tests=None, exit_code=None)
    base.update(over)
    return SimpleNamespace(**base)


def test_a_check_result_with_exit_code_five_ran_nothing():
    assert to.check_ran_nothing(result())
    assert not to.check_ran_nothing(result(summary="Tests failed (exit code 1)"))
    assert not to.check_ran_nothing(result(failed_tests=["tests/test_a.py::test_x"]))
    assert not to.check_ran_nothing(result(error="timeout"))
    assert not to.check_ran_nothing(result(status="pass"))
    assert not to.check_ran_nothing(result(command="npm test"))


def test_a_failure_starts_with_the_command_and_the_exit_code():
    out = "\n".join(["noise"] * 500 + ["FAILED tests/test_a.py::test_x - assert 0", "1 failed in 0.1s"])
    text = failure_text("python -m pytest -q tests/test_a.py", 1, out)
    lines = text.splitlines()
    assert lines[0] == "`python -m pytest -q tests/test_a.py` exited with 1:"
    assert lines[1] == "FAILED tests/test_a.py::test_x - assert 0"
    assert lines[2] == "End of the output:"
    assert lines[-1] == "1 failed in 0.1s"


def test_a_long_output_loses_only_the_start_of_its_tail():
    out = "\n".join(f"line {i} " + "x" * 80 for i in range(300)) + "\nFAILED tests/test_a.py::test_x - boom\n1 failed"
    text = failure_text("pytest -q", 1, out, tail_lines=200, limit=1000)
    assert len(text) <= 1000
    assert text.startswith("`pytest -q` exited with 1:\nFAILED tests/test_a.py::test_x - boom\nEnd of the output:\n")
    assert text.endswith("1 failed")


def test_a_very_long_command_and_many_failures_stay_short():
    out = "\n".join(f"FAILED tests/test_a.py::test_{i} - boom" for i in range(100))
    text = failure_text("pytest " + "x" * 400, 1, out, limit=500)
    assert text.splitlines()[0].startswith("`pytest xxx") and text.splitlines()[0].endswith("exited with 1:")
    assert "and " in text and "more" in text
    assert len(text.splitlines()[0]) < 200


def test_clip_keeps_the_head_of_a_failure_text_and_the_end_of_any_other_text():
    out = "\n".join(f"FAILED tests/test_a.py::test_{i} - boom" for i in range(3)) + "\n" + "z" * 5000
    text = failure_text("pytest -q", 2, out, tail_lines=12)
    clipped = clip(text, 400)
    assert len(clipped) <= 400 + 2
    assert clipped.startswith("`pytest -q` exited with 2:\nFAILED tests/test_a.py::test_0")
    assert clip("a" * 50 + "END", 10).endswith("END") and len(clip("a" * 50 + "END", 10)) == 10
