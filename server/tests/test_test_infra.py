"""The test suite's own speed switches (docs/ci.md, "Test speed")."""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
from pathlib import Path

import pytest
import repo_template
import timing

ROOT = Path(__file__).resolve().parents[2]


def test_git_init_writes_no_sample_hooks(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path / "r")], check=True)
    assert not list((tmp_path / "r" / ".git").rglob("*.sample"))


def test_template_repos_have_no_sample_hooks(tmp_path: Path) -> None:
    repo_template.copy_repo(tmp_path / "proj", tmp_path / "origin.git")
    assert not list(tmp_path.rglob("*.sample"))


def test_cleanup_removes_the_templates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(repo_template, "_template", {})
    monkeypatch.setattr(repo_template, "_files_at_build", {})
    repo_template.copy_repo(tmp_path / "proj", None)
    base = repo_template._template["plain"]
    assert base.exists()
    repo_template.cleanup()
    assert not base.exists() and not repo_template._template


def test_time_factor(monkeypatch: pytest.MonkeyPatch) -> None:
    try:
        monkeypatch.setenv("MIFAL_TEST_TIME_FACTOR", "3")
        importlib.reload(timing)
        assert timing.limit(2) == 6 and timing.capped(45, 58) == 58 and timing.capped(10, 58) == 30
        monkeypatch.setenv("MIFAL_TEST_TIME_FACTOR", "junk")
        importlib.reload(timing)
        assert timing.limit(2) == 2
    finally:
        monkeypatch.undo()
        importlib.reload(timing)


def test_test_speed_parses_durations() -> None:
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        import test_speed
    finally:
        sys.path.remove(str(ROOT / "scripts"))
    out = "slowest 20 durations\n12.50s call     tests/test_a.py::test_x\n0.30s setup    tests/test_b.py::test_y[1]\n"
    assert test_speed.parse_durations(out) == [
        {"seconds": 12.5, "phase": "call", "test": "tests/test_a.py::test_x"},
        {"seconds": 0.3, "phase": "setup", "test": "tests/test_b.py::test_y[1]"}]


@pytest.mark.skipif(sys.platform == "darwin", reason="the script only refuses on non-macOS")
def test_ramdisk_refuses_off_macos() -> None:
    r = subprocess.run(["bash", str(ROOT / "scripts" / "ramdisk.sh"), "create"], capture_output=True, text=True)
    assert r.returncode == 1 and "macOS" in r.stderr


def test_ramdisk_usage_error() -> None:
    if sys.platform != "darwin":
        pytest.skip("the usage check runs after the platform check")
    r = subprocess.run(["bash", str(ROOT / "scripts" / "ramdisk.sh"), "bogus"], capture_output=True, text=True)
    assert r.returncode == 2
