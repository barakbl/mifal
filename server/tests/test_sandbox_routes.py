"""Issue #636: `/api/repos/{repo}/sandboxes` (list, get, default, delete, test)."""

from __future__ import annotations

from pathlib import Path

import pytest
from api_helpers import R, app_client, ctx_of
from cli_helpers import make_git_repo
from sandbox_helpers import make_sandbox
from sandbox_helpers import script as sb_script

from mifal import sandbox as sb
from mifal.config import load_project
from mifal.schemas import SandboxJobRef


@pytest.fixture
def repo(tmp_path: Path, web_dist: Path):
    project = load_project(make_git_repo(tmp_path / "repo"))
    with app_client(project, web_dist) as c:
        yield c


def test_list_is_empty_without_sandboxes(repo):
    assert repo.get(f"{R}/sandboxes").json() == []
    assert repo.get(f"{R}/sandboxes/local").status_code == 404


def test_list_shows_kind_url_default_status_and_problems(repo):
    project = ctx_of(repo).project
    make_sandbox(project, "local")
    broken = make_sandbox(project, "broken")
    (broken / "sandbox.sh").unlink()
    body = repo.get(f"{R}/sandboxes").json()
    assert [(s["name"], s["kind"], s["default"], s["status"]) for s in body] == [
        ("broken", "local", False, "broken"), ("local", "local", True, "idle"),
    ]
    assert body[1]["url"] == "http://127.0.0.1:{port}" and body[1]["last_job"] is None
    assert body[0]["problems"] == [".mifal/sandbox/broken/sandbox.sh is missing"]
    assert repo.get(f"{R}/sandboxes/local").json() == body[1]
    exclude = (project.root / ".git" / "info" / "exclude").read_text().splitlines()
    assert "/.mifal/sandbox/" in exclude  # private like the production folder


def test_a_held_sandbox_is_busy(repo):
    project = ctx_of(repo).project
    make_sandbox(project)
    sb.acquire(project, "local", SandboxJobRef(holder="verify job A"))
    try:
        assert repo.get(f"{R}/sandboxes/local").json()["status"] == "busy"
    finally:
        sb.release(project, "local")


def test_set_the_default(repo):
    project = ctx_of(repo).project
    make_sandbox(project, "local")
    make_sandbox(project, "staging")
    body = repo.put(f"{R}/sandboxes/default", json={"name": "staging"}).json()
    assert {s["name"]: s["default"] for s in body} == {"local": False, "staging": True}
    assert repo.put(f"{R}/sandboxes/default", json={"name": "nope"}).status_code == 404
    assert repo.put(f"{R}/sandboxes/default", json={"name": "../x"}).status_code == 422


def test_delete_removes_the_folder_unless_a_job_uses_it(repo):
    project = ctx_of(repo).project
    folder = make_sandbox(project)
    sb.acquire(project, "local", SandboxJobRef(holder="verify job 20261211T100000Z"))
    try:
        r = repo.delete(f"{R}/sandboxes/local")
        assert r.status_code == 409 and r.json()["detail"] == "sandbox local is in use by verify job 20261211T100000Z"
        assert folder.is_dir()
    finally:
        sb.release(project, "local")
    assert repo.delete(f"{R}/sandboxes/local").json() == {"deleted": "local"}
    assert not folder.exists()
    assert repo.delete(f"{R}/sandboxes/local").status_code == 404


def test_test_brings_the_sandbox_up_on_the_default_branch_and_down_again(repo, tmp_path):
    project = ctx_of(repo).project
    (project.root / "index.html").write_text("on main")
    from cli_helpers import sh

    sh("git", "add", "-A", cwd=project.root)
    sh("git", "commit", "-m", "page", cwd=project.root)
    folder = make_sandbox(project)
    body = repo.post(f"{R}/sandboxes/local/test").json()
    assert body["ok"] is True and body["status"] == "ok" and body["summary"].startswith("ready in "), body
    assert isinstance(body["log_tail"], str)
    assert not (folder / "data").exists() and sb.holder_of(project, "local") is None


def test_a_failing_test_returns_the_summary_hint_and_log_tail(repo):
    project = ctx_of(repo).project
    folder = make_sandbox(project, script=sb_script(
        'up) emit failed "migrate failed" "see the log"; exit 0 ;;\n'
        'down) emit ok "down"; echo down >> "$MIFAL_SANDBOX_DIR/downs" ;;\n'
        'logs) emit ok "the app log" ;;',
    ))
    body = repo.post(f"{R}/sandboxes/local/test").json()
    assert body["ok"] is False and body["status"] == "failed"
    assert body["summary"] == "migrate failed" and body["logs_hint"] == "see the log"
    assert "the app log" in body["log_tail"]
    assert (folder / "downs").exists() and sb.holder_of(project, "local") is None  # down ran, the sandbox is free


def test_test_of_a_broken_sandbox_fails_without_running_anything(repo):
    project = ctx_of(repo).project
    folder = make_sandbox(project)
    (folder / "sandbox.sh").unlink()
    body = repo.post(f"{R}/sandboxes/local/test").json()
    assert body["ok"] is False and "sandbox.sh is missing" in body["summary"]


def test_test_is_refused_while_a_job_holds_the_sandbox(repo):
    project = ctx_of(repo).project
    make_sandbox(project)
    sb.acquire(project, "local", SandboxJobRef(holder="verify job A"))
    try:
        r = repo.post(f"{R}/sandboxes/local/test")
        assert r.status_code == 409 and "in use by verify job A" in r.json()["detail"]
    finally:
        sb.release(project, "local")
    assert repo.post(f"{R}/sandboxes/nope/test").status_code == 404
