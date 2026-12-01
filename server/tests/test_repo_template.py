"""The per-worker template repo (tests/repo_template.py): copies are independent and the template stays untouched."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import repo_template
from cli_helpers import make_git_repo
from engine_stubs import make_repo


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def test_copies_have_their_own_remote_and_do_not_touch_the_template(tmp_path: Path) -> None:
    bare_a = make_repo(tmp_path / "a" / "proj")
    bare_b = make_repo(tmp_path / "b" / "proj")
    assert bare_a != bare_b
    assert Path(_git(tmp_path / "a" / "proj", "remote", "get-url", "origin")) == bare_a
    assert Path(_git(tmp_path / "b" / "proj", "remote", "get-url", "origin")) == bare_b
    (tmp_path / "a" / "proj" / "x.txt").write_text("x")
    _git(tmp_path / "a" / "proj", "add", "-A")
    _git(tmp_path / "a" / "proj", "commit", "-m", "more")
    _git(tmp_path / "a" / "proj", "push", "origin", "main")
    assert _git(bare_b, "rev-list", "--count", "main") == "1"
    assert _git(tmp_path / "b" / "proj", "status", "--porcelain") == ""
    assert _git(tmp_path / "a" / "proj", "rev-parse", "main@{upstream}") == _git(bare_a, "rev-parse", "main")
    repo_template.assert_untouched()


def test_plain_repo_and_slow_path_when_target_exists(tmp_path: Path) -> None:
    root = make_git_repo(tmp_path / "p", origin=True)
    assert Path(_git(root, "remote", "get-url", "origin")) == tmp_path.resolve() / "p-origin.git"
    plain = make_git_repo(tmp_path / "q")
    assert _git(plain, "remote") == "" and _git(plain, "rev-list", "--count", "HEAD") == "1"
    assert not repo_template.copy_repo(tmp_path / "p", tmp_path / "other-origin.git")  # target exists: slow path
    repo_template.assert_untouched()


def test_a_write_into_the_template_names_the_file(tmp_path: Path) -> None:
    make_git_repo(tmp_path / "r")
    stray = repo_template._template["plain"] / "proj" / "stray.txt"
    stray.write_text("x")
    try:
        with pytest.raises(AssertionError, match=r"plain test repo template was modified: added proj/stray\.txt"):
            repo_template.assert_untouched()
    finally:
        stray.unlink()
    repo_template.assert_untouched()
