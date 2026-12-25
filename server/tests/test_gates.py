"""The owner gates (docs/security.md): every writing route is on exactly one list, and the routes that need the owner
answer 401 without the key and with a wrong one, and let the right one through."""

from __future__ import annotations

import re
import warnings
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from mifal import owner_key
from mifal.api import gates
from mifal.app import create_app

SAFE = {"get", "head", "options"}


@pytest.fixture
def key_on(monkeypatch):
    monkeypatch.delenv(owner_key.OFF_ENV, raising=False)


@pytest.fixture
def app(key_on, web_dist):
    return create_app(web_dist=web_dist, start_runtime=False, background=False)


def _writing_routes(app) -> set[str]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # duplicate operation id of the catch-all
        paths = app.openapi()["paths"]
    return {f"{m.upper()} {p}" for p, ops in paths.items() for m in ops if m not in SAFE}


def _fill(template: str) -> str:
    return re.sub(r"\{[^}]+\}", "1", template)


def test_every_writing_route_is_on_exactly_one_list(app):
    routes = _writing_routes(app)
    assert not gates.OWNER & gates.AGENT, "a route on both lists"
    unlisted = sorted(routes - gates.OWNER - gates.AGENT)
    assert not unlisted, f"put these on OWNER or AGENT in api/gates.py: {unlisted}"
    stale = sorted((gates.OWNER | gates.AGENT) - routes)
    assert not stale, f"these are on a list but no longer exist: {stale}"


def test_an_unlisted_route_counts_as_owner():
    assert gates.needs_owner("POST /api/something/new")
    assert not gates.needs_owner("POST /api/features/seen")


def test_owner_routes_answer_401_without_a_key_and_with_a_wrong_one(app):
    with TestClient(app) as c:
        for key in sorted(gates.OWNER):
            method, template = key.split(" ", 1)
            url = _fill(template)
            r = c.request(method, url, json={})
            assert (r.status_code, r.json().get("reason")) == (401, "owner_key_needed"), key
            bad = owner_key.sign_request("0" * 64, method, url, b"{}")
            r = c.request(method, url, content=b"{}", headers={"x-mifal-signature": bad, "content-type": "application/json"})
            assert (r.status_code, r.json().get("reason")) == (401, "owner_key_wrong"), key


def _request(app, key: str, headers: dict[str, str], body: bytes) -> Request:
    method, template = key.split(" ", 1)
    path = _fill(template)
    scope = {
        "type": "http", "method": method, "path": path, "raw_path": path.encode(), "query_string": b"",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()], "app": app,
        "route": SimpleNamespace(path_format=template, path=template),
    }
    sent = False

    async def receive():
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(scope, receive)


@pytest.mark.anyio
@pytest.mark.parametrize("anyio_backend", ["asyncio"])
async def test_owner_routes_let_the_right_key_through(app, anyio_backend):
    owner = app.state.owner
    for key in sorted(gates.OWNER):
        method, template = key.split(" ", 1)
        sig = owner_key.sign_request(owner.key, method, _fill(template), b"{}")
        await gates.owner_gate(_request(app, key, {"x-mifal-signature": sig}, b"{}"))
        # the same signature a second time is refused (a nonce counts once)
        with pytest.raises(Exception) as exc:
            await gates.owner_gate(_request(app, key, {"x-mifal-signature": sig}, b"{}"))
        assert getattr(exc.value, "status", None) == 401, key


def test_agent_routes_need_no_key(app):
    with TestClient(app) as c:
        assert c.put("/api/last-repo", json={"repo": "nope"}).status_code != 401
        assert c.post("/api/features/seen", json={}).status_code != 401


def test_a_call_from_an_agent_is_refused_on_an_owner_route(app):
    with TestClient(app) as c:
        r = c.post("/api/repos/x/issues/1/move", json={"to": "ready"}, headers={"x-mifal-agent": "1"})
        assert (r.status_code, r.json()["reason"]) == (403, "agent_refused")


def test_reading_needs_no_key(app):
    with TestClient(app) as c:
        assert c.get("/api/health").status_code == 200
        assert c.get("/api/owner").json()["state"] == "not_connected"


def test_the_key_can_be_turned_off(monkeypatch, web_dist):
    monkeypatch.setenv(owner_key.OFF_ENV, "off")
    with TestClient(create_app(web_dist=web_dist, start_runtime=False, background=False)) as c:
        assert c.get("/api/owner").json()["state"] == "off"
        assert c.post("/api/repos/x/issues/1/move", json={"to": "ready"}).status_code != 401


def test_the_cli_signature_works_on_a_real_request(app):
    owner = app.state.owner
    with TestClient(app) as c:
        url = "/api/owner/codes"
        sig = owner_key.sign_request(owner.key, "POST", url, b"")
        r = c.post(url, headers={"x-mifal-signature": sig})
        assert r.status_code == 201
        assert urlsplit(r.json()["url"]).fragment == r.json()["code"]


def test_a_cookie_needs_an_origin_that_equals_the_host(app):
    with TestClient(app, base_url="http://127.0.0.1:4995") as c:
        code = c.app.state.owner.make_code("127.0.0.1:4995")[0]
        r = c.post("/api/owner/connect", json={"code": code}, headers={"origin": "http://127.0.0.1:4995"})
        assert r.status_code == 200 and "httponly" in r.headers["set-cookie"].lower()
        assert "samesite=strict" in r.headers["set-cookie"].lower()
        assert c.get("/api/owner").json()["via"] == "browser"
        url = "/api/owner/codes"
        assert c.post(url, headers={"origin": "http://127.0.0.1:4995"}).status_code == 201
        assert c.post(url).status_code == 401  # no Origin
        assert c.post(url, headers={"origin": "http://evil.example"}).status_code == 403  # the foreign-origin check
