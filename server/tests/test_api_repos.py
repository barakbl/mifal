"""Phase 3 registry + global endpoints: repos, fs helpers, last repo, global settings, events, isolation."""

from __future__ import annotations

import asyncio
import shutil
import subprocess

import pytest
from api_helpers import (
    R,
    add_issue,
    add_repo_dir,
    app_client,
    ctx_of,
    stub_factory,
    write_run,
)
from conftest import minimal_graph, wf_body


@pytest.fixture
def api(project, web_dist):
    with app_client(project, web_dist, runtime_factory=stub_factory()) as c:
        yield c


@pytest.fixture
def two(api, tmp_path):
    """The `test` repo plus a second registered repo `other` (fake GitHub slug acme/other)."""
    add_repo_dir(api, tmp_path / "other", "other", github="acme/other")
    return api


# -- registry ---------------------------------------------------------------------------------------


def test_list_and_get_repo(api, project):
    body = api.get("/api/repos").json()
    assert [r["id"] for r in body["repos"]] == ["test"]
    repo = body["repos"][0]
    assert repo["state"] == "ok" and repo["path"] == str(project.root.resolve())
    # no origin remote: `github` falls back to the repo the engine resolved (the stub's fake GitHub)
    assert repo["github"] == "acme/widgets"
    assert body["last_repo"] is None
    assert api.get("/api/repos/test").json()["id"] == "test"


def test_add_repo(api, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    r = api.post("/api/repos", json={"path": str(other), "id": "other", "name": "Other one", "explore": False})
    assert r.status_code == 201
    body = r.json()
    assert body["repo"]["id"] == "other" and body["repo"]["name"] == "Other one" and body["explore_run"] is None
    assert [x["id"] for x in api.get("/api/repos").json()["repos"]] == ["test", "other"]
    assert (other / ".mifal" / "agents").is_dir()
    assert api.get("/api/repos/other/workflows").status_code == 200


def test_add_repo_errors(two, project, tmp_path):
    dup = two.post("/api/repos", json={"path": str(project.root), "explore": False})
    assert dup.status_code == 409 and dup.json()["reason"] == "path" and dup.json()["repo_id"] == "test"
    plain = tmp_path / "plain"
    plain.mkdir()
    r = two.post("/api/repos", json={"path": str(plain), "explore": False})
    assert r.status_code == 422 and r.json()["detail"]
    r = two.post("/api/repos", json={"path": str(tmp_path / "nowhere"), "explore": False})
    assert r.status_code == 422
    fresh = tmp_path / "fresh"
    subprocess.run(["git", "init", "-q", str(fresh)], check=True)
    r = two.post("/api/repos", json={"path": str(fresh), "id": "other", "explore": False})
    assert r.status_code == 409 and r.json()["reason"] == "id"
    assert two.post("/api/repos", json={"path": str(fresh), "id": "Bad_Id"}).status_code == 422


def test_add_repo_same_github_conflicts(two, tmp_path):
    clone = tmp_path / "clone"
    subprocess.run(["git", "init", "-q", str(clone)], check=True)
    subprocess.run(["git", "-C", str(clone), "remote", "add", "origin", "git@github.com:Acme/Other.git"], check=True)
    r = two.post("/api/repos", json={"path": str(clone), "explore": False})
    assert r.status_code == 409 and r.json()["reason"] == "github" and r.json()["repo_id"] == "other"


def test_update_and_remove_repo(two):
    r = two.patch("/api/repos/other", json={"name": "Renamed"})
    assert r.status_code == 200 and r.json()["name"] == "Renamed"
    r = two.patch("/api/repos/other", json={"id": "second"})
    assert r.status_code == 200 and r.json()["id"] == "second"
    assert two.get("/api/repos/other").status_code == 404
    assert two.patch("/api/repos/second", json={"id": "test"}).status_code == 409
    assert two.patch("/api/repos/second", json={"position": 0}).json()["position"] == 0
    assert [x["id"] for x in two.get("/api/repos").json()["repos"]] == ["second", "test"]
    assert two.delete("/api/repos/second").status_code == 204
    assert two.get("/api/repos/second").status_code == 404
    assert [x["id"] for x in two.get("/api/repos").json()["repos"]] == ["test"]


def test_unknown_repo_is_404_everywhere(api):
    for method, path in [("get", "/api/repos/nope"), ("get", "/api/repos/nope/workflows/default/board"),
                         ("get", "/api/repos/nope/workflows"), ("delete", "/api/repos/nope"),
                         ("get", "/api/repos/nope/settings")]:
        r = getattr(api, method)(path)
        assert r.status_code == 404 and "nope" in r.json()["detail"], path
    assert api.patch("/api/repos/nope", json={"name": "x"}).status_code == 404


def test_missing_repo_is_409_but_registry_still_works(two, tmp_path):
    shutil.rmtree(tmp_path / "other")
    two.portal.call(two.app.state.hub.check_health)
    r = two.get("/api/repos/other/workflows")
    assert r.status_code == 409 and r.json()["reason"] == "repo_missing" and r.json()["detail"]
    summary = two.get("/api/repos/other").json()
    assert summary["state"] in ("missing", "not_git") and summary["state_detail"]
    assert {x["id"]: x["state"] for x in two.get("/api/repos").json()["repos"]}["test"] == "ok"
    assert two.get(f"{R}/workflows").status_code == 200  # the other repo is unaffected
    assert two.delete("/api/repos/other").status_code == 204


def test_last_repo(api):
    assert api.put("/api/last-repo", json={"id": "test"}).status_code == 204
    assert api.get("/api/repos").json()["last_repo"] == "test"
    assert api.put("/api/last-repo", json={"id": "Not Valid"}).status_code == 422


# -- fs ----------------------------------------------------------------------------------------------


def test_fs_complete(api, tmp_path):
    base = tmp_path / "fs"
    for name in ("alpha", "alpine", "beta", ".hidden"):
        (base / name).mkdir(parents=True)
    (base / "file.txt").write_text("x")
    subprocess.run(["git", "init", "-q", str(base / "beta")], check=True)

    def names(prefix: str) -> list[str]:
        r = api.get("/api/fs/complete", params={"prefix": prefix})
        assert r.status_code == 200 and r.json()["prefix"] == prefix
        return [e["name"] for e in r.json()["entries"]]

    assert names(f"{base}/al") == ["alpha", "alpine"]
    assert names(f"{base}/") == ["beta", "alpha", "alpine"]  # git repos first, then by name; no dot-dirs, no files
    assert names(f"{base}/.h") == [".hidden"]
    assert names(f"{base}/AL") == ["alpha", "alpine"]
    assert names(f"{base}/zzz") == []
    assert names(str(tmp_path / "nowhere") + "/") == []
    entries = api.get("/api/fs/complete", params={"prefix": f"{base}/b"}).json()["entries"]
    assert entries[0]["is_git"] is True and entries[0]["path"] == str((base / "beta").resolve())
    assert api.get("/api/fs/complete", params={"prefix": "~/"}).status_code == 200


def test_fs_inspect(two, project, tmp_path):
    other = tmp_path / "other"
    body = two.get("/api/fs/inspect", params={"path": str(other)}).json()
    assert body["exists"] and body["is_dir"] and body["is_git"] and body["github"] == "acme/other"
    assert body["conflict"] == {"kind": "path", "repo_id": "other"} and body["suggested_id"]

    fresh = tmp_path / "fresh-repo"
    subprocess.run(["git", "init", "-q", str(fresh)], check=True)
    body = two.get("/api/fs/inspect", params={"path": str(fresh)}).json()
    assert body["is_git"] and body["conflict"] is None and body["error"] is None
    assert body["suggested_id"] == "fresh-repo" and body["has_mifal"] is False

    sub = fresh / "sub"
    sub.mkdir()
    body = two.get("/api/fs/inspect", params={"path": str(sub)}).json()
    assert body["git_root"] == str(fresh.resolve()) and body["error"]

    plain = tmp_path / "plain"
    plain.mkdir()
    assert two.get("/api/fs/inspect", params={"path": str(plain)}).json()["error"]
    gone = two.get("/api/fs/inspect", params={"path": str(tmp_path / "gone")}).json()
    assert gone["exists"] is False and gone["error"]
    assert two.get("/api/fs/inspect").status_code == 422


# -- global settings, doctor, events ----------------------------------------------------------------


def test_global_settings_roundtrip_and_events(two):
    got = two.get("/api/settings").json()
    assert got["max_concurrent_total"] == 2 and got["max_concurrent_checks"] == 2 and got["poll_interval_s"] == 30 and got["port"] == 4995
    q = two.app.state.hub.bus.subscribe()
    r = two.put("/api/settings", json={**got, "max_concurrent_total": 7, "poll_interval_s": 60})
    assert r.status_code == 200 and r.json()["max_concurrent_total"] == 7
    assert two.get("/api/settings").json()["poll_interval_s"] == 60
    events = []
    while not q.empty():
        events.append(q.get_nowait())
    assert {(e["type"], e.get("repo")) for e in events} >= {("runtime", "test"), ("runtime", "other"), ("repos", None)}
    # repos inherit the new global value
    assert two.get(f"{R}/settings").json()["effective"]["poll_interval_s"] == 60
    assert two.put("/api/settings", json={**got, "max_concurrent_total": 0}).status_code == 422


def test_tests_in_ci_is_refused_without_a_workflow_that_runs_the_tests(api, project):
    from test_merge_tests_default import add_lint_workflow, add_test_workflow

    r = api.put("/api/repos/test/settings", json={"tests_in": "ci"})
    assert r.status_code == 422 and "tests_in=ci" in r.json()["detail"]
    assert api.get("/api/repos/test/settings").json()["overrides"]["tests_in"] is None
    add_lint_workflow(project)
    assert api.put("/api/repos/test/settings", json={"tests_in": "ci"}).status_code == 422
    add_test_workflow(project)
    ok = api.put("/api/repos/test/settings", json={"tests_in": "ci"})
    assert ok.status_code == 200 and ok.json()["overrides"]["tests_in"] == "ci"


def test_saving_an_already_ci_value_is_not_blocked_when_the_workflow_is_gone(api, project):
    from mifal.schemas import RepoSettings
    from mifal.settings import save_repo_settings

    save_repo_settings(project, RepoSettings(tests_in="ci"))
    r = api.put("/api/repos/test/settings", json={"tests_in": "ci", "max_concurrent": 2})
    assert r.status_code == 200


def test_repo_settings_view_and_overrides(two):
    two.put("/api/settings", json={**two.get("/api/settings").json(), "default_model": "claude-opus-4-1"})
    view = two.get(f"{R}/settings").json()
    assert view["overrides"]["default_model"] is None and view["effective"]["default_model"] == "claude-opus-4-1"
    r = two.put(f"{R}/settings", json={"default_model": "claude-haiku-4-5", "max_concurrent": 2})
    assert r.json()["effective"]["default_model"] == "claude-haiku-4-5" and r.json()["effective"]["max_concurrent"] == 2
    other = two.get("/api/repos/other/settings").json()
    assert other["overrides"]["default_model"] is None and other["effective"]["default_model"] == "claude-opus-4-1"
    cleared = two.put(f"{R}/settings", json={"default_model": None, "max_concurrent": None}).json()
    assert cleared["overrides"]["default_model"] is None and cleared["effective"]["max_concurrent"] == 1


def test_idle_poll_interval_is_a_validated_repo_setting(two):
    assert two.get(f"{R}/settings").json()["effective"]["idle_poll_interval_s"] == 180
    for ok in (5, 3600):
        r = two.put(f"{R}/settings", json={"idle_poll_interval_s": ok})
        assert r.status_code == 200 and r.json()["effective"]["idle_poll_interval_s"] == ok
    for bad in (4, 3601):
        assert two.put(f"{R}/settings", json={"idle_poll_interval_s": bad}).status_code == 422
    cleared = two.put(f"{R}/settings", json={"idle_poll_interval_s": None}).json()
    assert cleared["effective"]["idle_poll_interval_s"] == 180


def test_machine_doctor_is_global(api, monkeypatch):
    monkeypatch.setenv("MIFAL_FAKE", "1")
    body = api.get("/api/doctor").json()
    assert {c["id"] for c in body["checks"]} == {"git", "gh", "gh_auth", "github_transport", "sdk", "claude_auth", "agent_shell"}


def test_scoped_events_carry_repo(two):
    q = two.app.state.hub.bus.subscribe()
    ctx_of(two, "other").bus.board()
    ctx_of(two).bus.run("5", 1)
    two.portal.call(asyncio.sleep, 0.1)  # publishes from this thread are delivered on the server loop
    assert q.get_nowait() == {"type": "board", "workflow": None, "repo": "other"}
    assert q.get_nowait() == {"type": "run", "ticket": "5", "seq": 1, "repo": "test"}
    two.put(f"{R}/settings", json={"max_concurrent": 2})
    two.portal.call(asyncio.sleep, 0.1)
    assert q.get_nowait() == {"type": "runtime", "repo": "test"}


# -- isolation ---------------------------------------------------------------------------------------


def test_two_repos_are_isolated(two):
    assert two.post(f"{R}/workflows", json=wf_body("only-a")).status_code == 201
    assert two.put(f"{R}/workflows/only-a/draft", json=minimal_graph()).status_code == 200
    names_a = {f["meta"]["id"] for f in two.get(f"{R}/workflows").json()}
    names_b = {f["meta"]["id"] for f in two.get("/api/repos/other/workflows").json()}
    assert "only-a" in names_a and "only-a" not in names_b
    assert two.get("/api/repos/other/workflows/only-a").status_code == 404
    assert two.post("/api/repos/other/workflows", json=wf_body("only-a")).status_code == 201  # no clash

    ctx_a, ctx_b = ctx_of(two), ctx_of(two, "other")
    (ctx_a.project.agents_dir / "agent-a-only.md").write_text("---\nname: A only\n---\nbody")
    assert any(a["file"] == "agent-a-only.md" for a in two.get(f"{R}/agents").json())
    assert not any(a["file"] == "agent-a-only.md" for a in two.get("/api/repos/other/agents").json())

    add_issue(ctx_a.engine, 1)
    write_run(ctx_a.project, ctx_a.engine, "1", 1, status="succeeded")
    assert [r["ticket"] for r in two.get(f"{R}/runs").json()] == ["1"]
    assert two.get("/api/repos/other/runs").json() == []
    assert two.get(f"{R}/runs/1/1").status_code == 200
    assert two.get("/api/repos/other/runs/1/1").status_code == 404
    assert ctx_a.engine is not ctx_b.engine


def test_runtime_disabled_hub_answers_503(project, web_dist):
    with app_client(project, web_dist, start_runtime=False) as c:
        assert c.get(f"{R}/workflows/default/board").status_code == 503
        assert c.get("/api/repos").json()["repos"][0]["id"] == "test"


def test_repos_listing_from_the_second_request_runs_no_brain_git(api, tmp_path, brain_dir, monkeypatch):
    from mifal.brain import Vault

    for i in range(4):
        add_repo_dir(api, tmp_path / f"extra{i}", f"extra{i}", github=f"acme/extra{i}")
    Vault(brain_dir).ensure()
    assert len(api.get("/api/repos").json()["repos"]) == 5
    calls: list[tuple] = []
    real = Vault.git
    monkeypatch.setattr(Vault, "git", lambda self, *a, **kw: (calls.append(a), real(self, *a, **kw))[1])
    assert len(api.get("/api/repos").json()["repos"]) == 5
    assert calls == []
