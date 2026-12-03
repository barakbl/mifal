"""`CiRecovery._quarantine_pr` takes the test id from a CI report: it must never read or write outside the worktree."""
from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from mifal import merge_ci

SRC = "def test_x():\n    assert True\n"


class StubGit:
    def __init__(self, populate) -> None:
        self.populate = populate
        self.calls: list[str] = []

    def fetch(self, base):
        self.calls.append("fetch")

    def create_branch_worktree(self, wt, branch, start):
        self.calls.append("create_branch_worktree")
        Path(wt).mkdir(parents=True, exist_ok=True)
        self.populate(Path(wt))

    def commit_all(self, wt, msg):
        self.calls.append("commit_all")

    def push(self, wt, branch, force):
        self.calls.append("push")

    def remove_worktree(self, wt, branch):
        self.calls.append("remove_worktree")


class StubHub:
    def __init__(self) -> None:
        self.prs: list[str] = []

    def default_branch(self):
        return "main"

    def create_pr(self, branch, base, title, body):
        self.prs.append(title)
        return SimpleNamespace(number=7)


def recovery(tmp_path: Path, populate):
    git, hub = StubGit(populate), StubHub()
    lock = asyncio.Lock()

    @contextlib.asynccontextmanager
    async def locked(holder):
        async with lock:
            yield

    rt = SimpleNamespace(paths=SimpleNamespace(worktree=lambda name: tmp_path / "wts" / name), git_lock=lock, git=locked)
    stage = SimpleNamespace(engine=None, hub=hub, git=git, rt=rt, req=SimpleNamespace(number=1, pr=1))
    return merge_ci.CiRecovery(stage), git, hub


def nothing(wt: Path) -> None:
    pass


@pytest.mark.parametrize("test_id", [
    "/etc/x.py::test_a",
    "../../x.py::test_a",
    "tests/../../x.py::test_a",
    "tests/test_a.txt::test_a",
    "web/foo.test.ts",
])
def test_an_id_outside_the_repo_opens_nothing(tmp_path, test_id):
    outside = tmp_path / "x.py"
    outside.write_text(SRC)
    rec, git, hub = recovery(tmp_path, nothing)
    assert asyncio.run(rec._quarantine_pr(test_id)) is None
    assert git.calls == [] and hub.prs == []
    assert outside.read_text() == SRC


def test_a_symlink_out_of_the_worktree_is_not_edited(tmp_path):
    outside = tmp_path / "outside.py"
    outside.write_text(SRC)

    def populate(wt: Path) -> None:
        (wt / "tests").mkdir()
        (wt / "tests" / "test_a.py").symlink_to(outside)

    rec, git, hub = recovery(tmp_path, populate)
    assert asyncio.run(rec._quarantine_pr("tests/test_a.py::test_x")) is None
    assert outside.read_text() == SRC
    assert "commit_all" not in git.calls and hub.prs == []


def test_a_valid_id_gets_the_marker(tmp_path):
    seen: dict[str, str] = {}

    def populate(wt: Path) -> None:
        (wt / "tests").mkdir()
        (wt / "tests" / "test_a.py").write_text(SRC)
        seen["file"] = str(wt / "tests" / "test_a.py")

    rec, git, hub = recovery(tmp_path, populate)
    assert asyncio.run(rec._quarantine_pr("tests/test_a.py::test_x")) == 7
    assert "@pytest.mark.quarantine" in Path(seen["file"]).read_text()
    assert "commit_all" in git.calls and "push" in git.calls
