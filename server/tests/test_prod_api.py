"""The /prod routes (docs/prod.md)."""

from __future__ import annotations

from pathlib import Path

from api_helpers import R, ctx_of
from prod_helpers import TOKEN, set_mode, setup_prod

from mifal.config import Project


def test_status_none_without_setup(client):
    body = client.get(f"{R}/prod").json()
    assert body["prod"] == "none" and body["setup_steps"] and body["current"] is None


def test_status_dry_run_restore(client, project: Project, tmp_path: Path):
    state = setup_prod(ctx_of(client).project, tmp_path / "st", env_allow=["PROD_ADMIN_TOKEN"])
    assert client.post(f"{R}/prod/dry-run", json={"sha": "b" * 40}).status_code == 200  # nothing deployed yet: fine
    r = client.post(f"{R}/prod/dry-run", json={"sha": "c" * 40})
    body = r.json()
    assert body["result"]["status"] == "ok" and body["entry"]["action"] == "dry_run"
    st = client.get(f"{R}/prod").json()
    assert st["prod"] == "configured" and st["url"] == "https://prod.example"
    assert st["current"]["status"] == "failed"  # nothing deployed
    assert len(client.get(f"{R}/prod/history").json()) == 2 and len(st["history"]) == 2
    assert (state / "log").exists()

    bad = client.post(f"{R}/prod/restore", json={"release": "r1", "confirm": "nope"})
    assert bad.status_code == 422
    ok = client.post(f"{R}/prod/restore", json={"release": "r1", "confirm": "r1"})
    assert ok.status_code == 200 and ok.json()["entry"]["action"] == "restore"


def test_bad_input_rejected(client, tmp_path: Path):
    setup_prod(ctx_of(client).project, tmp_path / "st")
    for sha in ("--dry-run", "zz", "a;b", ""):
        assert client.post(f"{R}/prod/dry-run", json={"sha": sha}).status_code == 422
    for rel in ("--force", "a b", "../x"):
        assert client.post(f"{R}/prod/restore", json={"release": rel, "confirm": rel}).status_code == 422


def test_missing_setup_actions_422(client):
    assert client.post(f"{R}/prod/dry-run", json={"sha": "a" * 40}).status_code == 422
    assert client.post(f"{R}/prod/restore", json={"release": "r1", "confirm": "r1"}).status_code == 422


def test_api_redacts_token(client, tmp_path: Path):
    project = ctx_of(client).project
    state = setup_prod(project, tmp_path / "st", env_allow=["PROD_ADMIN_TOKEN"])
    (project.root / ".env").write_text(f"PROD_ADMIN_TOKEN={TOKEN}\n")
    set_mode(state, "leak")
    r = client.post(f"{R}/prod/dry-run", json={"sha": "a" * 40})
    assert r.status_code == 200 and TOKEN not in r.text
    assert TOKEN not in client.get(f"{R}/prod").text and TOKEN not in client.get(f"{R}/prod/history").text
