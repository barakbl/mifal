"""Safety net routes: start, 409 while running, survey states, approval, config written, harness child."""

from __future__ import annotations

from pathlib import Path

import pytest
from api_helpers import R, StubRuntime, app_client, stub_factory

from mifal import yamlio
from mifal.config import Project


@pytest.fixture
def stub() -> list[StubRuntime]:
    return []


@pytest.fixture
def api(project: Project, web_dist, stub):
    (project.root / "app").mkdir(exist_ok=True)
    (project.root / "app" / "api.py").write_text('@r.get("/items")\ndef items(): ...\n', encoding="utf-8")
    with app_client(project, web_dist, runtime_factory=stub_factory(stub)) as c:
        yield c


def test_start_survey_and_one_net_at_a_time(api, stub) -> None:
    r = api.post(f"{R}/net", json={"scope": "repo"})
    assert r.status_code == 200
    body = r.json()
    assert body["state"] == "ready" and body["scope"] == "repo"
    assert body["survey"]["counts"] == {"http_route": 1}
    assert any(c.startswith("create_issue") and "safety-net" in c for c in stub[0].ports.github.state.calls)
    again = api.post(f"{R}/net", json={"scope": "repo"})
    assert again.status_code == 409 and again.json()["detail"] == "net_running" and again.json()["issue"] == body["issue"]
    assert api.get(f"{R}/net/{body['issue']}").json()["state"] == "ready"
    assert [n["issue"] for n in api.get(f"{R}/net").json()] == [body["issue"]]


def test_scope_needs_paths_or_area(api) -> None:
    assert api.post(f"{R}/net", json={"scope": "paths"}).status_code == 422
    assert api.post(f"{R}/net", json={"scope": "area", "area": " "}).status_code == 422


def test_failed_survey_can_retry(api, project: Project) -> None:
    r = api.post(f"{R}/net", json={"scope": "paths", "paths": ["nowhere"]})
    assert r.json()["state"] == "failed" and r.json()["survey"]["reason"]
    issue = r.json()["issue"]
    assert api.post(f"{R}/net/{issue}/approve", json={}).status_code == 409
    # a failed net is not running: a new one may start
    assert api.post(f"{R}/net", json={"scope": "repo"}).status_code == 200


def test_approve_writes_config_and_opens_harness(api, project: Project, stub) -> None:
    cfg_path = project.config_path
    cfg_path.parent.mkdir(exist_ok=True)
    cfg_path.write_text("keep: me\n", encoding="utf-8")
    issue = api.post(f"{R}/net", json={"scope": "repo"}).json()["issue"]
    r = api.post(f"{R}/net/{issue}/approve", json={"targets": {"surface": 95, "reach": 80, "mutation": 60}, "plateau_rounds": 3, "budget_usd": 25})
    assert r.status_code == 200
    body = r.json()
    assert body["state"] == "approved" and body["harness_issue"] and body["harness_issue"] != issue
    cfg = yamlio.load(cfg_path.read_text(encoding="utf-8"))
    assert cfg["keep"] == "me"
    assert cfg["net"]["targets"] == {"surface": 95, "reach": 80, "mutation": 60}
    assert cfg["net"]["plateau_rounds"] == 3 and cfg["net"]["budget_usd"] == 25
    again = api.post(f"{R}/net/{issue}/approve", json={})
    assert again.status_code == 409 and again.json()["reason"] == "already_approved"
    assert again.json()["harness_issue"] == body["harness_issue"]


def test_approve_reuses_an_existing_harness(api, project: Project) -> None:
    h = Path(project.root) / "e2e" / "net" / "harness"
    h.mkdir(parents=True)
    (h / "harness.json").write_text("{}", encoding="utf-8")
    issue = api.post(f"{R}/net", json={"scope": "repo"}).json()["issue"]
    body = api.post(f"{R}/net/{issue}/approve", json={}).json()
    assert body["state"] == "approved" and body["harness_issue"] is None


def test_bad_targets_are_refused(api) -> None:
    issue = api.post(f"{R}/net", json={"scope": "repo"}).json()["issue"]
    assert api.post(f"{R}/net/{issue}/approve", json={"targets": {"reach": 120}}).status_code == 422
    assert api.post(f"{R}/net/{issue}/approve", json={"budget_usd": 0}).status_code == 422


def test_unknown_net_is_404(api) -> None:
    assert api.get(f"{R}/net/999").status_code == 404


def test_interrupted_survey_fails_and_retries(api, project: Project) -> None:
    issue = api.post(f"{R}/net", json={"scope": "repo"}).json()["issue"]
    path = project.mifal_dir / "net" / f"{issue}.json"
    path.write_text(path.read_text(encoding="utf-8").replace('"state": "ready"', '"state": "surveying"'), encoding="utf-8")
    got = api.get(f"{R}/net/{issue}").json()  # no live job: it is failed, not running forever
    assert got["state"] == "failed" and "interrupted" in got["survey"]["reason"]
    assert api.post(f"{R}/net/{issue}/survey/retry").json()["state"] == "ready"
    assert api.post(f"{R}/net/{issue}/survey/retry").status_code == 409


def test_close_frees_the_repo_for_a_new_net(api) -> None:
    issue = api.post(f"{R}/net", json={"scope": "repo"}).json()["issue"]
    assert api.post(f"{R}/net", json={"scope": "repo"}).status_code == 409
    assert api.post(f"{R}/net/{issue}/close").json()["state"] == "closed"
    assert api.post(f"{R}/net/{issue}/close").status_code == 409
    assert api.post(f"{R}/net", json={"scope": "repo"}).status_code == 200


def test_harness_ticket_is_a_sub_issue_and_approve_is_not_repeated(api, stub) -> None:
    issue = api.post(f"{R}/net", json={"scope": "repo"}).json()["issue"]
    harness = api.post(f"{R}/net/{issue}/approve", json={}).json()["harness_issue"]
    assert f"add_sub_issue {issue} {harness}" in stub[0].ports.github.state.calls
    assert api.post(f"{R}/net/{issue}/approve", json={}).status_code == 409


def test_unreadable_record(api, project: Project) -> None:
    issue = api.post(f"{R}/net", json={"scope": "repo"}).json()["issue"]
    (project.mifal_dir / "net" / f"{issue}.json").write_text("{nope", encoding="utf-8")
    assert api.get(f"{R}/net/{issue}").status_code == 500


def test_loop_routes_tick_files_children_and_decides_findings(api, project: Project, stub) -> None:
    issue = api.post(f"{R}/net", json={"scope": "repo"}).json()["issue"]
    assert api.post(f"{R}/net/{issue}/loop/tick").json()["reason"] == "not_approved"
    harness = api.post(f"{R}/net/{issue}/approve", json={}).json()["harness_issue"]
    body = api.post(f"{R}/net/{issue}/loop/tick").json()
    assert body["stop"]["state"] == "building_harness" and body["children"][0]["issue"] == harness
    assert api.get(f"{R}/net/{issue}/loop").json()["children"][0]["kind"] == "harness"
    assert api.post(f"{R}/net/{issue}/loop/bugs/nope/ticket").status_code == 404
    assert api.post(f"{R}/net/{issue}/loop/dead-code/nope/confirm").status_code == 404
    assert api.post(f"{R}/net/{issue}/loop/dead-code/nope/maybe").status_code == 422


def test_surface_and_add_check_routes(api) -> None:
    issue = api.post(f"{R}/net", json={"scope": "repo"}).json()["issue"]
    assert api.get(f"{R}/net/{issue}/surface").json()["reason"] == "not_approved"
    assert api.post(f"{R}/net/{issue}/loop/add-check").json()["reason"] == "not_approved"
    assert api.get(f"{R}/net/999/surface").status_code == 404
    api.post(f"{R}/net/{issue}/approve", json={})
    items = api.get(f"{R}/net/{issue}/surface").json()["items"]
    assert [i["id"] for i in items] == ["http_route:/items"] and items[0]["status"] == "missing"
    first = api.post(f"{R}/net/{issue}/loop/add-check").json()["check_step"]
    assert first is not None and api.post(f"{R}/net/{issue}/loop/add-check").json()["check_step"] == first


def test_pause_go_on_and_settings_routes(api, project: Project) -> None:
    issue = api.post(f"{R}/net", json={"scope": "repo"}).json()["issue"]
    assert api.post(f"{R}/net/{issue}/loop/pause").json()["reason"] == "not_approved"  # a survey is not a net that runs
    assert api.post(f"{R}/net/999/loop/pause").status_code == 404
    api.post(f"{R}/net/{issue}/approve", json={})
    paused = api.post(f"{R}/net/{issue}/loop/pause").json()
    assert paused["user_paused"] is True and paused["paused_reason"] == "user" and "Go on" in paused["next_step"]
    assert api.post(f"{R}/net/{issue}/loop/tick").json()["user_paused"] is True  # a tick does not undo it
    resumed = api.post(f"{R}/net/{issue}/loop/resume").json()
    assert resumed["user_paused"] is False and resumed["paused_reason"] is None
    (project.root / "server").mkdir(exist_ok=True)
    ok = api.put(f"{R}/net/{issue}/settings", json={"check_folders": ["server/", " "]})
    assert ok.status_code == 200 and ok.json()["check_folders"] == ["server"]
    assert api.get(f"{R}/net/{issue}").json()["check_folders"] == ["server"]
    assert api.put(f"{R}/net/{issue}/settings", json={"check_folders": ["../x"]}).status_code == 422
    assert api.put(f"{R}/net/{issue}/settings", json={"check_folders": ["/etc"]}).status_code == 422
    assert api.put(f"{R}/net/{issue}/settings", json={"check_folders": ["nowhere"]}).json()["reason"] == "no_such_folder"
    assert api.put(f"{R}/net/{issue}/settings", json={"check_folders": []}).json()["check_folders"] == []  # the whole repo
    assert api.put(f"{R}/net/999/settings", json={"check_folders": []}).status_code == 404
    api.post(f"{R}/net/{issue}/close")
    assert api.put(f"{R}/net/{issue}/settings", json={"check_folders": []}).status_code == 409


def test_approve_takes_the_check_folders(api, project: Project) -> None:
    (project.root / "server").mkdir(exist_ok=True)
    issue = api.post(f"{R}/net", json={"scope": "repo"}).json()["issue"]
    assert api.post(f"{R}/net/{issue}/approve", json={"check_folders": ["server"]}).json()["check_folders"] == ["server"]
