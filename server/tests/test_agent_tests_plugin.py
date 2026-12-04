"""#395: the pytest plugin that records an agent's test sessions with the tree they ran on, and `GitCli.tree_hash`."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from mifal.runtime import agent_tests
from mifal.vcs.git import GitCli

#: the env of a child pytest must not look like a worker of the pytest running these tests
_CLEAN = {"PYTEST_XDIST_WORKER": "", "PYTEST_XDIST_WORKER_COUNT": "", "PYTEST_CURRENT_TEST": "", "PYTEST_ADDOPTS": ""}


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    (r / "server" / "tests").mkdir(parents=True)
    (r / "server" / "tests" / "test_a.py").write_text(textwrap.dedent("""
        import pytest

        def test_one(): pass

        def test_two(): pass

        @pytest.mark.skip
        def test_skipped(): pass
    """))
    (r / "server" / "tests" / "test_b.py").write_text("def test_bad(): assert False\n\ndef test_ok(): pass\n")
    (r / ".gitignore").write_text("__pycache__/\n")
    git(r, "init", "-b", "main")
    git(r, "config", "user.email", "t@example.com")
    git(r, "config", "user.name", "T")
    git(r, "add", "-A")
    git(r, "commit", "-m", "init")
    return r


def env_for(repo: Path, out: Path, **extra: str) -> dict[str, str]:
    base = {**os.environ, **_CLEAN, "PYTHONDONTWRITEBYTECODE": "1"}
    return {**base, **agent_tests.plugin_env(base, out, repo), **extra}


def pytest_in(repo: Path, env: dict[str, str], *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *args], cwd=cwd or repo,
                          env=env, capture_output=True, text=True, timeout=120)


def sessions(out: Path) -> list[dict]:
    return agent_tests.load_sessions(out)


def test_a_session_records_the_tree_before_and_after_and_per_file_counts(repo, tmp_path):
    out = tmp_path / "run" / "agent-tests"
    proc = pytest_in(repo, env_for(repo, out), "server/tests")
    assert proc.returncode == 1  # test_bad fails: the plugin does not change the exit status
    (s,) = sessions(out)
    assert s["id"] == 1 and s["unstable"] is False and s["tree_start"] == s["tree_end"]
    assert s["tree_start"] == GitCli(repo).tree_hash(repo)
    assert s["files"]["server/tests/test_a.py"] == {"passed": 2, "failed": 0, "skipped": 1, "errors": 0, "deselected": 0}
    assert s["files"]["server/tests/test_b.py"]["failed"] == 1 and s["files"]["server/tests/test_b.py"]["passed"] == 1
    assert s["partial"] is False and "server/tests" in s["command"] and s["started_at"] and s["ended_at"]
    assert not list(out.glob(".index-*"))


def test_two_sessions_get_two_files_and_paths_are_repo_relative_from_a_subdirectory(repo, tmp_path):
    out = tmp_path / "agent-tests"
    env = env_for(repo, out)
    pytest_in(repo, env, "tests/test_a.py", cwd=repo / "server")
    pytest_in(repo, env, "server/tests/test_a.py")
    first, second = sessions(out)
    assert (first["id"], second["id"]) == (1, 2) and "server/tests/test_a.py" in first["files"]


def test_a_node_id_or_keyword_run_is_partial(repo, tmp_path):
    out = tmp_path / "agent-tests"
    env = env_for(repo, out)
    pytest_in(repo, env, "server/tests/test_a.py::test_one")
    pytest_in(repo, env, "server/tests/test_a.py", "-k", "one")
    a, b = sessions(out)
    assert a["partial"] and b["partial"]
    assert b["files"]["server/tests/test_a.py"]["deselected"] >= 1


def test_a_file_edited_while_the_tests_run_makes_the_session_unstable(repo, tmp_path):
    out = tmp_path / "agent-tests"
    (repo / "server" / "tests" / "test_c.py").write_text(
        f"from pathlib import Path\n\ndef test_edit():\n    Path({str(repo / 'server' / 'edited.py')!r}).write_text('x = 1')\n")
    pytest_in(repo, env_for(repo, out), "server/tests/test_c.py")
    (s,) = sessions(out)
    assert s["unstable"] is True and s["tree_start"] != s["tree_end"]
    assert agent_tests.reusable(sessions(out), s["tree_end"], ["server/tests/test_c.py"]) == []


def test_the_real_index_and_the_worktree_are_untouched(repo, tmp_path):
    out = tmp_path / "agent-tests"
    (repo / "new.txt").write_text("new")
    (repo / "server" / "tests" / "test_a.py").write_text("def test_one(): pass\n")
    before = (git(repo, "status", "--porcelain"), git(repo, "diff", "--cached"), (repo / ".git" / "index").read_bytes())
    pytest_in(repo, env_for(repo, out), "server/tests/test_a.py")
    after = (git(repo, "status", "--porcelain"), git(repo, "diff", "--cached"), (repo / ".git" / "index").read_bytes())
    assert before == after and "?? new.txt" in after[0] and after[1] == ""
    assert sessions(out)[0]["tree_start"] == GitCli(repo).tree_hash(repo)


def test_uncommitted_edits_change_the_tree(repo):
    g = GitCli(repo)
    clean = g.tree_hash(repo)
    assert clean == git(repo, "rev-parse", "HEAD^{tree}").strip()
    (repo / "server" / "x.py").write_text("x = 1")
    assert g.tree_hash(repo) != clean


def test_it_writes_only_inside_its_directory(repo, tmp_path):
    out = tmp_path / "run" / "agent-tests"

    def snapshot() -> set[Path]:
        return {p for p in tmp_path.rglob("*") if ".git" not in p.relative_to(tmp_path).parts}

    before = snapshot()
    pytest_in(repo, env_for(repo, out), "server/tests/test_a.py")
    new = snapshot() - before
    assert new and all(p == out or p == out.parent or out in p.parents for p in new)
    assert list(out.glob("*.json")) and not list(out.glob("*.tmp")) and not list(out.glob(".index-*"))


def test_it_does_nothing_without_its_env_or_outside_the_worktree(repo, tmp_path):
    out = tmp_path / "agent-tests"
    env = env_for(repo, out)
    pytest_in(repo, {k: v for k, v in env.items() if k != "MIFAL_AGENT_TESTS_DIR"}, "server/tests/test_a.py")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "test_z.py").write_text("def test_z(): pass\n")
    proc = pytest_in(repo, env, "test_z.py", cwd=elsewhere)
    assert proc.returncode == 0 and not out.exists()


def test_it_fails_open_when_the_directory_cannot_be_written(repo, tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("not a directory")
    proc = pytest_in(repo, env_for(repo, blocked / "agent-tests"), "server/tests/test_a.py")
    assert proc.returncode == 0 and "2 passed" in proc.stdout and "Error" not in proc.stderr


def test_it_fails_open_when_git_is_missing(repo, tmp_path):
    out = tmp_path / "agent-tests"
    bare = tmp_path / "empty-bin"
    bare.mkdir()
    proc = pytest_in(repo, env_for(repo, out, PATH=str(bare)), "server/tests/test_a.py")
    assert proc.returncode == 0 and "2 passed" in proc.stdout
    assert sessions(out) == []


def test_a_collection_error_keeps_pytests_exit_status(repo, tmp_path):
    (repo / "server" / "tests" / "test_err.py").write_text("import nothing_here\n")
    proc = pytest_in(repo, env_for(repo, tmp_path / "agent-tests"), "server/tests/test_err.py")
    assert proc.returncode == 2
