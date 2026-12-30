"""#1580: when an old approval no longer covers the code. Real git in a scratch repo; no clock, no engine."""

from __future__ import annotations

import subprocess
from pathlib import Path

from mifal.runtime.kept_approval import REREVIEW_LINES, counted, criteria_key, lines_since
from mifal.vcs.git import GitCli


def sh(repo: Path, *args: str) -> str:
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"}
    return subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True, text=True).stdout.strip()


def write(repo: Path, name: str, text: str) -> None:
    p = repo / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def commit(repo: Path, message: str) -> str:
    sh(repo, "add", "-A")
    sh(repo, "commit", "-q", "-m", message)
    return sh(repo, "rev-parse", "HEAD")


def lines(n: int, word: str = "x") -> str:
    return "".join(f"{word} {i}\n" for i in range(n))


class Repo:
    """`main` with `app.py`, `origin/main` pointing at it, and a branch `feature` with one commit (the reviewed one)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.mkdir()
        sh(path, "init", "-q", "-b", "main")
        write(path, "app.py", "".join(f"l{i}\n" for i in range(1, 11)))
        self.base = commit(path, "base")
        sh(path, "update-ref", "refs/remotes/origin/main", self.base)
        sh(path, "checkout", "-q", "-b", "feature")
        write(path, "feature.py", "one\n")
        self.reviewed = commit(path, "feature")
        self.git = GitCli(path)

    def advance_main(self, files: dict[str, str]) -> str:
        sh(self.path, "checkout", "-q", "main")
        for name, text in files.items():
            write(self.path, name, text)
        tip = commit(self.path, "main moves on")
        sh(self.path, "update-ref", "refs/remotes/origin/main", tip)
        sh(self.path, "checkout", "-q", "feature")
        return tip

    def count(self, base_sha: str | None = None) -> int:
        return lines_since(self.git, self.path, self.reviewed, "main", base_sha or self.base)


def test_the_limit_is_one_number_and_tests_and_docs_do_not_count():
    assert REREVIEW_LINES == 150
    assert counted("server/src/mifal/a.py") and counted("web/src/App.tsx")
    # a name that only starts like a doc file is source
    for path in ("web/src/features/toggles/HistoryDrawer.tsx", "src/history.py", "src/notices.ts", "src/license_check.py"):
        assert counted(path), path
    for path in ("server/tests/test_a.py", "web/src/a.test.tsx", "docs/workflows.md", "README.md", "notes.txt", "web/e2e/a.spec.ts",
                 "CHANGELOG", "sub/LICENSE", "server/tests/conftest.py"):
        assert not counted(path), path


def test_the_lines_of_the_fix_count_added_and_removed(tmp_path):
    repo = Repo(tmp_path / "r")
    assert repo.count() == 0
    write(repo.path, "feature.py", lines(40))
    write(repo.path, "new.py", lines(20))
    commit(repo.path, "fix")
    assert repo.count() == (40 + 1) + 20  # feature.py: 40 added, 1 removed; new.py: 20 added


def test_test_files_and_docs_do_not_count(tmp_path):
    repo = Repo(tmp_path / "r")
    write(repo.path, "server/tests/test_big.py", lines(500))
    write(repo.path, "docs/big.md", lines(500))
    write(repo.path, "CHANGELOG", lines(500))
    write(repo.path, "app.py", "l1\nchanged\n")
    commit(repo.path, "fix")
    assert repo.count() == 1 + 9  # app.py: 1 added, 9 removed


def test_what_came_in_with_a_merge_of_the_base_does_not_count(tmp_path):
    repo = Repo(tmp_path / "r")
    repo.advance_main({"lib.py": lines(400), "app.py": "".join(f"l{i}\n" for i in range(1, 11)) + lines(100, "m")})
    sh(repo.path, "merge", "-q", "--no-edit", "origin/main")
    assert repo.count() == 0
    write(repo.path, "feature.py", "one\ntwo\nthree\n")
    commit(repo.path, "small fix")
    assert repo.count() == 2


def test_a_merge_the_run_recorded_as_its_base_does_not_count(tmp_path):
    """No `origin/main` to ask (a stacked PR): the base recorded for the run is the merged-in commit."""
    repo = Repo(tmp_path / "r")
    sh(repo.path, "update-ref", "-d", "refs/remotes/origin/main")
    tip = repo.advance_main({"lib.py": lines(400)})
    sh(repo.path, "update-ref", "-d", "refs/remotes/origin/main")
    sh(repo.path, "merge", "-q", "--no-edit", tip)
    assert repo.count(base_sha=tip) == 0


def test_a_conflict_counts_only_the_lines_the_coder_wrote(tmp_path):
    repo = Repo(tmp_path / "r")
    write(repo.path, "app.py", "".join("feat5\n" if i == 5 else f"l{i}\n" for i in range(1, 11)))
    repo.reviewed = commit(repo.path, "feature edits line 5")
    repo.advance_main({"lib.py": lines(400), "app.py": "".join("main5\n" if i == 5 else f"l{i}\n" for i in range(1, 11))})
    proc = subprocess.run(["git", "merge", "--no-edit", "origin/main"], cwd=repo.path, capture_output=True, text=True)
    assert proc.returncode != 0 and "app.py" in proc.stdout
    write(repo.path, "app.py", "".join("both5\n" if i == 5 else f"l{i}\n" for i in range(1, 11)))
    commit(repo.path, "merge main")
    assert repo.count() == 1


def test_a_branch_not_changed_since_counts_nothing_and_a_missing_commit_raises(tmp_path):
    repo = Repo(tmp_path / "r")
    assert repo.count() == 0
    try:
        lines_since(repo.git, repo.path, "0" * 40, "main", repo.base)
    except Exception as exc:  # noqa: BLE001 - the caller runs the reviewer when git cannot tell
        assert exc is not None
    else:
        raise AssertionError("an unknown reviewed commit must raise")


def test_criteria_key_ignores_ticks_and_other_sections_and_reads_done_when():
    a = "Intro\n\n## Acceptance criteria\n\n- [ ] one\n- [ ] two\n\n## Notes\nx"
    b = "Other intro\n\n### Acceptance criteria:\n- [x] one\n- [x] two\n"
    assert criteria_key(a) == criteria_key(b)
    assert criteria_key(a) != criteria_key("## Acceptance criteria\n- [ ] one\n- [ ] three")
    assert criteria_key("## Done when\n- [ ] one\n- [ ] two") == criteria_key(a)
    assert criteria_key("no criteria") == criteria_key("")
