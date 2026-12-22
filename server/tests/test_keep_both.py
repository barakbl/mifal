"""Which merge conflicts mifal solves by keeping both sides (`vcs/keep_both.py`), and which it must leave to the Coder."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from mifal.vcs.git import GitCli
from mifal.vcs.keep_both import keep_both


def git(cwd: Path, *args: str, check: bool = True) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x", *args], cwd=cwd, check=check,
                          capture_output=True, text=True).stdout


def conflict(tmp_path: Path, name: str, base: str, ours: str, theirs: str) -> tuple[Path, list[str]]:
    """A worktree in the middle of `git merge main`: the branch wrote `ours`, main wrote `theirs`."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    for branch, text in (("main", base), ("ours", ours), ("main", theirs)):
        git(repo, "checkout", "-q", *(["-b"] if branch == "ours" else []), branch, check=False)
        path.write_bytes(text.encode())
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", f"{branch} writes")
    git(repo, "checkout", "-q", "ours")
    return repo, GitCli(repo).merge_in(repo, "main")


BASE = "def old():\n    return 1\n"
TESTS = BASE + "\n\n@pytest.mark.slow\ndef test_{0}():\n    assert old() == 1\n"
SOLVED = {
    "a function each at the end": ("a.py", BASE, TESTS.format("a"), TESTS.format("b"), TESTS.format("b") + TESTS.format("a")[len(BASE):]),
    "a table row each": ("d.md", "| a |\n|---|\n", "| a |\n|---|\n| mine |\n", "| a |\n|---|\n| theirs |\n", "| a |\n|---|\n| theirs |\n| mine |\n"),
    "a key each": ("k.ts", "const q = {\n}\n", "const q = {\n  one: (n) => [n],\n}\n", "const q = {\n  two: (n) => [n],\n}\n",
                   "const q = {\n  two: (n) => [n],\n  one: (n) => [n],\n}\n"),
    "no line end at the end": ("n.md", "a\n", "a\nmine", "a\ntheirs", "a\ntheirs\nmine\n"),
}
LEFT = {
    "both change a line": ("a.py", "x = 1\n", "x = 2\n", "x = 3\n"),
    "one side deletes": ("a.md", "a\nb\n", "a\n", "a\nB\n"),
    "both add the same function": ("a.py", BASE, BASE + "\n\ndef new():\n    return 2\n", BASE + "\n\ndef new():\n    return 3\n"),
    "both set the same name": ("a.py", BASE, BASE + "LIMIT = 2\n", BASE + "LIMIT = 3\n"),
    "both add one line in common": ("a.md", "a\n", "a\n- shared\n- mine\n", "a\n- theirs\n- shared\n"),
    "half a block on one side": ("a.ts", "f()\n", "f()\nif (a) {\n", "f()\ng()\n"),
    "Python that does not read": ("a.py", BASE, BASE + "def (:\n", BASE + "\n\ndef b():\n    pass\n"),
    "a lock file": ("uv.lock", "a\n", "a\nmine\n", "a\ntheirs\n"),
    "Windows line ends": ("a.md", "a\r\n", "a\r\nmine\r\n", "a\r\ntheirs\r\n"),
}


@pytest.mark.parametrize("case", SOLVED)
def test_both_sides_stay_when_both_only_added_lines(tmp_path, case):
    name, base, ours, theirs, want = SOLVED[case]
    repo, files = conflict(tmp_path, name, base, ours, theirs)
    assert files == [name]
    cli = GitCli(repo)
    assert cli.keep_both(repo, files) == [name]
    assert (repo / name).read_text() == want  # main's lines first
    assert cli.unmerged_files(repo) == [] and cli.merging(repo)  # staged; the caller commits
    cli.commit_all(repo, "Merge main")
    assert not cli.merging(repo) and git(repo, "status", "--porcelain") == ""


@pytest.mark.parametrize("case", LEFT)
def test_any_doubt_leaves_the_file_as_git_left_it(tmp_path, case):
    name, base, ours, theirs = LEFT[case]
    repo, files = conflict(tmp_path, name, base, ours, theirs)
    assert files == [name]
    before = (repo / name).read_bytes()
    cli = GitCli(repo)
    assert cli.keep_both(repo, files) == []
    assert (repo / name).read_bytes() == before and cli.unmerged_files(repo) == [name]


def test_one_doubtful_conflict_leaves_the_whole_file():
    clean = "<<<<<<< o\nmine\n||||||| b\n=======\ntheirs\n>>>>>>> t\n"
    changed = "<<<<<<< o\nx2\n||||||| b\nx\n=======\nx3\n>>>>>>> t\n"
    assert keep_both("a.md", clean) == "theirs\nmine\n"
    assert keep_both("a.md", clean + "between\n" + changed) is None


@pytest.mark.parametrize("text", ["no conflict\n", "<<<<<<< o\na\n", ">>>>>>> t\n", "<<<<<<< o\n<<<<<<< o\n||||||| b\n=======\nb\n>>>>>>> t\n"])
def test_markers_that_do_not_add_up_are_left(text):
    assert keep_both("a.md", text) is None
