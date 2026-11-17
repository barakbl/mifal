from __future__ import annotations

from fastapi.testclient import TestClient

from mifal.app import create_app, find_web_dist


def test_root_serves_index(client):
    r = client.get("/")
    assert r.status_code == 200 and "SPA" in r.text


def test_spa_fallback_for_client_routes(client):
    for path in ("/f/default", "/f/some/deep/route", "/anything"):
        r = client.get(path)
        assert r.status_code == 200 and "SPA" in r.text


def test_static_asset_served(client):
    r = client.get("/assets/app.js")
    assert r.status_code == 200 and "console.log" in r.text


def test_missing_asset_is_404(client):
    assert client.get("/assets/missing.js").status_code == 404


def test_api_not_swallowed_by_spa(client):
    r = client.get("/api/nope")
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")
    assert client.get("/api/health").json()["ok"] is True


def test_static_traversal_blocked(client, web_dist):
    (web_dist.parent / "secret.txt").write_text("SECRET")
    r = client.get("/..%2Fsecret.txt")
    assert "SECRET" not in r.text


def test_friendly_html_without_ui(project, tmp_path, monkeypatch):
    monkeypatch.setenv("MIFAL_WEB_DIST", str(tmp_path / "nowhere"))
    app = create_app(project.root)
    app.state.web_dist = None  # repo web/dist may exist on dev machines
    with TestClient(app) as c:
        r = c.get("/")
        assert r.status_code == 200 and "text/html" in r.headers["content-type"]
        assert "no built UI" in r.text
        assert c.get("/f/x").status_code == 200
        assert c.get("/api/health").status_code == 200


def test_web_dist_lookup_order(project, tmp_path, monkeypatch):
    env_dist = tmp_path / "envdist"
    env_dist.mkdir()
    (env_dist / "index.html").write_text("env")
    monkeypatch.setenv("MIFAL_WEB_DIST", str(env_dist))
    assert find_web_dist(project) == env_dist.resolve()
    core = project.core_web_dir
    core.mkdir(parents=True)
    (core / "index.html").write_text("core")
    assert find_web_dist(project) == core.resolve()
    (core / "index.html").unlink()
    monkeypatch.delenv("MIFAL_WEB_DIST")
    found = find_web_dist(project)
    assert found is None or found.name == "dist"
