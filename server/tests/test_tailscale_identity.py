"""The Host/identity middleware for requests that come through `tailscale serve`."""

import pytest
from fastapi.testclient import TestClient

from mifal.app import create_app

NAME = "mac.tail1234.ts.net:8443"


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("MIFAL_BIND_HOST", "127.0.0.1")
    monkeypatch.setenv("MIFAL_TAILSCALE_NAME", "mac.tail1234.ts.net")
    monkeypatch.setenv("MIFAL_TAILSCALE_LOGINS", "me@example.com,Friend@x.com")
    monkeypatch.setenv("MIFAL_RUNTIME", "0")
    # the test client's peer is "testclient", not loopback: pass the loopback peer explicitly where it matters
    return TestClient(create_app(tmp_path / "home", background=False), client=("127.0.0.1", 5000))


def get(client, host, **headers):
    return client.get("/api/health", headers={"Host": host, **headers})


def test_allowed_login_passes(client):
    assert get(client, NAME, **{"Tailscale-User-Login": "me@example.com"}).status_code == 200
    assert get(client, NAME, **{"Tailscale-User-Login": "FRIEND@x.com"}).status_code == 200


def test_missing_header_or_other_login_is_403(client):
    assert get(client, NAME).status_code == 403
    r = get(client, NAME, **{"Tailscale-User-Login": "eve@x.com"})
    assert r.status_code == 403
    assert "mifal tailscale allow eve@x.com" in r.json()["detail"]


def test_unknown_host_is_400(client):
    assert get(client, "evil.example.com", **{"Tailscale-User-Login": "me@example.com"}).status_code == 400


def test_loopback_is_unchanged(client):
    assert get(client, "localhost:8765").status_code == 200
    assert get(client, "127.0.0.1:8765", **{"Tailscale-User-Login": "me@example.com"}).status_code == 200


def test_a_loopback_host_cannot_dodge_the_login_check(client):
    # a tailnet client may send Host: localhost; the proxy's headers still mark the request as tailnet traffic
    assert get(client, "localhost:8765", **{"Tailscale-User-Login": "eve@x.com"}).status_code == 403
    assert get(client, "127.0.0.1:8765", **{"X-Forwarded-For": "100.64.0.9"}).status_code == 403  # tagged device
    assert get(client, "localhost:8765", **{"X-Forwarded-For": "100.64.0.9", "Tailscale-User-Login": "me@example.com"}).status_code == 200


def test_same_origin_post_passes_the_csrf_check(client):
    h = {"Host": NAME, "Tailscale-User-Login": "me@example.com"}
    ok = client.post("/api/nope", headers={**h, "Origin": f"https://{NAME}"})
    assert ok.status_code != 403
    bad = client.post("/api/nope", headers={**h, "Origin": "https://evil.example.com"})
    assert bad.status_code == 403


def test_forwarded_host_is_used_from_a_loopback_peer(client):
    r = client.get("/api/health", headers={"Host": "127.0.0.1:8765", "X-Forwarded-Host": NAME})
    assert r.status_code == 403  # the ts name is checked, and no login came with it
    r = client.get(
        "/api/health",
        headers={"Host": "127.0.0.1:8765", "X-Forwarded-Host": NAME, "Tailscale-User-Login": "me@example.com"},
    )
    assert r.status_code == 200


def test_forwarded_host_is_ignored_from_a_remote_peer(monkeypatch, tmp_path):
    monkeypatch.setenv("MIFAL_BIND_HOST", "127.0.0.1")
    monkeypatch.setenv("MIFAL_TAILSCALE_NAME", "mac.tail1234.ts.net")
    monkeypatch.setenv("MIFAL_TAILSCALE_LOGINS", "me@example.com")
    monkeypatch.setenv("MIFAL_RUNTIME", "0")
    remote = TestClient(create_app(tmp_path / "home", background=False), client=("203.0.113.9", 5000))
    r = remote.get("/api/health", headers={"Host": "localhost", "X-Forwarded-Host": NAME})
    assert r.status_code == 403  # forwarding headers mark proxied traffic: no allowed login, no entry
