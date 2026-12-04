"""The stability job of a PR: `scripts/stability.py` runs the changed tests repeatedly, `mifal.stability` words the warning."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from mifal import stability

SCRIPT = Path(__file__).parents[2] / "scripts" / "stability.py"


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@x", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin", "HOME": str(cwd)})


def pr_repo(tmp_path: Path, test_source: str) -> Path:
    """A repo whose `main` has one stable test and whose branch adds `tests/test_new.py`."""
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "test_old.py").write_text("def test_old():\n    pass\n")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    git(repo, "checkout", "-q", "-b", "pr")
    (repo / "tests" / "test_new.py").write_text(test_source)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "add a test")
    return repo


def run_script(repo: Path, *extra: str) -> tuple[subprocess.CompletedProcess, dict]:
    out = repo / "stability.json"
    proc = subprocess.run([sys.executable, str(SCRIPT), "--base", "main", "--runs", "4", "--chaos-delay", "0", "--out", str(out), *extra],
                          cwd=repo, capture_output=True, text=True)
    return proc, json.loads(out.read_text())


# a test that fails on one attempt in four, by a counter outside the repo: the same result a race gives, without the luck
RACY = '''
import pathlib

def test_racy():
    counter = pathlib.Path(__file__).parents[2] / "counter"
    n = int(counter.read_text()) if counter.exists() else 0
    counter.write_text(str(n + 1))
    assert n % 4 != 2, "lost the race"
'''


def test_a_racy_test_added_in_a_pr_is_reported_and_the_job_still_exits_zero(tmp_path: Path) -> None:
    repo = pr_repo(tmp_path, RACY)
    proc, report = run_script(repo)
    assert proc.returncode == 0
    assert report["files"] == ["tests/test_new.py"] or report["files"][0].endswith("tests/test_new.py")
    assert [(f["nodeid"], f["run"], f["mode"]) for f in report["failures"]] == [("tests/test_new.py::test_racy", 3, "plain")]
    assert "lost the race" in report["failures"][0]["text"]


def test_a_stable_test_and_an_unchanged_test_report_nothing(tmp_path: Path) -> None:
    repo = pr_repo(tmp_path, "def test_new():\n    pass\n")
    proc, report = run_script(repo)
    assert proc.returncode == 0 and report["failures"] == []
    assert len(report["files"]) == 1  # test_old.py is not changed by the PR


def test_a_pr_without_a_changed_test_runs_nothing(tmp_path: Path) -> None:
    repo = pr_repo(tmp_path, "def test_new():\n    pass\n")
    git(repo, "rm", "-q", "tests/test_new.py")
    git(repo, "commit", "-qm", "drop")
    _, report = run_script(repo)
    assert report["files"] == [] and report["failures"] == []


def test_the_report_becomes_a_comment_and_a_stage_line() -> None:
    raw = json.dumps({"files": ["tests/test_new.py"], "runs": 10, "chaos_delay": 0.3, "failures": [
        {"nodeid": "tests/test_new.py::test_racy", "run": 3, "mode": "plain", "text": "Boom"},
        {"nodeid": "tests/test_new.py::test_racy", "run": 1, "mode": "chaos", "text": "Boom"}]})
    report = stability.parse(raw)
    assert report is not None and report.unstable
    body = stability.comment_body(report, "abcdef0123")
    assert body.startswith("<!-- mifal:stability:abcdef0 -->") and "test_racy" in body and "2 runs" in body
    assert "run 3, chaos" in body and "not blocked" in body
    assert stability.summary(report) == {"tests": ["tests/test_new.py::test_racy"], "runs": 10}


def test_a_missing_or_clean_report_is_nothing() -> None:
    assert stability.parse(None) is None and stability.parse("nope") is None and stability.parse("[]") is None
    clean = stability.parse(json.dumps({"files": ["a"], "runs": 10, "failures": []}))
    assert clean is not None and not clean.unstable


def test_main_prints_the_comment_only_for_an_unstable_report(tmp_path, capsys):
    import json

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"runs": 10, "failures": [{"nodeid": "tests/t.py::test_x", "run": 2, "mode": "plain", "text": "a ``` b"}]}))
    assert stability.main([str(bad), "abcdef1234"]) == 0
    out = capsys.readouterr().out
    assert "mifal:stability:abcdef1" in out and "tests/t.py::test_x" in out and "```\n" in out and "a ``` b" not in out

    ok = tmp_path / "ok.json"
    ok.write_text(json.dumps({"runs": 10, "failures": []}))
    assert stability.main([str(ok), "abcdef1234"]) == 0
    assert stability.main([str(tmp_path / "missing.json"), "abcdef1234"]) == 0
    assert capsys.readouterr().out == ""
