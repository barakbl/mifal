"""The fact check routes (#1216): list, one with its history, create, run again, the busy answer and the toggle."""

from __future__ import annotations

import subprocess

import pytest
from api_helpers import R, ctx_of

from mifal import challenges as ch
from mifal import fact_checks as fc
from mifal import features
from mifal.home import Home, home_dir

F = f"{R}/fact-checks"


@pytest.fixture(autouse=True)
def isolation(monkeypatch):
    """Where this system has no sandbox these tests run the scripts as they are: the isolation has its own tests
    (test_fact_check_sandbox.py)."""
    from mifal import fact_check_sandbox as sbx

    if not sbx.check().ok:
        monkeypatch.setattr(sbx, "check", lambda **_k: sbx.Status(True, "fake", "", None, sbx.Isolation("fake", "")))
        monkeypatch.setattr(sbx, "wrap", lambda _iso, argv, *_a, **_k: list(argv))


@pytest.fixture
def on(client, monkeypatch):
    monkeypatch.setattr(fc, "resolve_base", lambda _project, _gh: "main")  # the fixture repo's branch, whatever the fake GitHub says
    features.set_feature(Home(home_dir()), ch.TOGGLE, "on", by="test")
    root = ctx_of(client).project.root
    bare = root.parent / "origin.git"

    def git(*args: str, cwd=root) -> None:
        subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)

    git("init")
    git("symbolic-ref", "HEAD", "refs/heads/main")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "Test")
    (root / "README.md").write_text("# demo\n")
    (root / ".gitignore").write_text(".mifal/\n")
    git("add", "-A")
    git("commit", "-m", "init")
    git("clone", "--bare", str(root), str(bare), cwd=root.parent)
    git("remote", "add", "origin", str(bare))
    git("fetch", "origin")


def body(**kw) -> dict:
    return {"subject_kind": "note", "subject": "repos/a/b/n", "script": "echo hello", "expect_contains": "hello", **kw}


def test_create_runs_it_and_shows_the_history(client, on):
    r = client.post(F, json=body())
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["last_result"] == "holds", got["history"]
    assert len(got["history"]) == 1 and got["author"] == "owner"
    assert [c["id"] for c in client.get(F).json()] == [got["id"]]
    assert client.get(F, params={"subject": "other"}).json() == []
    assert client.get(f"{F}/{got['id']}").json()["history"][0]["result"] == "holds"


def test_run_again(client, on):
    cid = client.post(F, json=body()).json()["id"]
    again = client.post(f"{F}/{cid}/run")
    assert again.status_code == 200 and again.json()["last_result"] == "holds", again.json()["history"]
    assert len(again.json()["history"]) == 2
    missing = client.post(f"{F}/999/run")
    assert missing.status_code == 404 and "next:" in missing.json()["detail"]


def test_busy_answers_409(client, on):
    cid = client.post(F, json=body()).json()["id"]
    assert fc._LOCK.acquire(blocking=False)
    try:
        r = client.post(f"{F}/{cid}/run")
    finally:
        fc._LOCK.release()
    assert r.status_code == 409 and "next:" in r.json()["detail"]


def test_validation(client, on):
    r = client.post(F, json=body(timeout_s=61))
    assert r.status_code == 422 and r.json()["detail"].startswith("error: ")
    assert client.post(F, json=body(files=["../x"])).status_code == 422
    assert client.post(F, json=body(subject_kind="challenge", subject="77")).status_code == 404
    assert client.get(f"{F}/999").status_code == 404


@pytest.mark.parametrize("method,path", [("get", ""), ("post", ""), ("get", "/1"), ("post", "/1/run")])
def test_every_route_is_404_feature_off_when_the_toggle_is_off(client, method, path):
    r = getattr(client, method)(F + path, **({"json": body()} if method == "post" and not path else {}))
    assert r.status_code == 404 and r.json()["reason"] == "feature_off" and "next:" in r.json()["detail"]
