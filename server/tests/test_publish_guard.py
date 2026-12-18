"""The publish path guard (mifal.publish_guard) and the two publish checks, on real git repos."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import mifal
from mifal import publish, publish_guard

SEEDS = Path(mifal.__file__).parent / "seeds" / "checks"
DIR, TARGET = "public", "demos/a/3"


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repo on `main` with `public/` and a branch `work` checked out; `origin/main` is a ref to the same commit."""
    root = tmp_path / "wt"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "t@example.com")
    git(root, "config", "user.name", "Test")
    (root / "public").mkdir()
    (root / "public" / "index.html").write_text("<h1>hi</h1>\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "init")
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(root, "checkout", "-q", "-b", "work")
    return root


def commit(root: Path, files: dict[str, bytes | str | None]) -> None:
    for rel, content in files.items():
        path = root / rel
        if content is None:
            path.unlink()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "work")


def violations(root: Path) -> list[str]:
    return publish_guard.check_diff(root, "origin/main", DIR, TARGET)


def test_files_only_under_the_target_pass(repo):
    commit(repo, {"public/demos/a/3/index.html": "<p>ok</p>", "public/demos/a/3/s/shot.png": b"\x89PNG", "public/demos/a/3/a.woff2": b"w"})
    assert violations(repo) == []


def test_a_path_outside_the_target_fails(repo):
    commit(repo, {"public/demos/a/3/index.html": "<p>ok</p>", "public/demos/a/4/index.html": "<p>other</p>"})
    found = violations(repo)
    assert len(found) == 1 and "public/demos/a/4/index.html" in found[0] and "outside" in found[0]


def test_a_path_outside_the_publish_folder_fails(repo):
    commit(repo, {"README.md": "changed\n"})
    assert "README.md" in violations(repo)[0]


def test_a_sibling_folder_with_the_same_prefix_is_outside(repo):
    commit(repo, {"public/demos/a/30/index.html": "<p>x</p>"})
    assert "outside" in violations(repo)[0]


def test_a_symlink_fails(repo):
    (repo / "public/demos/a/3").mkdir(parents=True)
    os.symlink("/etc/hosts", repo / "public/demos/a/3/page.html")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "link")
    found = violations(repo)
    assert len(found) == 1 and "symlink" in found[0]


@pytest.mark.parametrize("name", ["run.sh", "app.py", "index.php", "noext", "page.html.exe"])
def test_a_forbidden_extension_fails(repo, name):
    commit(repo, {f"public/demos/a/3/{name}": "x"})
    found = violations(repo)
    assert len(found) == 1 and "extension" in found[0]


def test_the_extension_is_matched_in_any_case(repo):
    commit(repo, {"public/demos/a/3/PAGE.HTML": "<p>x</p>"})
    assert violations(repo) == []


def test_a_file_over_5_mb_fails(repo):
    commit(repo, {"public/demos/a/3/big.png": b"0" * (5 * 1024 * 1024 + 1)})
    found = violations(repo)
    assert len(found) == 1 and "over the 5 MB file limit" in found[0]


def test_a_change_over_50_mb_fails(repo, monkeypatch):
    monkeypatch.setattr(publish_guard, "MAX_TOTAL_BYTES", 3000)  # the rule, with a small limit: 50 MB of test data is slow
    commit(repo, {f"public/demos/a/3/p{i}.png": os.urandom(1000) for i in range(4)})
    found = violations(repo)
    assert len(found) == 1 and "limit" in found[0] and "p" not in found[0].split(" ")[0]


@pytest.mark.parametrize("secret", [
    "token ghp_" + "a" * 36, "AKIA" + "A" * 16, "-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----",
    "API_TOKEN=abcdef123456", "key sk-ant-" + "x" * 20,
])
def test_a_secret_fails(repo, secret):
    commit(repo, {"public/demos/a/3/notes.txt": f"hello\n{secret}\n"})
    found = violations(repo)
    assert len(found) == 1 and "secret" in found[0]


def test_a_removal_inside_the_target_passes_and_outside_fails(repo):
    commit(repo, {"public/demos/a/3/index.html": "<p>x</p>"})
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    commit(repo, {"public/demos/a/3/index.html": None})
    assert violations(repo) == []
    commit(repo, {"public/index.html": None})
    assert "public/index.html" in violations(repo)[0]


# ---- the checks, as the runner calls them -----------------------------------------------------------------------


def make_record(root: Path, tmp_path: Path, **kw) -> publish.PublishRecord:
    rec = publish.PublishRecord(id="pabc", target=TARGET, dir=DIR, base="main", title="Publish x", issue=7,
                                created_at="2026-01-01T00:00:00+00:00", **kw)
    project_root = tmp_path / "project"
    folder = publish.folder_of(project_root) / rec.id
    (folder / "files" / "s").mkdir(parents=True)
    (folder / "files" / "index.html").write_text("<p>new</p>")
    (folder / "files" / "s" / "a.css").write_text("a{}")
    (folder / "publish.json").write_text(rec.model_dump_json())
    return rec


def run_check(script: str, project_root: Path, wt: Path) -> dict:
    env = {**os.environ, "MIFAL_PROJECT": str(project_root), "MIFAL_TICKET": "7", "MIFAL_WORKTREE": str(wt),
           "MIFAL_PYTHON": sys.executable}
    out = subprocess.run(["bash", str(SEEDS / script)], env=env, capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def test_stage_copies_the_files_commits_and_the_guard_passes(repo, tmp_path):
    make_record(repo, tmp_path)
    result = run_check("publish-stage.sh", tmp_path / "project", repo)
    assert result["status"] == "pass", result
    assert (repo / "public/demos/a/3/s/a.css").read_text() == "a{}"
    assert git(repo, "status", "--porcelain") == ""
    assert run_check("publish-guard.sh", tmp_path / "project", repo)["status"] == "pass"


def test_stage_replaces_the_folder_so_old_files_go(repo, tmp_path):
    commit(repo, {"public/demos/a/3/old.html": "<p>old</p>"})
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    make_record(repo, tmp_path)
    assert run_check("publish-stage.sh", tmp_path / "project", repo)["status"] == "pass"
    assert not (repo / "public/demos/a/3/old.html").exists()


def test_unpublish_removes_exactly_the_target_folder(repo, tmp_path):
    commit(repo, {"public/demos/a/3/index.html": "<p>x</p>", "public/demos/a/4/index.html": "<p>y</p>"})
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    make_record(repo, tmp_path, remove=True)
    result = run_check("publish-stage.sh", tmp_path / "project", repo)
    assert result["status"] == "pass", result
    assert not (repo / "public/demos/a/3").exists()
    assert (repo / "public/demos/a/4/index.html").exists() and (repo / "public/index.html").exists()
    assert git(repo, "diff", "--name-only", "origin/main...HEAD") == "public/demos/a/3/index.html"
    assert run_check("publish-guard.sh", tmp_path / "project", repo)["status"] == "pass"


def test_unpublish_of_a_missing_folder_says_nothing_changes(repo, tmp_path):
    make_record(repo, tmp_path, remove=True)
    result = run_check("publish-stage.sh", tmp_path / "project", repo)
    assert result["status"] == "fail" and "Nothing changes" in result["summary"]


def test_a_retried_merge_publish_with_nothing_new_passes(repo, tmp_path):
    commit(repo, {"public/demos/a/3/index.html": "<p>new</p>", "public/demos/a/3/s/a.css": "a{}"})
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    make_record(repo, tmp_path, merge=True)
    result = run_check("publish-stage.sh", tmp_path / "project", repo)
    assert result["status"] == "pass" and "up to date" in result["summary"], result


def test_the_guard_check_fails_on_a_bad_path(repo, tmp_path):
    make_record(repo, tmp_path)
    commit(repo, {"public/evil.html": "<p>x</p>"})
    result = run_check("publish-guard.sh", tmp_path / "project", repo)
    assert result["status"] == "fail" and "public/evil.html" in result["summary"]


def test_without_a_record_the_checks_fail_as_environment(repo, tmp_path):
    result = run_check("publish-guard.sh", tmp_path / "none", repo)
    assert result["status"] == "fail" and result["category"] == "environment"
