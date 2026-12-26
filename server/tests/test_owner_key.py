"""The owner key, the one-time link and the Tailscale proof (docs/security.md)."""

from __future__ import annotations

import logging
import stat

import pytest
from fastapi.testclient import TestClient

from mifal import owner_key
from mifal.app import create_app
from mifal.runtime.redact import default_redactor

HOST = "127.0.0.1:4995"


@pytest.fixture(autouse=True)
def key_on(monkeypatch):
    monkeypatch.delenv(owner_key.OFF_ENV, raising=False)
    for name in ("MIFAL_TAILSCALE_NAME", "MIFAL_TAILSCALE_LOGINS", "MIFAL_TAILSCALE_IPS"):
        monkeypatch.delenv(name, raising=False)


def _client(web_dist) -> TestClient:
    return TestClient(create_app(web_dist=web_dist, start_runtime=False, background=False), base_url=f"http://{HOST}")


def test_the_key_file_is_private_and_kept(tmp_path):
    key, secret = owner_key.load_or_create(tmp_path)
    path = tmp_path / owner_key.KEY_FILE
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert owner_key.load_or_create(tmp_path) == (key, secret)
    path.chmod(0o644)
    assert owner_key.load_or_create(tmp_path) == (key, secret)
    assert owner_key.mode_is_private(path)


def test_the_key_is_not_in_the_log_of_its_own_making(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    key, secret = owner_key.load_or_create(tmp_path)
    (tmp_path / owner_key.KEY_FILE).chmod(0o644)
    owner_key.load_or_create(tmp_path)
    assert key not in caplog.text and secret not in caplog.text


def test_the_key_is_redacted_everywhere(tmp_path):
    ok = owner_key.OwnerKey.open(tmp_path)
    assert ok.key not in default_redactor().text(f"the key is {ok.key}")


def test_a_code_works_once():
    ok = owner_key.OwnerKey("k" * 64, "s" * 20)
    code, _ = ok.make_code(HOST, now=1000)
    assert ok.use_code(code, HOST, now=1001) == "ok"
    assert ok.use_code(code, HOST, now=1002) == "invalid"


def test_a_code_expires():
    ok = owner_key.OwnerKey("k" * 64, "s" * 20)
    code, _ = ok.make_code(HOST, now=1000)
    assert ok.use_code(code, HOST, now=1000 + owner_key.CODE_TTL_S + 1) == "invalid"


def test_a_code_belongs_to_its_host_and_is_not_spent_by_another():
    ok = owner_key.OwnerKey("k" * 64, "s" * 20)
    code, _ = ok.make_code("127.0.0.1:4995", now=1000)
    assert ok.use_code(code, "evil.example:4995", now=1001) == "wrong_host"
    assert ok.use_code(code, "localhost:4995", now=1002) == "ok"  # localhost and 127.0.0.1 are one address


def test_a_signature_is_valid_for_60_seconds_and_once():
    ok = owner_key.OwnerKey("k" * 64, "s" * 20)
    sig = owner_key.sign_request(ok.key, "POST", "/api/x?a=1", b"{}", now=1000)
    assert not ok.signature_valid(sig, "POST", "/api/x?a=1", b"{}", now=1000 + 61)
    assert not ok.signature_valid(sig, "POST", "/api/y", b"{}", now=1000)  # another path
    assert not ok.signature_valid(sig, "POST", "/api/x?a=1", b"{ }", now=1000)  # another body
    assert ok.signature_valid(sig, "POST", "/api/x?a=1", b"{}", now=1000)
    assert not ok.signature_valid(sig, "POST", "/api/x?a=1", b"{}", now=1001)  # used already


def test_the_link_connects_a_browser_and_a_second_use_gives_410(web_dist):
    with _client(web_dist) as c:
        code = c.app.state.owner.make_code(HOST)[0]
        assert c.post("/api/owner/connect", json={"code": code}).status_code == 200
        r = c.post("/api/owner/connect", json={"code": code})
        assert (r.status_code, r.json()["reason"]) == (410, "owner_code_invalid")
        assert c.post("/api/owner/connect", json={}).status_code == 422


def test_a_link_for_another_host_gives_403(web_dist):
    with _client(web_dist) as c:
        code = c.app.state.owner.make_code("localhost:9999")[0]
        r = c.post("/api/owner/connect", json={"code": code})
        assert (r.status_code, r.json()["reason"]) == (403, "owner_code_wrong_host")


def test_a_session_survives_a_restart(web_dist):
    with _client(web_dist) as c:
        code = c.app.state.owner.make_code(HOST)[0]
        c.post("/api/owner/connect", json={"code": code})
        cookies = dict(c.cookies)
    with _client(web_dist) as c2:
        for k, v in cookies.items():
            c2.cookies.set(k, v, path="/api")
        assert c2.get("/api/owner").json()["via"] == "browser"


def test_a_cookie_of_another_home_is_wrong(web_dist, tmp_path, monkeypatch):
    with _client(web_dist) as c:
        code = c.app.state.owner.make_code(HOST)[0]
        c.post("/api/owner/connect", json={"code": code})
        value = c.cookies.get(c.app.state.owner.cookie_name)
    forged = value.rsplit(".", 1)[0] + ".0" * 1
    with _client(web_dist) as c2:
        c2.cookies.set(c2.app.state.owner.cookie_name, forged, path="/api")
        r = c2.post("/api/owner/codes", headers={"origin": f"http://{HOST}"})
        assert (r.status_code, r.json()["reason"]) == (401, "owner_key_wrong")


# -- Tailscale ----------------------------------------------------------------------------------------


@pytest.fixture
def tailnet(monkeypatch):
    monkeypatch.setenv("MIFAL_BIND_HOST", "127.0.0.1")
    monkeypatch.setenv("MIFAL_TAILSCALE_NAME", "mac.tail1.ts.net")
    monkeypatch.setenv("MIFAL_TAILSCALE_LOGINS", "me@example.com")
    monkeypatch.setenv("MIFAL_TAILSCALE_IPS", "100.64.0.1")


def _via_serve(c, method, path, *, login="me@example.com", xff="100.64.0.7", prefix=True, **kw):
    secret = c.app.state.owner.ts_secret
    headers = {"host": "mac.tail1.ts.net:8443", "tailscale-user-login": login, "x-forwarded-for": xff,
               "x-forwarded-host": "mac.tail1.ts.net:8443", **kw.pop("headers", {})}
    return c.request(method, (f"/_ts/{secret}" if prefix else "") + path, headers=headers, **kw)


def test_an_allowed_login_through_the_serve_path_passes_a_gate(web_dist, tailnet):
    with _client(web_dist) as c:
        r = _via_serve(c, "POST", "/api/owner/codes", headers={"origin": "https://mac.tail1.ts.net:8443"})
        assert r.status_code == 201
        assert _via_serve(c, "GET", "/api/owner").json()["via"] == "tailscale"


def test_a_login_that_is_not_allowed_is_refused(web_dist, tailnet):
    with _client(web_dist) as c:
        assert _via_serve(c, "POST", "/api/owner/codes", login="other@example.com").status_code == 403


def test_a_copied_login_header_from_a_local_program_does_not_pass_a_gate(web_dist, tailnet):
    with _client(web_dist) as c:
        r = _via_serve(c, "POST", "/api/owner/codes", prefix=False)  # reading works, a gate does not
        assert (r.status_code, r.json()["reason"]) == (401, "owner_key_needed")
        assert _via_serve(c, "GET", "/api/health", prefix=False).status_code == 200


def test_a_call_from_this_computers_own_tailnet_address_does_not_pass_a_gate(web_dist, tailnet):
    with _client(web_dist) as c:
        r = _via_serve(c, "POST", "/api/owner/codes", xff="100.64.0.1")
        assert r.status_code == 401


def test_a_wrong_secret_in_the_path_is_not_stripped(web_dist, tailnet):
    with _client(web_dist) as c:
        r = c.get("/_ts/nottherightsecret/api/health", headers={"host": "mac.tail1.ts.net:8443", "tailscale-user-login": "me@example.com"})
        assert r.status_code != 200 or "version" not in r.text


def test_a_browser_cannot_connect_on_the_tailnet_address(web_dist, tailnet):
    with _client(web_dist) as c:
        code = c.app.state.owner.make_code("mac.tail1.ts.net:8443")[0]
        r = _via_serve(c, "POST", "/api/owner/connect", json={"code": code})
        assert (r.status_code, r.json()["reason"]) == (403, "use_local_address")
