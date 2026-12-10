"""Issue #638: the ssh endpoints under `/api/repos/{repo}/sandboxes/ssh/` (fake ssh host, scratch HOME)."""

from __future__ import annotations

from pathlib import Path

import pytest
from api_helpers import R, app_client
from cli_helpers import make_git_repo
from ssh_helpers import fake_ssh, free_port  # noqa: F401 - fake_ssh is a fixture

from mifal.config import load_project


@pytest.fixture
def repo(tmp_path: Path, web_dist: Path, fake_ssh):
    project = load_project(make_git_repo(tmp_path / "repo"))
    with app_client(project, web_dist) as c:
        yield c


def body(**kw) -> dict:
    return {"host": "fakehost", "remote_dir": "~/sb/app", "remote_port": free_port(), "ship": "git", **kw}


def test_access_endpoint(repo, fake_ssh):
    res = repo.post(f"{R}/sandboxes/ssh/access", json={"host": "fakehost"})
    assert res.status_code == 200 and res.json()["ok"] is True
    fake_ssh.fail("Permission denied (publickey).")
    denied = repo.post(f"{R}/sandboxes/ssh/access", json={"host": "fakehost"}).json()
    assert denied["ok"] is False and "ssh-add" in denied["hint"]


def test_bodies_with_option_injection_are_422(repo):
    assert repo.post(f"{R}/sandboxes/ssh/access", json={"host": "-oProxyCommand=x"}).status_code == 422
    assert repo.post(f"{R}/sandboxes/ssh/access", json={"host": "h", "user": "a b"}).status_code == 422


def test_prerequisites_endpoint(repo, fake_ssh):
    res = repo.post(f"{R}/sandboxes/ssh/prerequisites", json=body()).json()
    assert res["ok"] is True and {i["id"] for i in res["items"]} == {"git", "port", "writable", "disk"}
    assert list(fake_ssh.root.rglob("*")) == []
    assert repo.post(f"{R}/sandboxes/ssh/prerequisites", json={"host": "fakehost"}).status_code == 422


def test_config_block_preview_then_write_needs_confirm(repo, fake_ssh):
    spec = {"host": "stage", "hostname": "10.0.0.5", "user": "deploy"}
    shown = repo.post(f"{R}/sandboxes/ssh/config-block", json=spec).json()
    assert shown["block"].startswith("Host stage\n") and shown["exists"] is False
    assert not Path(shown["path"]).exists()
    refused = repo.post(f"{R}/sandboxes/ssh/config-block/write", json=spec)
    assert refused.status_code == 422 and not Path(shown["path"]).exists()
    refused = repo.post(f"{R}/sandboxes/ssh/config-block/write", json={**spec, "confirm": False})
    assert refused.status_code == 422
    done = repo.post(f"{R}/sandboxes/ssh/config-block/write", json={**spec, "confirm": True})
    assert done.status_code == 200 and "HostName 10.0.0.5" in Path(shown["path"]).read_text()
    again = repo.post(f"{R}/sandboxes/ssh/config-block/write", json={**spec, "confirm": True})
    assert again.status_code == 409 and again.json()["reason"] == "exists"
    assert repo.post(f"{R}/sandboxes/ssh/config-block", json=spec).json()["exists"] is True


def test_a_pattern_alias_is_422(repo):
    assert repo.post(f"{R}/sandboxes/ssh/config-block", json={"host": "*"}).status_code == 422
