"""#836: a test that hits its timeout fails once; `--reruns` must not retry it (the retry runs with no timeout)."""

from __future__ import annotations

import subprocess
import sys

TEST = """
import threading

def test_hangs():
    threading.Event().wait(5)
"""


def run_pytest(tmp_path, *extra):
    (tmp_path / "test_hang.py").write_text(TEST)
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-p", "no:randomly",
         "--timeout", "1", "--timeout-method", "signal", "-q", "--reruns", "1", "--reruns-delay", "0", *extra,
         str(tmp_path / "test_hang.py")],
        capture_output=True, text=True, cwd=tmp_path, timeout=100,
    )


def test_a_timed_out_test_fails_once_and_is_not_retried(tmp_path):
    out = run_pytest(tmp_path, "--rerun-except", "Timeout")
    text = out.stdout + out.stderr
    assert out.returncode != 0
    assert "Timeout" in text
    last = text.strip().splitlines()[-1]
    assert "1 failed" in last and "rerun" not in last, text


def test_without_rerun_except_the_retry_happens(tmp_path):
    """The control: the flag is what stops the retry."""
    out = run_pytest(tmp_path)
    assert "1 rerun" in out.stdout, out.stdout


def test_a_retry_that_hangs_is_timed_out_too(tmp_path):
    """Attempt 1 times out and is retried (no --rerun-except here); attempt 2 hangs too. The conftest hook re-arms the
    timeout for the retry, so it fails again instead of running to the end and passing."""
    import shutil
    from pathlib import Path

    here = Path(__file__).parent
    shutil.copy(here / "conftest.py", tmp_path / "conftest.py")
    for helper in here.glob("*.py"):
        if helper.name != "conftest.py" and not helper.name.startswith("test_"):
            shutil.copy(helper, tmp_path / helper.name)
    # the copied conftest looks for the seeding plugin next to the package, which is not there
    shutil.copy(here.parent / "src" / "mifal" / "runtime" / "seed_plugin" / "mifal_seed.py", tmp_path / "mifal_seed.py")
    (tmp_path / "test_flip.py").write_text(
        "import threading\ndef test_flip():\n    threading.Event().wait(5)\n")
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-p", "no:randomly", "--timeout", "1",
         "--timeout-method", "signal", "-q", "--reruns", "1", "--reruns-delay", "0",
         str(tmp_path / "test_flip.py")],
        capture_output=True, text=True, cwd=tmp_path, timeout=100,
    )
    text = out.stdout + out.stderr
    last = text.strip().splitlines()[-1]
    assert "1 failed" in last and "1 rerun" in last and "passed" not in last, text
