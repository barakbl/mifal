from __future__ import annotations

import logging

import pytest
from alembic import command
from alembic.config import Config
from conftest import ADMIN, PROXY, SMOKE, client, make_app
from sqlalchemy import create_engine, inspect

P = "/__mifal"


@pytest.mark.parametrize("method,path", [
    ("get", "/toggles"), ("put", "/toggles/x"), ("get", "/toggles/x/history"),
    ("get", "/testers"), ("put", "/testers"), ("get", "/whoami"),
])
def test_admin_endpoints_need_the_admin_token(api, method, path):
    kw = {"json": {}} if method == "put" else {}
    assert getattr(api, method)(P + path, **kw).status_code == 401
    assert getattr(api, method)(P + path, headers={"Authorization": "Bearer nope"}, **kw).status_code == 401
    assert getattr(api, method)(P + path, headers={"Authorization": f"Basic {ADMIN}"}, **kw).status_code == 401
    # the smoke token is not an admin token
    assert getattr(api, method)(P + path, headers={"Authorization": f"Bearer {SMOKE}"}, **kw).status_code == 401


def test_empty_admin_token_fails_closed():
    from mifal_toggles import Settings, install
    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from mifal_toggles import Base

    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    app = FastAPI()
    install(app, sessionmaker(e), Settings())
    c = client(app)
    assert c.get(P + "/toggles", headers={"Authorization": "Bearer "}).status_code == 401
    assert c.get(P + "/toggles").status_code == 401


def test_put_creates_off_by_default_and_updates(api, auth):
    r = api.put(P + "/toggles/new-ui", json={"description": "New UI"}, headers=auth)
    assert r.status_code == 200
    body = r.json()
    assert body["state"] == "off" and body["description"] == "New UI" and body["changed_by"] == "mifal"
    r = api.put(P + "/toggles/new-ui", json={"state": "testers", "ticket": 5, "pr": 6}, headers={**auth, "X-Mifal-Actor": "ann"})
    assert r.json()["state"] == "testers" and r.json()["ticket"] == 5 and r.json()["changed_by"] == "ann"
    assert r.json()["description"] == "New UI"
    assert [t["name"] for t in api.get(P + "/toggles", headers=auth).json()] == ["new-ui"]


def test_put_rejects_bad_state_and_name(api, auth):
    assert api.put(P + "/toggles/x", json={"state": "maybe"}, headers=auth).status_code == 422
    assert api.put(P + "/toggles/-bad", json={}, headers=auth).status_code == 422


def test_history_records_every_change_newest_first(api, auth):
    api.put(P + "/toggles/t", json={"state": "testers"}, headers=auth)
    api.put(P + "/toggles/t", json={"state": "on"}, headers={**auth, "X-Mifal-Actor": "bob"})
    api.put(P + "/toggles/t", json={"state": "on"}, headers=auth)  # no change: no entry
    h = api.get(P + "/toggles/t/history", headers=auth).json()
    assert [(e["from_state"], e["to_state"], e["by"]) for e in h] == [("testers", "on", "bob"), (None, "testers", "mifal")]
    assert api.get(P + "/toggles/missing/history", headers=auth).status_code == 404


def test_testers_replace_and_validate(api, auth):
    r = api.put(P + "/testers", json={"testers": [{"ip": "1.2.3.4", "label": "office"}, {"ip": "5.6.7.8"}]}, headers=auth)
    assert r.json() == [{"ip": "1.2.3.4", "label": "office"}, {"ip": "5.6.7.8", "label": ""}]
    r = api.put(P + "/testers", json={"testers": [{"ip": "5.6.7.8", "label": "x"}]}, headers=auth)
    assert r.json() == [{"ip": "5.6.7.8", "label": "x"}]
    assert api.get(P + "/testers", headers=auth).json() == r.json()
    assert api.put(P + "/testers", json={"testers": [{"ip": "not-an-ip"}]}, headers=auth).status_code == 422


def test_evaluation_rules(app_sm, auth):
    app, _ = app_sm
    c = client(app, "203.0.113.9")
    c.put(P + "/testers", json={"testers": [{"ip": "203.0.113.9"}]}, headers=auth)
    other = client(app, "198.51.100.1")
    for name, state in [("a", "off"), ("b", "testers"), ("c", "on")]:
        c.put(f"{P}/toggles/{name}", json={"state": state}, headers=auth)
    got = lambda cl, n: cl.get(f"/feature/{n}").json()["on"]  # noqa: E731
    assert [got(c, n) for n in "abc"] == [False, True, True]
    assert [got(other, n) for n in "abc"] == [False, False, True]
    assert got(c, "unknown") is False


def test_whoami_direct_and_behind_proxy(app_sm, auth):
    app, _ = app_sm
    assert client(app).get(P + "/whoami", headers=auth).json() == {"ip": "203.0.113.9"}
    via = client(app, PROXY).get(P + "/whoami", headers={**auth, "X-Forwarded-For": "198.51.100.7"})
    assert via.json() == {"ip": "198.51.100.7"}


def test_spoofed_forwarded_for_from_untrusted_peer_is_ignored(app_sm, auth):
    r = client(app_sm[0]).get(P + "/whoami", headers={**auth, "X-Forwarded-For": "1.1.1.1"})
    assert r.json() == {"ip": "203.0.113.9"}


def test_forwarded_for_takes_the_rightmost_untrusted_hop(app_sm, auth):
    h = {**auth, "X-Forwarded-For": "6.6.6.6, 198.51.100.7, 10.0.0.5"}  # 6.6.6.6 was supplied by the client
    assert client(app_sm[0], PROXY).get(P + "/whoami", headers=h).json() == {"ip": "198.51.100.7"}
    h["X-Forwarded-For"] = "not-an-ip"
    assert client(app_sm[0], PROXY).get(P + "/whoami", headers=h).json() == {"ip": PROXY}
    # a trusted peer without the header: the peer itself
    assert client(app_sm[0], PROXY).get(P + "/whoami", headers=auth).json() == {"ip": PROXY}


def test_testers_toggle_uses_the_forwarded_ip(app_sm, auth):
    app, _ = app_sm
    c = client(app, PROXY)
    c.put(P + "/testers", json={"testers": [{"ip": "198.51.100.7"}]}, headers=auth)
    c.put(P + "/toggles/t", json={"state": "testers"}, headers=auth)
    assert c.get("/feature/t", headers={"X-Forwarded-For": "198.51.100.7"}).json()["on"] is True
    assert c.get("/feature/t", headers={"X-Forwarded-For": "198.51.100.8"}).json()["on"] is False
    # the proxy itself being on the list must not let everyone in
    assert client(app, "203.0.113.9").get("/feature/t", headers={"X-Forwarded-For": "198.51.100.7"}).json()["on"] is False


def test_session_needs_smoke_token_and_a_testers_ip(app_sm, auth, caplog):
    app, _ = app_sm
    c = client(app)
    smoke = {"Authorization": f"Bearer {SMOKE}"}
    with caplog.at_level(logging.INFO, logger="mifal.toggles"):
        assert c.post(P + "/session").status_code == 401
        assert c.post(P + "/session", headers=auth).status_code == 401  # admin token does not open a session
        assert c.post(P + "/session", headers=smoke).status_code == 403  # right token, IP not allowlisted
        c.put(P + "/testers", json={"testers": [{"ip": "203.0.113.9"}]}, headers=auth)
        ok = c.post(P + "/session", headers=smoke)
        assert client(app, "198.51.100.1").post(P + "/session", headers=smoke).status_code == 403
    assert ok.status_code == 200 and ok.json()["user"] == "mifal-smoke" and ok.json()["token"]
    msgs = [r.getMessage() for r in caplog.records if r.name == "mifal.toggles"]
    assert len(msgs) == 5  # every use is logged: 4 denials and 1 grant
    assert sum("issued" in m for m in msgs) == 1
    assert all(SMOKE not in m and ADMIN not in m for m in msgs)


def test_migration_upgrade_and_downgrade(tmp_path):
    url = f"sqlite:///{tmp_path / 'svc.db'}"
    cfg = Config(str(__import__("pathlib").Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(__import__("pathlib").Path(__file__).resolve().parents[1] / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    names = set(inspect(create_engine(url)).get_table_names())
    assert {"toggles", "toggle_history", "testers"} <= names
    command.downgrade(cfg, "base")
    assert not ({"toggles", "toggle_history", "testers"} & set(inspect(create_engine(url)).get_table_names()))
    command.upgrade(cfg, "head")  # and back up again
